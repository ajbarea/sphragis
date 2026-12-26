"""The log-probability an adapter assigns to a held-out reference refinement.

Greedy exact match credits a convention only where an adapter adopts it as its most likely
output, so a convention it learned at half the rate is invisible to it (research log,
2026-10-09, check 5). The log-probability of the reference is a strictly proper score: it
rewards an adapter for every bit of probability it puts on what the reviewer's revision did, so
a convention appears in proportion to how often it was learned, and no decoder sits between the
adapter and the measurement.

The reference is tokenized exactly as training tokenized it (`build_supervised`: the chat-
rendered prompt, then the target and its end token), so the score is the training objective
evaluated on held-out data; `model.reference_token_logprobs` runs the forward pass.
"""

from __future__ import annotations

from collections.abc import Sequence

from sphragis.experiment.training import IGNORE_INDEX

#: The tokens Qwen2.5-Coder-7B-Instruct reads at once (its config's `max_position_embeddings`).
#: Scoring reads one forward pass, so the training budget, which exists to keep a batch in memory,
#: does not apply. A held-out example past it is left out of every measure (`experiment.length`):
#: one of the 3,557 examples Apache's development runs score is.
SCORING_MAX_LENGTH = 32_768

#: The parts of the mean per token a reading can take (`tokens.split`), each a sum of token
#: classes; identifier, other and end add up to it, and so do changed, copied and end.
COMPONENTS: dict[str, tuple[str, ...]] = {
    "identifier": ("identifier_changed", "identifier_copied"),
    "other": ("other_changed", "other_copied"),
    "changed": ("identifier_changed", "other_changed"),
    "copied": ("identifier_copied", "other_copied"),
    "other_changed": ("other_changed",),
    "end": ("end",),
}

#: The per-example field each component is stored under, beside `logprob_per_token`.
COMPONENT_METRICS = tuple(f"logprob_per_token:{name}" for name in COMPONENTS)


def target_span(labels: Sequence[int]) -> tuple[int, list[int]]:
    """Where the supervised target starts, and its tokens.

    Every label before the target is masked and every one from it on is supervised; anything
    else is not an item `build_supervised` makes, and is refused rather than scored.
    """
    start = next((i for i, label in enumerate(labels) if label != IGNORE_INDEX), None)
    if start is None or start == 0:
        raise ValueError("an item needs a masked prompt followed by a supervised target")
    target = list(labels[start:])
    if any(label == IGNORE_INDEX for label in target):
        raise ValueError("the supervised target is interrupted by masked labels")
    return start, target
