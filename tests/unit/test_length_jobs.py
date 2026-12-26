"""The decoding and likelihood jobs leave out a held-out example too long for the model.

Both scripts need torch, which this environment does not have, so `torch` and
`sphragis.experiment.model` are stand-ins: a character is a token, training returns at once, and a
model is its adapter's name. The corpus, the split, the grid, the checks and the files are real.
"""

from __future__ import annotations

import importlib.util
import json
import runpy
import sys
import types
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sphragis.corpus.load import refined_dir, write_build_record, write_source_record
from sphragis.experiment import length
from sphragis.experiment.likelihood import SCORING_MAX_LENGTH
from sphragis.experiment.runner import build_prompt
from sphragis.experiment.training import build_supervised, token_ids

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
HALVES = ("apache-a", "apache-b")
#: In half a's development window, `SCORING_MAX_LENGTH` characters after revision.
LONG = "apache-a-long"


class CharTokenizer:
    eos_token_id = 1
    pad_token_id = 0

    def __call__(
        self, text: str, add_special_tokens: bool = True, return_offsets_mapping: bool = False
    ) -> dict[str, list[Any]]:
        out: dict[str, list[Any]] = {"input_ids": [ord(c) for c in text]}
        if return_offsets_mapping:
            out["offset_mapping"] = [(i, i + 1) for i in range(len(text))]
        return out

    def apply_chat_template(
        self, messages: list[dict[str, str]], *, tokenize: bool, add_generation_prompt: bool
    ) -> str:
        return messages[-1]["content"]


def _corpus(root: Path, half: str) -> None:
    """Twelve training and twelve development changes, and in half a one that is too long."""
    rows = []
    for i in range(24):
        month = "2025-01" if i < 12 else "2025-09"
        rows.append(_example(half, str(i), month, f"value_{half}_{i} = {i * 7919}"))
    if half == "apache-a":
        long = " ".join(str(n * 7919) for n in range(SCORING_MAX_LENGTH // 6))
        rows.append(_example(half, "long", "2025-09", long))
    for month in ("2025-01", "2025-09"):
        text = "".join(json.dumps(r) + "\n" for r in rows if month in r["created"])
        built = root / half / "examples" / f"{month}.jsonl"
        built.parent.mkdir(parents=True, exist_ok=True)
        built.write_text(text)
        write_build_record(built, None, complete=True)
        refined = refined_dir(root, half) / f"{month}.jsonl"
        refined.parent.mkdir(parents=True, exist_ok=True)
        refined.write_text(text)
        write_source_record(root, half, built, refined)


def _example(half: str, name: str, month: str, after: str) -> dict[str, Any]:
    return {
        "id": f"{half}-{name}",
        "change_id": f"{half}-c{name}",
        "project": half,
        "org": half,
        "path": "m.py",
        "created": f"{month}-10 00:00:00.000000000",
        "comments": [f"please rename the {name}th {half} item"],
        "before": f"old_{half}_{name}_{sum(map(ord, name + half)) * 104_729}",
        "after": after,
    }


@pytest.fixture
def jobs(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The stand-in GPU stack, and what it was asked to decode and to score."""
    asked = SimpleNamespace(decoded=[], scored=[])

    class Generator:
        computed_dtype = "float32"
        effective_repetition_penalty = 1.0
        device = "cpu"

        def __init__(self, *, adapter_path: str | None = None, **_: Any) -> None:
            self.model, self.tokenizer = adapter_path, CharTokenizer()

        def generate(self, prompt: str) -> str:
            asked.decoded.append(prompt)
            return "x"

    def reference_token_logprobs(
        model: Any, tokenizer: Any, row: dict, *, prompt_builder: Callable, device: str
    ) -> tuple[float, list[float]]:
        # The real one's first step, which refuses an example over the limit.
        build_supervised(
            tokenizer, row, prompt_builder=prompt_builder, max_length=SCORING_MAX_LENGTH
        )
        asked.scored.append(row["id"])
        target = token_ids(tokenizer, row, prompt_builder=prompt_builder)[1]
        # An adapter does better on its own half, so the verdict has a contrast to read.
        own = str(model).rsplit("/", 1)[-1].startswith(row["id"][: len(HALVES[0])])
        per_token = [-0.1 if own else -0.2] * len(target)
        return sum(per_token), per_token

    def scored_target(tokenizer: Any, row: dict, *, prompt_builder: Callable) -> list[int]:
        build_supervised(
            tokenizer, row, prompt_builder=prompt_builder, max_length=SCORING_MAX_LENGTH
        )
        return token_ids(tokenizer, row, prompt_builder=prompt_builder)[1]

    def save_pretrained(target: Path) -> None:
        target.mkdir(parents=True)
        (target / "adapter_model.safetensors").write_text(str(target))
        (target / "adapter_config.json").write_text(json.dumps({"r": 32}))

    model: Any = types.ModuleType("sphragis.experiment.model")
    model.__dict__.update(
        MAX_NEW_TOKENS=256,
        MODEL_ID="fake-model",
        REGISTERED_RANK=32,
        REPETITION_PENALTY=1.0,
        TRAINING={"epochs": 1, "max_seq_length": 2048},
        HFGenerator=Generator,
        attach_adapter=lambda *_, **__: (
            SimpleNamespace(save_pretrained=save_pretrained),
            CharTokenizer(),
        ),
        train_adapter=lambda *_, **__: SimpleNamespace(
            losses=(1.0, 0.5), steps=2, applied_steps=2, skipped_steps=0, adapter_weight_norm=1.0
        ),
        load_tokenizer=lambda *_: CharTokenizer(),
        reference_token_logprobs=reference_token_logprobs,
        scored_target=scored_target,
        run_provenance=dict,
        pinned_id=lambda model: f"{model}@pin",
    )
    torch: Any = types.ModuleType("torch")
    torch.cuda = SimpleNamespace(empty_cache=lambda: None)
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "sphragis.experiment.model", model)

    def run(script: str, *argv: object) -> None:
        monkeypatch.setattr(sys, "argv", [script, *map(str, argv)])
        runpy.run_path(str(SCRIPTS / f"{script}.py"), run_name="__main__")

    asked.run = run
    return asked


@pytest.fixture
def decoded(tmp_path: Path, jobs: SimpleNamespace) -> Path:
    """A decoding run over both halves, made under the rule."""
    for half in HALVES:
        _corpus(tmp_path / "corpus", half)
    out = tmp_path / "rq1.json"
    _decode(jobs, tmp_path, out)
    return out


def _decode(
    jobs: SimpleNamespace, tmp_path: Path, out: Path, *extra: object, corpus: str = "corpus"
) -> None:
    halves = [a for half in HALVES for a in ("--org", half)]
    argv = ["--root", tmp_path / corpus, *halves, "--equalize-train", "--train-size", 12]
    jobs.run("rq1_pilot", *argv, "--adapters", tmp_path / "adapters", "--out", out, *extra)


def _ids(run: dict[str, Any]) -> set[str]:
    return {row["id"] for rows in run["results"].values() for row in rows}


def _lengths(tmp_path: Path) -> dict[str, Any]:
    text = (refined_dir(tmp_path / "corpus", "apache-a") / "2025-09.jsonl").read_text()
    row = next(r for r in map(json.loads, text.splitlines()) if r["id"] == LONG)
    prompt = len(build_prompt(row))
    return {"id": LONG, "prompt_tokens": prompt, "target_tokens": len(row["after"]) + 1}


def test_a_new_decoding_run_leaves_it_out_before_decoding_and_records_it(
    tmp_path: Path, jobs: SimpleNamespace, capsys: pytest.CaptureFixture[str], decoded: Path
) -> None:
    run = json.loads(decoded.read_text())
    assert LONG not in _ids(run) and len(_ids(run)) == 24
    # Two halves' twelve changes, each under the base model and both adapters.
    assert len(jobs.decoded) == 2 * 12 * 3
    assert run[length.KEY] == length.record({"apache-a": [_lengths(tmp_path)], "apache-b": []})
    # The split's own count stays what the corpus holds.
    assert [run["corpora"][h]["held_out_examples"] for h in HALVES] == [13, 12]
    said = capsys.readouterr().out
    assert said.index("left out for length: 1") < said.index("outcome-neutral")


def test_the_dry_run_states_the_count(
    tmp_path: Path, jobs: SimpleNamespace, decoded: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    with pytest.raises(SystemExit) as stopped:
        _decode(jobs, tmp_path, tmp_path / "dry.json", "--dry-run")
    assert stopped.value.code == 0
    assert "left out for length: 1" in capsys.readouterr().out


def test_a_run_halted_at_the_leakage_check_records_what_it_left_out(
    tmp_path: Path, jobs: SimpleNamespace, decoded: Path
) -> None:
    out = tmp_path / "halted.json"
    # No share is below a negative ceiling, so the check fails on the data as it is.
    with pytest.raises(SystemExit, match="APPARATUS FAILS at test 4"):
        _decode(jobs, tmp_path, out, "--leakage-max-rate=-1")
    halted = json.loads(out.read_text())
    assert halted["halted"] == "leakage"
    assert halted[length.KEY] == length.record({"apache-a": [_lengths(tmp_path)], "apache-b": []})


def _score(jobs: SimpleNamespace, tmp_path: Path, run: Path) -> dict[str, Any]:
    out = tmp_path / "likelihood.json"
    argv = ["--run", run, "--adapters", tmp_path / "adapters", "--seeds", 1, "--train-size", 12]
    jobs.run("likelihood_score", *argv, "--out", out)
    return json.loads(out.read_text())


def _before_the_rule(path: Path) -> None:
    """The run as decoded before the rule: the long example in every arm on its half, no record."""
    run = json.loads(path.read_text())
    del run[length.KEY]
    for arm, rows in run["results"].items():
        if "|apache-a" in arm:
            rows.append({**rows[0], "id": LONG, "change_id": "apache-a-clong"})
    path.write_text(json.dumps(run))


@pytest.mark.parametrize("before_the_rule", [False, True], ids=["new-decode", "stored-decode"])
def test_the_likelihood_step_skips_it_and_records_its_id_and_lengths(
    tmp_path: Path,
    jobs: SimpleNamespace,
    decoded: Path,
    capsys: pytest.CaptureFixture[str],
    before_the_rule: bool,
) -> None:
    if before_the_rule:
        _before_the_rule(decoded)
    capsys.readouterr()
    scored = _score(jobs, tmp_path, decoded)
    assert LONG not in _ids(scored) and LONG not in jobs.scored
    assert len(_ids(scored)) == 24 and len(jobs.scored) == 2 * 12 * 3
    assert scored[length.KEY] == length.record({"apache-a": [_lengths(tmp_path)], "apache-b": []})
    said = capsys.readouterr().out
    assert said.index("left out for length: 1") < said.index("logprob_per_token")
    # A reader takes the scored file's record, and never the example's text.
    left = length.of_run(scored, tmp_path / "likelihood.json", org="apache")
    assert left is not None and left.ids == {LONG}
    assert set(scored[length.KEY]["by_half"]["apache-a"][0]) == {
        "id",
        "prompt_tokens",
        "target_tokens",
    }


def _chosen(
    jobs: SimpleNamespace, capsys: pytest.CaptureFixture[str], stem: Path, *flags: str
) -> Path:
    """The run `stored_decode.py` hands a job: `decoded_run`'s, or `already_decoded`'s answer."""
    capsys.readouterr()
    jobs.run("stored_decode", stem, 1.0, *flags)
    return Path(capsys.readouterr().out.strip())


@pytest.mark.parametrize("before_the_rule", [False, True], ids=["new-decode", "stored-decode"])
def test_a_first_decode_is_scored_without_it_exactly_as_a_second_one_is(
    tmp_path: Path,
    jobs: SimpleNamespace,
    decoded: Path,
    capsys: pytest.CaptureFixture[str],
    before_the_rule: bool,
) -> None:
    """The scoring step reads the first decode (issue #332), which for a run decoded before the
    rule is the file that still holds the example."""
    second = tmp_path / "rq1-rp1.0.json"
    _decode(jobs, tmp_path, second, "--reuse-from", decoded)
    record = length.record({"apache-a": [_lengths(tmp_path)], "apache-b": []})
    assert json.loads(second.read_text())[length.KEY] == record
    if before_the_rule:
        _before_the_rule(decoded)
        _before_the_rule(second)
    # The rescoring job stops on this run and the scoring job reads it, with a second one there.
    assert _chosen(jobs, capsys, tmp_path / "rq1", "--first") == decoded
    assert _chosen(jobs, capsys, tmp_path / "rq1") == decoded
    first_scores, second_scores = (_score(jobs, tmp_path, run) for run in (decoded, second))
    assert first_scores["scored_from"] == str(decoded)
    assert LONG not in _ids(first_scores) and len(_ids(first_scores)) == 24
    assert first_scores[length.KEY] == record
    for field in ("results", "verdict", length.KEY):
        assert first_scores[field] == second_scores[field]


def test_a_planted_first_decode_states_its_count_to_check_5(
    tmp_path: Path, jobs: SimpleNamespace, capsys: pytest.CaptureFixture[str]
) -> None:
    corpus = "corpus-partition-apache-p1-n1850-plantcode1.0"
    for half in HALVES:
        _corpus(tmp_path / corpus, half)
    stem = tmp_path / "rq1-partition-apache-p1-n1850-plantcode1.0"
    first = Path(f"{stem}.json")
    _decode(jobs, tmp_path, first, corpus=corpus)
    left = json.loads(first.read_text())[length.KEY]["by_half"]["apache-a"]
    _before_the_rule(first)
    listing = {
        "org": "apache",
        "window": "dev",
        "max_tokens": SCORING_MAX_LENGTH,
        "examples": left,
        "universe": sorted(_ids(json.loads(first.read_text()))),
    }
    (tmp_path / "long-examples-apache-dev.json").write_text(json.dumps(listing))
    spec = importlib.util.spec_from_file_location("planted_check", SCRIPTS / "planted_check.py")
    assert spec is not None and spec.loader is not None
    planted_check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(planted_check)
    plant = ("code", 1.0)
    # Its own verdict counts the example, so check 5 reads the run only as the scoring step has it.
    with pytest.raises(SystemExit, match="its stored verdict counts apache-a-long"):
        planted_check.read_run(first, None, "apache", plant)
    _score(jobs, tmp_path, _chosen(jobs, capsys, stem))
    entry = planted_check.read_run(tmp_path / "likelihood.json", None, "apache", plant)
    assert (entry["partition"], entry[length.KEY]["count"]) == (1, 1)
    assert entry[length.KEY]["examples"] == left
    assert entry[length.KEY]["read_from"] == length.RECORDED


def test_a_run_that_left_out_other_examples_than_its_corpus_is_not_scored(
    tmp_path: Path, jobs: SimpleNamespace, decoded: Path
) -> None:
    run = json.loads(decoded.read_text())
    run[length.KEY]["by_half"]["apache-a"][0]["target_tokens"] += 1
    decoded.write_text(json.dumps(run))
    with pytest.raises(SystemExit, match="apache-a: the run left out"):
        _score(jobs, tmp_path, decoded)
    assert not jobs.scored


def test_a_stored_run_missing_an_example_that_fits_is_still_refused(
    tmp_path: Path, jobs: SimpleNamespace, decoded: Path
) -> None:
    """The rule excuses only what is too long: the run's examples are otherwise the corpus's."""
    _before_the_rule(decoded)
    run = json.loads(decoded.read_text())
    for rows in run["results"].values():
        rows[:] = [r for r in rows if r["id"] != LONG]
    decoded.write_text(json.dumps(run))
    with pytest.raises(SystemExit, match="held-out rows"):
        _score(jobs, tmp_path, decoded)
    assert not jobs.scored


def _listing(jobs: SimpleNamespace, tmp_path: Path, *extra: str) -> dict[str, Any]:
    out = tmp_path / "long-examples-apache-a-dev.json"
    argv = ["--root", tmp_path / "corpus", "--org", "apache-a", "--out", out, *extra]
    jobs.run("long_examples", *argv)
    return json.loads(out.read_text())


def test_the_listing_names_what_a_run_decoded_before_the_rule_still_holds(
    tmp_path: Path, jobs: SimpleNamespace, decoded: Path
) -> None:
    listing = _listing(jobs, tmp_path)
    assert listing["examples"] == [_lengths(tmp_path)]
    assert (listing["org"], listing["window"], listing["held_out"]) == ("apache-a", "dev", 13)
    assert listing["max_tokens"] == SCORING_MAX_LENGTH
    assert len(listing["universe"]) == 13 and LONG in listing["universe"]
    # Every window held, which is what the number expected in the test window is read from.
    assert listing["by_window"] == {
        "train": {"examples": 12, "too_long": 0},
        "dev": {"examples": 13, "too_long": 1},
    }
    # The longest example that fits says how far the next one is from the limit.
    assert 0 < listing["longest_kept"] < SCORING_MAX_LENGTH
    assert str(7919 * 100) not in json.dumps(listing)
    # The reader takes it as written.
    _before_the_rule(decoded)
    run = json.loads(decoded.read_text())
    half = {arm: rows for arm, rows in run["results"].items() if "|apache-a" in arm}
    one = {"corpora": {"apache-a": run["corpora"]["apache-a"]}, "results": half}
    left = length.of_run(one, decoded, org="apache-a")
    assert left is not None and left.ids == {LONG}


def test_the_listing_of_a_sealed_window_is_refused(
    tmp_path: Path, jobs: SimpleNamespace, decoded: Path
) -> None:
    with pytest.raises(SystemExit, match="sealed"):
        _listing(jobs, tmp_path, "--window", "test")
