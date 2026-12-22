"""The test fetch joins the frozen windows without moving them."""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest

from sphragis.corpus import cli, frozen, split
from sphragis.corpus.load import (
    built_examples,
    earlier_examples,
    refined_dir,
    refined_examples,
    write_build_record,
    write_source_record,
)
from sphragis.corpus.pipeline import freeze_windows, run_dedup, run_split, window_body
from sphragis.corpus.windowed import read_split
from sphragis.corpus.windows import WINDOWS

OPENED = {"osf_update_at": split.SEAL_OPENERS["osf_update_at"]}
Row = dict[str, Any]


@pytest.fixture(autouse=True)
def _on_the_horizon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(split, "today_utc", lambda: "2027-02-01")


def _row(name: str, day: str, text: str | None = None, change: str | None = None) -> Row:
    """An example whose text shares no shingle with another's unless `text` says so."""
    body = text or " ".join(f"{name}{i}{name[::-1]}" for i in range(12))
    change = change or f"I{name}"
    return {
        "id": f"o:{change}:{name}.py:1",
        "change_id": change,
        "project": "p",
        "org": "o",
        "path": f"{name}.py",
        "created": f"{day} 00:00:00.000000000",
        "comments": [f"about {name}"],
        "before": f"{body} old",
        "after": f"{body} new",
    }


PILOT, TRAIN = _row("pilotrow", "2024-10-10"), _row("trainrow", "2025-01-10")
DEV, TEST = _row("devrow", "2025-09-10"), _row("testrow", "2025-12-10")
FROZEN_MONTHS = {"2024-10": [PILOT], "2025-01": [TRAIN], "2025-09": [DEV]}


def _write(root: Path, months: dict[str, list[Row]]) -> None:
    for month, rows in months.items():
        text = "".join(json.dumps(row) + "\n" for row in rows)
        built = root / "o" / "examples" / f"{month}.jsonl"
        refined = refined_dir(root, "o") / built.name
        for path in (built, refined):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        write_build_record(built, None, complete=True)
        write_source_record(root, "o", built, refined)


def _frozen(root: Path, months: dict[str, list[Row]] | None = None) -> dict[str, str]:
    """A corpus frozen before the test fetch, its seal open; each split file's text."""
    months = months or FROZEN_MONTHS
    _write(root, months)
    kept, _ = run_dedup([row for rows in months.values() for row in rows])
    freeze_windows(root, "o", run_split(kept, WINDOWS)[0], stats={})
    split.seal_path(root, "o").write_text(json.dumps(OPENED))
    return {n: (root / "o" / "splits" / f"{n}.jsonl").read_text() for n in frozen.FROZEN}


def _windows(root: Path) -> tuple[dict[str, str], list[str], dict[str, int]]:
    windows, _, removed = read_split(root, "o")
    earlier = {name: window_body(windows[name]) for name in frozen.FROZEN}
    return earlier, [row["id"] for row in windows["test"]], removed


def test_a_corpus_before_the_fetch_is_deduplicated_whole(tmp_path: Path) -> None:
    before = _frozen(tmp_path)
    earlier, test, removed = _windows(tmp_path)
    assert earlier == before and not test
    assert "late_change" not in removed


def test_the_test_fetch_adds_its_window_and_moves_no_frozen_row(tmp_path: Path) -> None:
    before = _frozen(tmp_path)
    late = _row("laterow", "2025-10-20")
    _write(tmp_path, {"2025-12": [TEST, late]})
    earlier, test, removed = _windows(tmp_path)
    assert earlier == before
    assert test == [TEST["id"]]
    assert removed["late_change"] == 1


def test_a_fetched_month_of_late_changes_alone_joins_no_window(tmp_path: Path) -> None:
    before = _frozen(tmp_path)
    _write(tmp_path, {"2025-11": [_row("laterow", "2025-10-20")]})
    earlier, test, removed = _windows(tmp_path)
    assert (earlier, test, removed["late_change"]) == (before, [], 1)


@pytest.mark.parametrize("change", ["exact", "near"])
def test_a_test_copy_of_a_frozen_example_is_left_out(tmp_path: Path, change: str) -> None:
    before = _frozen(tmp_path)
    copy = _row("copyrow", "2025-12-11", text=TRAIN["before"].removesuffix(" old"))
    if change == "near":
        copy["after"] += " x"
    _write(tmp_path, {"2025-12": [TEST, copy]})
    earlier, test, removed = _windows(tmp_path)
    assert (earlier, test) == (before, [TEST["id"]])
    assert removed["exact" if change == "exact" else "near_duplicate"] == 1


def test_a_test_change_reusing_a_frozen_change_id_is_in_neither_window(tmp_path: Path) -> None:
    before = _frozen(tmp_path)
    pick = _row("pickrow", "2025-12-12", change=TRAIN["change_id"])
    _write(tmp_path, {"2025-12": [TEST, pick]})
    earlier, test, removed = _windows(tmp_path)
    assert (earlier, test) == (before, [TEST["id"]])
    assert removed["reused_change_id"] == 1


def test_boilerplate_the_fetch_makes_common_takes_test_rows_and_no_frozen_one(
    tmp_path: Path,
) -> None:
    """Six rows sharing half their text pass the floor of five only once the test rows are in."""
    shared = " ".join(f"licence{i}notice" for i in range(40))

    def common(name: str, day: str) -> Row:
        return _row(name, day, text=f"{shared} {' '.join(f'{name}{i}' for i in range(34))}")

    names = ["alpha", "bravo", "carol", "delta", "eagle", "fjord", "gamma", "hotel"]
    early = [common(name, "2025-01-11") for name in names[:4]]
    before = _frozen(tmp_path, {**FROZEN_MONTHS, "2025-01": [TRAIN, *early]})
    later = [common(name, "2025-12-13") for name in names[4:]]
    # The case is real: one pass over everything would take frozen rows too.
    whole, _ = run_dedup([PILOT, TRAIN, *early, DEV, TEST, *later])
    assert not {row["id"] for row in early} & {row["id"] for row in whole}
    _write(tmp_path, {"2025-12": [TEST, *later]})
    earlier, test, removed = _windows(tmp_path)
    assert (earlier, test) == (before, [TEST["id"]])
    assert removed["boilerplate"] == len(later)


def test_a_fetched_corpus_without_frozen_windows_is_refused(tmp_path: Path) -> None:
    _frozen(tmp_path)
    _write(tmp_path, {"2025-12": [TEST]})
    (tmp_path / "o" / "manifest.json").unlink()
    with pytest.raises(SystemExit, match="no frozen windows"):
        read_split(tmp_path, "o")


def test_a_split_file_that_differs_from_its_manifest_is_refused(tmp_path: Path) -> None:
    _frozen(tmp_path)
    _write(tmp_path, {"2025-12": [TEST]})
    (tmp_path / "o" / "splits" / "train.jsonl").write_text("")
    with pytest.raises(SystemExit, match="differ from their manifest"):
        read_split(tmp_path, "o")


def test_a_frozen_example_whose_text_moved_is_refused(tmp_path: Path) -> None:
    """The manifest's digest covers ids alone, so the text is held to the refined row."""
    _frozen(tmp_path)
    _write(tmp_path, {"2025-01": [{**TRAIN, "after": "another"}], "2025-12": [TEST]})
    with pytest.raises(SystemExit, match="1 frozen examples are not among the refined ones"):
        read_split(tmp_path, "o")


def _halve(root: Path, out: Path, monkeypatch: pytest.MonkeyPatch, *extra: str) -> list[Row]:
    """`placebo_corpus.py` on the corpus; every row it writes to a half."""
    path = Path(__file__).resolve().parents[3] / "scripts" / "placebo_corpus.py"
    spec = importlib.util.spec_from_file_location("placebo_corpus", path)
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    argv = ["x", "--root", str(root), "--org", "o", "--out-root", str(out), *extra]
    monkeypatch.setattr(sys, "argv", argv)
    script.main()
    files = [p for half in ("o-a", "o-b") for p in refined_dir(out, half).glob("*.jsonl")]
    return [json.loads(line) for path in files for line in path.read_text().splitlines()]


def test_the_halves_of_a_fetched_corpus_hold_the_frozen_rows_and_the_test_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, other = tmp_path / "src", {**_row("otherrow", "2025-01-12"), "project": "q"}
    _frozen(root, {**FROZEN_MONTHS, "2025-01": [TRAIN, other]})
    late, pick = _row("laterow", "2025-10-20"), _row("pick", "2025-12-12", change="Itrainrow")
    _write(root, {"2025-12": [TEST, late, pick]})
    halves = _halve(root, tmp_path / "out", monkeypatch, "--dedup-org")
    assert {row["id"] for row in halves} == {r["id"] for r in (PILOT, TRAIN, other, DEV, TEST)}
    with pytest.raises(SystemExit, match="halve it with --dedup-org"):
        _halve(root, tmp_path / "out", monkeypatch)


def test_a_half_cut_after_the_fetch_loses_no_frozen_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The half's own share of boilerplate passes the floor once it holds the test rows."""
    shared = " ".join(f"licence{i}notice" for i in range(40))

    def common(name: str, day: str, own: int) -> Row:
        return _row(name, day, text=f"{shared} {' '.join(f'{name}{i}' for i in range(own))}")

    root, other = tmp_path / "src", {**_row("otherrow", "2025-01-12"), "project": "q"}
    early = [common(name, "2025-01-11", 34) for name in ("alpha", "bravo", "carol", "delta")]
    before = _frozen(root, {**FROZEN_MONTHS, "2025-01": [TRAIN, other, *early]})
    # Longer rows, so the shared text is too small a part of them to make them boilerplate.
    later = [common(name, "2025-12-13", 150) for name in ("echoes", "golfer", "kilos")]
    _write(root, {"2025-12": [TEST, *later]})
    earlier, test, _ = _windows(root)
    assert earlier == before and len(test) == 4
    _halve(root, tmp_path / "out", monkeypatch, "--dedup-org")
    halves = [read_split(tmp_path / "out", half) for half in ("o-a", "o-b")]
    # The case is real: deduplicated again, a half would lose frozen rows.
    held = [[row for rows in windows.values() for row in rows] for windows, _, _ in halves]
    assert any(len(run_dedup(rows)[0]) < len(rows) - 3 for rows in held)
    for name in frozen.FROZEN:
        read = {row["id"] for windows, _, _ in halves for row in windows[name]}
        assert read == {json.loads(line)["id"] for line in before[name].splitlines()}
    assert not any(count for _, _, removed in halves for count in removed.values())


def test_a_half_cut_after_the_fetch_keeps_deduplications_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run trains on the rows in this order, whatever order the month files list them in."""
    later = _row("aaarow", "2025-01-20")
    _write(tmp_path, {"2024-10": [PILOT], "2025-01": [later, TRAIN], "2025-12": [TEST]})
    shutil.rmtree(tmp_path / "o" / "examples")
    months = sorted(refined_dir(tmp_path, "o").glob("*.jsonl"))
    monkeypatch.setattr(frozen, "refined_month_files", lambda root, org: months)
    kept = [row["id"] for row in frozen.read_kept(tmp_path, "o").rows]
    assert kept == [row["id"] for row in (PILOT, TRAIN, later, TEST)]


def test_a_test_example_left_with_a_frozen_change_id_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another rule for reused Change-Ids cannot send a test-window example to training."""
    _frozen(tmp_path)
    pick = _row("pickrow", "2025-12-12", change=TRAIN["change_id"])
    _write(tmp_path, {"2025-12": [TEST, pick]})
    monkeypatch.setattr(frozen, "leave_out_reused_change_ids", lambda _, test: (list(test), 0))
    with pytest.raises(SystemExit, match="shares a frozen window's Change-Id"):
        read_split(tmp_path, "o")


def test_the_earlier_examples_are_the_months_before_the_fetch(tmp_path: Path) -> None:
    _frozen(tmp_path)
    before = earlier_examples(tmp_path, "o")
    _write(tmp_path, {"2025-11": [_row("laterow", "2025-10-20")], "2025-12": [TEST]})
    assert earlier_examples(tmp_path, "o") == before == [PILOT, TRAIN, DEV]
    assert len(refined_examples(tmp_path, "o")) == 5


def test_the_stages_after_the_fetch_report_the_frozen_windows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _frozen(tmp_path)
    _write(tmp_path, {"2025-12": [TEST, _row("laterow", "2025-01-20")]})
    where = argparse.Namespace(org="o", root=str(tmp_path))
    assert cli._stage_split(where) == 0
    counts = dict(line.split() for line in capsys.readouterr().out.splitlines())
    assert counts == {"pilot": "1", "train": "1", "dev": "1", "test": "1"}
    assert cli._stage_dedup(where) == 0
    out = capsys.readouterr().out
    assert "5 in, 4 kept" in out and "'late_change': 1" in out
    # What was frozen still comes out byte for byte: only its missing dedup counts are named.
    manifest = json.loads((tmp_path / "o" / "manifest.json").read_text())
    assert cli._reproduce(where, manifest) == [
        "the manifest records no dedup counts to compare against"
    ]
    # Freezing again, the manifest lost, takes no late change into training.
    (tmp_path / "o" / "manifest.json").unlink()
    assert cli._stage_freeze(where) == 0
    held = {n: (tmp_path / "o" / "splits" / f"{n}.jsonl").read_text() for n in frozen.FROZEN}
    assert held == before


def test_a_fetch_of_late_changes_alone_is_halved_with_the_organization_deduplicated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, other = tmp_path / "src", {**_row("otherrow", "2025-01-12"), "project": "q"}
    _frozen(root, {**FROZEN_MONTHS, "2025-01": [TRAIN, other]})
    _write(root, {"2025-11": [_row("laterow", "2025-01-20")]})
    with pytest.raises(SystemExit, match="halve it with --dedup-org"):
        _halve(root, tmp_path / "out", monkeypatch)
    halves = _halve(root, tmp_path / "out", monkeypatch, "--dedup-org")
    assert {row["id"] for row in halves} == {r["id"] for r in (PILOT, TRAIN, other, DEV)}


def test_a_planted_half_is_the_same_cut_before_the_fetch_or_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, other = tmp_path / "src", {**_row("otherrow", "2025-01-12"), "project": "q"}
    _frozen(root, {**FROZEN_MONTHS, "2025-01": [TRAIN, other]})
    plant = ("--dedup-org", "--plant", "1.0")
    before = _halve(root, tmp_path / "before", monkeypatch, *plant)
    _write(root, {"2025-11": [_row("laterow", "2025-01-20")], "2025-12": [TEST]})
    assert _halve(root, tmp_path / "after", monkeypatch, *plant) == before
    assert not list(refined_dir(tmp_path / "after", "o-a").glob("2025-1[12]*"))


def test_freezing_counts_the_drops_of_the_months_it_froze(tmp_path: Path) -> None:
    _frozen(tmp_path)
    _write(tmp_path, {"2025-12": [TEST]})
    (tmp_path / "o" / "manifest.json").unlink()
    for directory in (tmp_path / "o" / "examples", refined_dir(tmp_path, "o")):
        for month, count in (("2025-01", 2), ("2025-12", 50)):
            (directory / f"{month}.drops.json").write_text(json.dumps({"dropped": count}))
    assert cli._stage_freeze(argparse.Namespace(org="o", root=str(tmp_path))) == 0
    stats = json.loads((tmp_path / "o" / "manifest.json").read_text())["stats"]
    assert stats["built_drops"] == stats["refine_counts"] == {"dropped": 2}


def test_the_built_examples_can_leave_the_late_changes_out(tmp_path: Path) -> None:
    """A cherry-pick, late or in the test window, has a scored example's id and a bot's comment."""
    _frozen(tmp_path)
    late = {**DEV, "comments": ["Hint: Trailing whitespace"]}
    pick = {**late, "created": TEST["created"]}
    new = {**DEV, "id": "o:Inew:new.py:1", "change_id": "Inew"}
    _write(tmp_path, {"2025-12": [TEST, late, pick, new]})
    held = [PILOT, TRAIN, DEV, TEST]
    assert built_examples(tmp_path, "o", late=False) == held
    assert built_examples(tmp_path, "o") == [*held, late, pick, new]
    path = Path(__file__).resolve().parents[3] / "scripts" / "bot_sensitivity.py"
    spec = importlib.util.spec_from_file_location("bot_sensitivity", path)
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.automated_ids(tmp_path, ["o"]) == set()
