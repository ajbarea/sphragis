"""Supervised examples for adapter training.

Pure over a tokenizer, so the masking is testable without a model. The masking is the part
worth testing: train on the prompt as well as the target and the adapter learns to
reproduce review comments rather than to apply them.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Mapping, Sequence
from typing import Any

IGNORE_INDEX = -100
# The registered training budget, in tokens: prompt and target together (model.TRAINING). Here,
# where no GPU stack is imported, so code that must refuse what training refuses can read it.
MAX_SEQ_LENGTH = 2048


def render_chat(
    tokenizer: Any,
    prompt: str | Sequence[Mapping[str, str]],
    template: Mapping[str, Any] | None = None,
) -> str:
    """The exact text the model receives: the prompt as a user turn, ready for an answer.

    `prompt` may instead be the whole conversation as chat messages, ending in the user turn to
    answer; few-shot retrieval gives each solved example as a prior user and assistant turn.

    The single definition of prompt format for training and for every generator.
    Qwen2.5-Coder-7B-Instruct is instruction-tuned, and its eos is the chat turn
    terminator, so the raw prompt is out of distribution for it. Measured on the pilot's
    45 held-out examples with the base model: raw prompt exact match 0.000, edit similarity
    0.193, median answer 344 characters; chat template 0.022, 0.754 and 64 characters
    against a 63-character reference.
    """
    messages = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else list(prompt)
    if not messages or messages[-1]["role"] != "user":
        raise ValueError("a conversation to answer ends in a user turn")
    # `template` passes a chat template's own options, as the distiller's `enable_thinking`.
    return str(
        tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, **(template or {})
        )
    )


def token_ids(
    tokenizer: Any,
    example: Mapping[str, Any],
    *,
    prompt_builder: Callable[[Mapping[str, Any]], str],
) -> tuple[list[int], list[int]]:
    """An example's prompt tokens and target tokens, the end token last: the one count of its
    length, for a training item, a scored one, and the rule on what is too long to score."""
    if tokenizer.eos_token_id is None:
        raise ValueError("tokenizer has no eos token; the target would end in None")
    prompt = render_chat(tokenizer, prompt_builder(example))
    prompt_ids = list(tokenizer(prompt, add_special_tokens=False)["input_ids"])
    target_ids = list(tokenizer(str(example["after"]), add_special_tokens=False)["input_ids"])
    return prompt_ids, [*target_ids, tokenizer.eos_token_id]


def fits(prompt_tokens: int, target_tokens: int, max_length: int) -> bool:
    """Whether an example goes through the model whole within `max_length` tokens."""
    return target_tokens < max_length and prompt_tokens + target_tokens <= max_length


def build_supervised(
    tokenizer: Any,
    example: Mapping[str, Any],
    *,
    prompt_builder: Callable[[Mapping[str, Any]], str],
    max_length: int = MAX_SEQ_LENGTH,
) -> dict[str, list[int]]:
    """One training item: prompt tokens masked, target tokens supervised.

    The prompt goes through `render_chat`, the same function every generator uses, so the
    adapter is fitted on exactly the input it is evaluated on. When training tokenized the raw
    prompt while `HFGenerator` applied the chat template, the two sequences shared no prefix
    at all (61 tokens against 90 on a real example).

    An item that does not fit is refused rather than truncated. Cutting the target teaches
    the model to stop mid-line; cutting the prompt's head removes the chat frame and the
    instruction, leaving a fragment of code with no request attached. Neither is the
    registered task, and on the pilot corpus no item comes within 1,300 tokens of the limit.
    """
    prompt_ids, target_ids = token_ids(tokenizer, example, prompt_builder=prompt_builder)
    if not fits(len(prompt_ids), len(target_ids), max_length):
        if len(target_ids) >= max_length:
            raise ValueError(
                f"target alone is {len(target_ids)} tokens against a budget of {max_length}; "
                "this example cannot be trained on without cutting the answer"
            )
        raise ValueError(
            f"prompt {len(prompt_ids)} + target {len(target_ids)} tokens exceeds {max_length}; "
            "truncating either side would train on a different task than the one evaluated"
        )

    input_ids = prompt_ids + target_ids
    labels = [IGNORE_INDEX] * len(prompt_ids) + target_ids
    return {
        "input_ids": input_ids,
        "labels": labels,
        "attention_mask": [1] * len(input_ids),
    }


def total_steps(*, n_examples: int, batch_size: int, grad_accum: int, epochs: int) -> int:
    """Optimiser steps for the declared budget: every example seen once per epoch.

    Ceiling, not floor. Flooring drops the tail of each epoch, so the realized budget was
    1.85 epochs at 156 examples and 1.98 at 1000 -- a shortfall that varies with corpus
    size, which is exactly the thing the conditions are supposed to hold constant.

    This is the single definition of the step count. `warmup_steps` derives from it and
    the training loop consumes it, so the declared ratio cannot drift from the realized
    one; they did drift, by a factor of nearly three at pilot scale.
    """
    per_epoch = max(1, math.ceil(n_examples / max(batch_size * grad_accum, 1)))
    return per_epoch * max(epochs, 1)


def training_order(*, n_examples: int, epochs: int, seed: int) -> list[int]:
    """The exact index sequence the training loop consumes.

    A fresh permutation per epoch, so every example is seen exactly `epochs` times. A rolling
    cursor modulo `n - 1` once never reached the last example at any corpus size and gave a
    prefix two exposures against the suffix's one, with the split point depending on `n`, so
    two organizations of different sizes trained under differently shaped budgets.

    Pure, and returned rather than consumed in place, so the order a run used can be
    asserted without a model.
    """
    order: list[int] = []
    for epoch in range(max(epochs, 1)):
        indices = list(range(n_examples))
        # Seeded from a string, not from hash(): Random derives a str seed through
        # SHA-512, which is stable across processes and Python builds, where hash() of a
        # container is an implementation detail. A per-epoch stream so epoch 2 is not a
        # repeat of epoch 1 and two seeds never share an ordering.
        random.Random(f"sphragis/{seed}/{epoch}").shuffle(indices)
        order.extend(indices)
    return order


def step_batches(
    order: Sequence[int], *, batch_size: int, grad_accum: int, epochs: int = 1
) -> list[list[list[int]]]:
    """`order` grouped into optimiser steps, each a list of micro-batches.

    An epoch boundary is a step boundary. Chunking the concatenated order instead lets one
    optimiser step straddle two epochs, which both disagrees with `total_steps` whenever
    the corpus does not divide evenly and can put the same example in one step twice.

    The last step of each epoch is short whenever the corpus does not divide evenly. That
    is why the loop must average its loss over the micro-batches it actually ran rather
    than over `grad_accum`: dividing by the nominal count deflates the reported loss in
    proportion to how much of the step was missing.
    """
    per_step = max(batch_size * grad_accum, 1)
    epochs = max(epochs, 1)
    span = len(order) // epochs
    steps: list[list[list[int]]] = []
    for epoch in range(epochs):
        chunk = list(order[epoch * span : (epoch + 1) * span])
        for start in range(0, len(chunk), per_step):
            window = chunk[start : start + per_step]
            steps.append(
                [window[i : i + batch_size] for i in range(0, len(window), max(batch_size, 1))]
            )
    return steps


def lr_multiplier(step: int, *, warmup: int, total: int) -> float:
    """Linear warmup into cosine decay, as a fraction of the declared learning rate.

    Pure and public so CI checks the shape of the pre-registered schedule outside `model`, the
    one module CI cannot import. Never negative and never above 1: a multiplier outside that
    range would silently train at a rate the report does not state.
    """
    if warmup and step < warmup:
        return (step + 1) / warmup
    progress = (step - warmup) / max(total - warmup, 1)
    return 0.5 * (1.0 + math.cos(math.pi * min(progress, 1.0)))


def warmup_steps(
    *, n_examples: int, batch_size: int, grad_accum: int, epochs: int, ratio: float
) -> int:
    """Optimiser warmup steps from the declared ratio.

    transformers 5 removed `warmup_ratio` and keeps only `warmup_steps`. The ratio stays
    the declared parameter because it is scale-invariant: pinning steps instead would mean
    a change in corpus size silently changed the warmup fraction, and the training budget
    is a pre-registration item.
    """
    if ratio <= 0:
        return 0
    total = total_steps(
        n_examples=n_examples, batch_size=batch_size, grad_accum=grad_accum, epochs=epochs
    )
    return max(1, round(total * ratio))


def decoding_kwargs(temperature: float, repetition_penalty: float | None = None) -> dict[str, Any]:
    """The sampling arguments for `generate`, greedy unless a temperature is asked for.

    Greedy is the registered decoder: one most likely output per prompt, no sampling draw to
    average over. It reproduces between jobs in fp32 (`model.INFERENCE_DTYPE`). Sampling
    exists for the decoding check, which asks what turned a convention present in 25% of
    training refinements into one the adapter emitted 64% of the time; the checkpoint's
    repetition penalty did (research log, 2026-10-08). At temperature 1 with top-k and top-p
    disabled the model samples from its own distribution unaltered.
    Anything other than exactly that unaltered distribution would test something else, so
    sampling also turns the repetition penalty off unless one is asked for.

    Under greedy decoding `repetition_penalty` None leaves the checkpoint's generation config in
    force, and transformers applies its penalty there too, over the prompt's tokens as well as
    the output's: Qwen2.5-Coder-7B-Instruct's pinned config sets 1.1.
    """
    if repetition_penalty is not None and repetition_penalty <= 0:
        raise ValueError(f"repetition_penalty must be positive, got {repetition_penalty}")
    penalty = {} if repetition_penalty is None else {"repetition_penalty": repetition_penalty}
    if temperature < 0:
        raise ValueError(f"temperature must be non-negative, got {temperature}")
    if temperature == 0:
        return {"do_sample": False, **penalty}
    unaltered = {"repetition_penalty": 1.0, **penalty}
    return {"do_sample": True, "temperature": temperature, "top_k": 0, "top_p": 1.0, **unaltered}


def supervised(
    tokenizer: Any,
    rows: Sequence[Mapping[str, Any]],
    *,
    prompt_builder: Callable[[Mapping[str, Any]], str],
    max_length: int = MAX_SEQ_LENGTH,
) -> tuple[list[dict[str, list[int]]], int]:
    """The training items `rows` give, and how many rows `build_supervised` refused.

    The one place a training set is cut to what fits the budget: every adapter is trained on
    these items, and a retrieval pool holds exactly the rows they came from.
    """
    items, refused = [], 0
    for row in rows:
        try:
            items.append(
                build_supervised(
                    tokenizer, row, prompt_builder=prompt_builder, max_length=max_length
                )
            )
        except ValueError:
            refused += 1
    return items, refused
