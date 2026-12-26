"""Which held-out examples the model can read, and how runs and readers leave out the rest."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from sphragis.experiment import length
from sphragis.experiment.likelihood import SCORING_MAX_LENGTH
from sphragis.experiment.runner import build_prompt
from sphragis.experiment.training import build_supervised, fits, token_ids

LONG: dict[str, Any] = {
    "id": "apache:p#7:a.svg:1:1",
    "prompt_tokens": 17_710,
    "target_tokens": 17_652,
}


class CharTokenizer:
    """One token a character, and a chat template that adds nothing."""

    eos_token_id = 1

    def __call__(self, text: str, add_special_tokens: bool = True) -> dict[str, list[int]]:
        return {"input_ids": [ord(c) for c in text]}

    def apply_chat_template(
        self, messages: list[dict[str, str]], *, tokenize: bool, add_generation_prompt: bool
    ) -> str:
        return messages[-1]["content"]


def _row(name: str, target: int) -> dict[str, Any]:
    """An example whose prompt is `_FRAME` characters and whose target is `target` with its end."""
    return {
        "id": name,
        "change_id": f"c-{name}",
        "comments": [],
        "before": "",
        "after": "y" * target,
    }


_FRAME = len(build_prompt(_row("x", 0)))


def test_an_example_fits_up_to_the_limit_and_no_further() -> None:
    assert fits(4, 6, 10)
    assert not fits(5, 6, 10)
    assert not fits(0, 10, 10)
    assert length.scorable(SCORING_MAX_LENGTH - 6, 6)
    assert not length.scorable(SCORING_MAX_LENGTH - 5, 6)
    assert not length.scorable(LONG["prompt_tokens"], LONG["target_tokens"])


@pytest.mark.parametrize("extra", [-1, 0, 1])
def test_the_split_leaves_out_exactly_what_the_scorer_would_refuse(extra: int) -> None:
    """At the limit, one under and one over: the split and `build_supervised` must agree."""
    row = _row("edge", SCORING_MAX_LENGTH - _FRAME - 1 + extra)
    kept, left = length.split(CharTokenizer(), [_row("short", 3), row])
    try:
        build_supervised(
            CharTokenizer(), row, prompt_builder=build_prompt, max_length=SCORING_MAX_LENGTH
        )
    except ValueError:
        assert [r["id"] for r in kept] == ["short"]
        assert left == [
            {
                "id": "edge",
                "prompt_tokens": _FRAME,
                "target_tokens": SCORING_MAX_LENGTH - _FRAME + extra,
            }
        ]
    else:
        assert ([r["id"] for r in kept], left) == (["short", "edge"], [])
    assert (extra > 0) == bool(left)


def test_the_count_is_the_scored_items_own() -> None:
    row = _row("a", 5)
    prompt, target = token_ids(CharTokenizer(), row, prompt_builder=build_prompt)
    item = build_supervised(CharTokenizer(), row, prompt_builder=build_prompt, max_length=9_999)
    assert item["input_ids"] == prompt + target
    assert (len(prompt), len(target)) == (_FRAME, 6)


def _run(ids: tuple[str, ...] = ("a", "b"), window: str = "dev", **fields: Any) -> dict[str, Any]:
    corpora = {
        h: {"source": f"train -> {window} windows under /d/corpus-partition-apache-p2/{h}/refined"}
        for h in ("apache-a", "apache-b")
    }
    rows = [{"id": i, "change_id": i} for i in ids]
    return {"corpora": corpora, "results": {"base|apache-a": rows, "base|apache-b": []}, **fields}


def _recorded(*entries: dict[str, Any], **change: Any) -> dict[str, Any]:
    halves = {"apache-a": list(entries), "apache-b": []}
    return {length.KEY: {**length.record(halves), **change}}


def _listing(tmp_path: Path, *entries: dict[str, Any], **change: Any) -> None:
    listing = {
        "org": "apache",
        "window": "dev",
        "max_tokens": SCORING_MAX_LENGTH,
        "examples": [*entries],
        "universe": ["a", "b", *(e["id"] for e in entries)],
    }
    (tmp_path / "long-examples-apache-dev.json").write_text(json.dumps(listing | change))


def test_a_runs_own_record_is_what_it_left_out(tmp_path: Path) -> None:
    found = length.of_run(_run(**_recorded(LONG)), tmp_path / "run.json", org="apache")
    assert found is not None
    assert (found.examples, found.source) == ((LONG,), length.RECORDED)
    none = length.of_run(_run(**_recorded()), tmp_path / "run.json", org="apache")
    assert none is not None and none.examples == ()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"max_tokens": 2048}, "2048"),
        ({"by_half": {"apache-a": []}}, "halves"),
        ({"by_half": {"apache-a": [{**LONG, "target_tokens": 5}], "apache-b": []}}, "fits"),
        ({"by_half": {"apache-a": [{"id": "z"}], "apache-b": []}}, "lengths"),
        ({"by_half": {"apache-a": [LONG, LONG], "apache-b": []}}, "twice"),
        ({"by_half": {"apache-a": [{**LONG, "id": "a"}], "apache-b": []}}, "still scores"),
    ],
    ids=["limit", "half", "fits", "no-lengths", "twice", "still-scored"],
)
def test_a_record_that_does_not_hold_is_refused(
    tmp_path: Path, change: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        length.of_run(_run(**_recorded(**change)), tmp_path / "run.json", org="apache")


@pytest.mark.parametrize("universe", [["a", "b", LONG["id"]], ["another corpus"]])
def test_a_record_that_misses_a_listed_example_it_still_scores_is_refused(
    tmp_path: Path, universe: list[str]
) -> None:
    """An empty record is no proof: the listing beside the run names what it still holds."""
    run = _run(("a", LONG["id"]), **_recorded())
    path = tmp_path / "run.json"
    assert length.of_run(run, path, org="apache") is not None
    _listing(tmp_path, LONG, universe=universe)
    with pytest.raises(ValueError, match=r"run\.json.*still scores.*a\.svg.*long-examples-apache"):
        length.of_run(run, path, org="apache")
    # One that left it out, or whose half never held it, reads as it records.
    for held in (_run(**_recorded(LONG)), _run(**_recorded())):
        found = length.of_run(held, path, org="apache")
        assert found is not None and found.source == length.RECORDED


@pytest.mark.parametrize(
    "record",
    [
        None,
        {},
        [],
        {"max_tokens": SCORING_MAX_LENGTH, "by_half": None},
        {"max_tokens": SCORING_MAX_LENGTH, "by_half": {"apache-a": None, "apache-b": []}},
        {"max_tokens": SCORING_MAX_LENGTH, "by_half": {"apache-a": ["x"], "apache-b": []}},
    ],
)
def test_a_malformed_record_is_refused_by_file(tmp_path: Path, record: Any) -> None:
    run = _run(**{length.KEY: record})
    with pytest.raises(ValueError, match=r"run\.json: .*left out for length"):
        length.of_run(run, tmp_path / "run.json", org="apache")


@pytest.mark.parametrize("text", ["", "[]", "null", "{}"])
def test_a_malformed_listing_is_refused_by_file(tmp_path: Path, text: str) -> None:
    (tmp_path / "long-examples-apache-dev.json").write_text(text)
    with pytest.raises(ValueError, match=r"long-examples-apache-dev\.json"):
        length.of_run(_run(), tmp_path / "run.json", org="apache")
    _listing(tmp_path, LONG)
    listing = json.loads((tmp_path / "long-examples-apache-dev.json").read_text())
    del listing["universe"]
    (tmp_path / "long-examples-apache-dev.json").write_text(json.dumps(listing))
    with pytest.raises(ValueError, match=r"long-examples-apache-dev\.json: .*universe"):
        length.of_run(_run(), tmp_path / "run.json", org="apache")


def test_a_stored_run_is_read_against_the_listing_beside_it(tmp_path: Path) -> None:
    _listing(tmp_path, LONG)
    path = tmp_path / "run.json"
    found = length.of_run(_run(("a", LONG["id"])), path, org="apache")
    assert found is not None
    assert (found.examples, found.source) == ((LONG,), "long-examples-apache-dev.json")
    # Listed but in a partition's boilerplate, say: never scored, so nothing is left out.
    unscored = length.of_run(_run(("a", "b")), path, org="apache")
    assert unscored is not None and unscored.examples == ()


@pytest.mark.parametrize(
    "case", ["another-corpus", "another-window", "another-limit", "another-org"]
)
def test_a_listing_of_another_corpus_window_or_limit_settles_nothing(
    tmp_path: Path, case: str
) -> None:
    run, change = _run(), {}
    if case == "another-corpus":
        run = _run(("a", "unlisted"))
    elif case == "another-window":
        change = {"window": "test"}
    elif case == "another-limit":
        change = {"max_tokens": 2048}
    else:
        change = {"org": "dotnet"}
    _listing(tmp_path, LONG, **change)
    if case == "another-corpus":
        with pytest.raises(ValueError, match="unknown"):
            length.of_run(run, tmp_path / "run.json", org="apache")
    else:
        with pytest.raises(ValueError, match="long-examples-apache-dev.json"):
            length.of_run(run, tmp_path / "run.json", org="apache")


def test_ids_are_compared_as_published(tmp_path: Path) -> None:
    """`make redact` rewrites an address inside an id; a stored run still carries it."""
    raw = "apache:p#7:docs/jane.doe@example.org.svg:1:1"
    published = length.redact_text(raw)
    assert published != raw
    _listing(tmp_path, {**LONG, "id": published})
    found = length.of_run(_run(("a", raw)), tmp_path / "run.json", org="apache")
    assert found is not None and len(found.examples) == 1
    cut = length.without({"base|apache-a": [{"id": raw}, {"id": "a"}]}, found)
    assert cut == {"base|apache-a": [{"id": "a"}]}


def _left(*entries: dict[str, Any], source: str = length.RECORDED) -> length.LeftOut:
    return length.LeftOut(tuple(entries), source)


def test_runs_that_leave_out_the_same_examples_agree() -> None:
    agreed = length.agreed({"r1": _left(LONG), "r2": _left(LONG, source="listing.json")})
    assert agreed is not None and agreed.examples == (LONG,)
    assert length.agreed({"r1": None, "r2": None}, accept=(length.UNKNOWN,)) is None
    # Every place the count was read from is named, whichever run it came from.
    mixed = length.agreed({"r1": _left(source="listing.json"), "r2": _left()})
    assert mixed is not None and mixed.source == f"listing.json, {length.RECORDED}"


@pytest.mark.parametrize(
    "other",
    [_left(), _left({**LONG, "id": "other"}), _left({**LONG, "target_tokens": 17_653})],
    ids=["none", "another", "another-length"],
)
def test_runs_that_leave_out_different_examples_are_refused_by_name(other: length.LeftOut) -> None:
    with pytest.raises(ValueError) as refused:
        length.agreed({"r1.json": _left(LONG), "r2.json": other})
    said = str(refused.value)
    assert LONG["id"] in said and "r1.json" in said and "r2.json" in said


def test_a_run_that_does_not_say_is_not_read_beside_one_that_does() -> None:
    with pytest.raises(ValueError, match=r"r2\.json.*unknown"):
        length.agreed({"r1.json": _left(LONG), "r2.json": None})


def test_a_count_is_a_number_or_a_refusal() -> None:
    good = length.stated(_left(LONG))
    assert good[length.KEY] == {
        "max_tokens": SCORING_MAX_LENGTH,
        "count": 1,
        "examples": [LONG],
        "read_from": length.RECORDED,
    }
    assert length.count(good, where="r.json") == 1
    assert length.count(length.stated(_left()), where="r.json") == 0
    unknown = length.stated(None)
    assert unknown[length.KEY] == {"max_tokens": SCORING_MAX_LENGTH, "count": "unknown"}
    stated = good[length.KEY]
    for bad in (
        None,
        {},
        [],
        unknown[length.KEY],
        {**stated, "count": 0},
        {**stated, "count": True},
        {**stated, "max_tokens": 2048},
        {**stated, "examples": [{**LONG, "target_tokens": 5}]},
        {**stated, "examples": ["x"]},
        {k: v for k, v in stated.items() if k != "examples"},
    ):
        with pytest.raises(ValueError, match=r"^r\.json: .*left out for length"):
            length.count({length.KEY: bad}, where="r.json")
    with pytest.raises(ValueError, match=r"^r\.json: no count of the examples left out for length"):
        length.count({}, where="r.json")


def test_what_is_not_a_number_is_taken_only_by_name_and_never_as_zero() -> None:
    unknown = length.stated(None)
    assert length.count(unknown, where="r", accept=(length.UNKNOWN,)) == "unknown"
    assert length.count({}, where="r", accept=(length.UNSTATED,)) == "unstated"
    with pytest.raises(ValueError, match="unknown"):
        length.count(unknown, where="r", accept=(length.UNSTATED,))
    with pytest.raises(ValueError, match="no count"):
        length.count({}, where="r", accept=(length.UNKNOWN,))
    # A malformed record is neither.
    with pytest.raises(ValueError, match="no count"):
        length.count({length.KEY: None}, where="r", accept=(length.UNKNOWN, length.UNSTATED))


def test_a_stored_run_that_does_not_say_is_refused_unless_unknown_is_asked_for(
    tmp_path: Path,
) -> None:
    path = tmp_path / "run.json"
    for read in (length.of_run, length.of_verdict):
        with pytest.raises(ValueError, match=r"run\.json: .*left out for length is unknown"):
            read(_run(), path, org="apache")
        assert read(_run(), path, org="apache", accept=(length.UNKNOWN,)) is None
    with pytest.raises(ValueError, match="left out for length is unknown"):
        length.agreed({"r1": None, "r2": None})


def test_what_a_reader_carries_is_what_it_read() -> None:
    good = length.stated(_left(LONG))
    assert length.carried({**good, "other": 1}, where="r") == good
    assert length.carried({"other": 1}, where="r", accept=(length.UNSTATED,)) == {}
    with pytest.raises(ValueError, match="unknown"):
        length.carried(length.stated(None), where="r", accept=(length.UNSTATED,))


ROOT = Path(__file__).resolve().parents[3]


def _raw(source: str) -> list[int]:
    """The lines that touch the raw field: its name spelled out, or `KEY` taken from `length`."""
    module = "sphragis.experiment.length"
    tree = ast.parse(source)
    names, lines = {"length"}, []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            taken = {a.name: a.asname or a.name for a in node.names}
            if node.module == "sphragis.experiment" and "length" in taken:
                names.add(taken["length"])
            elif node.module == module and {"KEY", "*"} & set(taken):
                lines.append(node.lineno)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "KEY"
            and ast.unparse(node.value) in {*names, module}
        ) or (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and length.KEY in node.value
        ):
            lines.append(node.lineno)
    return sorted(lines)


def test_no_code_but_length_touches_the_raw_field() -> None:
    """A reader that takes the field itself can let an unknown count through, so none does."""
    readers = [ROOT / "harvest.py", *(ROOT / "scripts").rglob("*.py")]
    readers += [p for p in (ROOT / "sphragis").rglob("*.py") if p.name != "length.py"]
    assert len(readers) > 100
    touched = {str(p.relative_to(ROOT)): _raw(p.read_text()) for p in readers}
    assert {p: lines for p, lines in touched.items() if lines} == {}


@pytest.mark.parametrize(
    "reader",
    [
        "from sphragis.experiment import length\nn = report[length.KEY]['count']",
        "from sphragis.experiment import length as cut\nn = report.get(cut.KEY)",
        "import sphragis.experiment.length\nn = report[sphragis.experiment.length.KEY]",
        "from sphragis.experiment.length import KEY\nn = report[KEY]",
        "n = report['left_out_for_length']['count']",
    ],
)
def test_a_new_reader_of_the_raw_field_is_found(reader: str) -> None:
    assert _raw(reader)


def test_what_is_printed_names_the_count_and_the_lengths_never_the_text() -> None:
    assert length.said(None) == "left out for length: unknown, no run records it"
    assert length.said(_left()).startswith("left out for length: 0")
    line = length.said(_left(LONG))
    assert line.startswith("left out for length: 1") and LONG["id"] in line and "35362" in line
