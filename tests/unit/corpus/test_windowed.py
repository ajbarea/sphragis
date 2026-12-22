"""Every reader of a corpus that holds the test window follows that corpus's seal."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from sphragis.corpus import split
from sphragis.corpus.load import (
    DERIVED,
    mark_derived,
    refined_dir,
    write_build_record,
    write_source_record,
)
from sphragis.corpus.lookup import read_windows
from sphragis.corpus.windowed import read_split, sealed_corpus
from sphragis.experiment.holdout import window_split

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
DAYS = {"pilot": "2024-10-10", "train": "2025-01-10", "dev": "2025-09-10", "test": "2025-12-10"}
OPENED = {"osf_update_at": "2026-12-19"}


def _text(windows: tuple[str, ...]) -> str:
    return "".join(
        json.dumps(
            {
                "id": f"o:{window}:f:1",
                "change_id": window,
                "project": "p",
                "org": "o",
                "created": f"{DAYS[window]} 00:00:00.000000000",
                "comments": [f"{window} comment"],
                "before": f"before {window}",
                "after": f"after {window}",
            }
        )
        + "\n"
        for window in windows
    )


def _corpus(
    root: Path,
    windows: tuple[str, ...] = tuple(DAYS),
    seal: dict | None = None,
    text: str | None = None,
) -> None:
    """A fetched and refined corpus `o`, holding one change in each of `windows`, or `text`."""
    text = _text(windows) if text is None else text
    built = root / "o" / "examples" / "2025-01.jsonl"
    built.parent.mkdir(parents=True)
    built.write_text(text)
    write_build_record(built, None, complete=True)
    refined = refined_dir(root, "o") / built.name
    refined.parent.mkdir(parents=True)
    refined.write_text(text)
    write_source_record(root, "o", built, refined)
    if seal is not None:
        split.seal_path(root, "o").write_text(json.dumps(seal))


def _half(root: Path, source_root: Path) -> None:
    """A half cut from `o`, as `placebo_corpus.py` leaves one."""
    refined = refined_dir(root, "o-a") / "2025-01.jsonl"
    refined.parent.mkdir(parents=True)
    refined.write_text(_text(tuple(DAYS)))
    mark_derived(root, "o-a", source_root=source_root, source_org="o")


@pytest.fixture
def on(monkeypatch: pytest.MonkeyPatch):
    return lambda day: monkeypatch.setattr(split, "today_utc", lambda: day)


@pytest.mark.parametrize(
    ("seal", "day"), [(None, "2027-02-01"), (OPENED, "2027-01-31"), ({}, "2027-02-01")]
)
def test_a_closed_seal_refuses_a_corpus_holding_the_window_to_every_reader(
    tmp_path: Path, on, seal: dict | None, day: str
) -> None:
    on(day)
    _corpus(tmp_path, seal=seal)
    with pytest.raises(ValueError, match="holds test-window examples; it is sealed"):
        read_split(tmp_path, "o")
    for eval_window in ("dev", "test"):
        with pytest.raises(ValueError, match="sealed"):
            window_split(tmp_path, "o", eval_window=eval_window)
    for windows in (["train"], ["test"]):
        with pytest.raises(SystemExit, match="sealed"):
            read_windows(tmp_path, "o", windows)


def test_an_open_seal_reads_the_earlier_windows_and_the_test_window(tmp_path: Path, on) -> None:
    on("2027-02-01")
    _corpus(tmp_path, seal=OPENED)
    windows, examples, _ = read_split(tmp_path, "o")
    assert examples == 4 and {name: len(rows) for name, rows in windows.items()} == dict.fromkeys(
        DAYS, 1
    )
    for eval_window in ("dev", "test"):
        train, held_out, read = window_split(tmp_path, "o", eval_window=eval_window)
        assert [r["change_id"] for r in train] == ["train"]
        assert [r["change_id"] for r in held_out] == [eval_window]
        assert read["source"].startswith(f"train -> {eval_window} windows")
    assert [r["change_id"] for r in read_windows(tmp_path, "o", ["test"])["test"]] == ["test"]


def test_a_corpus_without_the_window_reads_as_before_and_names_the_seal(tmp_path: Path, on) -> None:
    earlier = ("pilot", "train", "dev")
    _corpus(tmp_path, earlier)
    assert len(window_split(tmp_path, "o")[1]) == 1
    # Asked for by name, an empty test window is refused as sealed, not returned empty.
    for read in (
        lambda: window_split(tmp_path, "o", eval_window="test"),
        lambda: read_windows(tmp_path, "o", ["test"]),
    ):
        with pytest.raises((ValueError, SystemExit), match=r"test window is sealed .*seal\.json"):
            read()
    on("2027-02-01")
    split.seal_path(tmp_path, "o").write_text(json.dumps(OPENED))
    with pytest.raises(ValueError, match="holds no test examples"):
        window_split(tmp_path, "o", eval_window="test")


def test_a_half_is_under_the_seal_of_the_corpus_it_was_cut_from(tmp_path: Path, on) -> None:
    on("2027-02-01")
    source, halves = tmp_path / "source", tmp_path / "halves"
    _corpus(source)
    _half(halves, source)
    # A seal beside the half opens nothing: the source's is the one that governs.
    split.seal_path(halves, "o-a").write_text(json.dumps(OPENED))
    with pytest.raises(ValueError, match="sealed"):
        window_split(halves, "o-a", eval_window="test")
    split.seal_path(source, "o").write_text(json.dumps(OPENED))
    assert sealed_corpus(halves, "o-a") == (source.resolve(), "o")
    assert [r["change_id"] for r in window_split(halves, "o-a", eval_window="test")[1]] == ["test"]


def test_a_half_whose_source_is_not_on_this_machine_stays_sealed(tmp_path: Path, on) -> None:
    on("2027-02-01")
    source, halves = tmp_path / "source", tmp_path / "halves"
    _corpus(source, seal=OPENED)
    _half(halves, source)
    source.rename(tmp_path / "moved")
    with pytest.raises(ValueError, match="sealed"):
        window_split(halves, "o-a", eval_window="test")


def test_a_fetched_corpus_is_under_its_own_seal_whatever_a_derived_record_in_it_says(
    tmp_path: Path, on
) -> None:
    """The loader reads a corpus with built months as fetched and never opens the record, so
    following it here would open this corpus on another's seal."""
    on("2027-02-01")
    other = tmp_path / "other"
    _corpus(other, seal=OPENED)
    _corpus(tmp_path)
    mark_derived(tmp_path, "o", source_root=other, source_org="o")
    assert sealed_corpus(tmp_path, "o") == (tmp_path, "o")
    with pytest.raises(ValueError, match="sealed"):
        read_split(tmp_path, "o")


def _record(root: Path, org: str, source: object) -> None:
    refined_dir(root, org).mkdir(parents=True, exist_ok=True)
    (refined_dir(root, org) / DERIVED).write_text(json.dumps({"source": source}))


def test_a_half_of_a_half_is_under_the_first_corpus_s_seal(tmp_path: Path) -> None:
    _record(tmp_path, "c", {"root": str(tmp_path), "org": "b"})
    _record(tmp_path, "b", {"root": str(tmp_path), "org": "a"})
    assert sealed_corpus(tmp_path, "c") == (tmp_path, "a")


def test_derived_records_that_name_each_other_are_refused(tmp_path: Path) -> None:
    _record(tmp_path, "a", {"root": str(tmp_path), "org": "b"})
    _record(tmp_path, "b", {"root": str(tmp_path), "org": "a"})
    with pytest.raises(ValueError, match="name each other"):
        sealed_corpus(tmp_path, "a")


@pytest.mark.parametrize("source", [None, "a", {"root": "/x"}, {"org": "a"}])
def test_a_derived_record_without_a_source_is_refused(tmp_path: Path, source: object) -> None:
    _record(tmp_path, "a", source)
    with pytest.raises(ValueError, match="names no source"):
        sealed_corpus(tmp_path, "a")


def test_a_sealed_example_that_copies_an_earlier_one_is_refused_not_counted(
    tmp_path: Path, on
) -> None:
    """Deduplication would drop it and leave the test window empty, its count in the report."""
    on("2027-02-01")
    _corpus(tmp_path, text=_text(tuple(DAYS)).replace(" test", " dev"))
    with pytest.raises(ValueError, match="sealed"):
        read_split(tmp_path, "o")


def test_an_empty_corpus_and_a_change_outside_every_window_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, on
) -> None:
    _corpus(tmp_path / "empty", ())
    with pytest.raises((ValueError, SystemExit), match="no refined examples|empty"):
        read_split(tmp_path / "empty", "o")
    monkeypatch.setitem(DAYS, "later", "2026-11-20")
    on("2027-02-01")
    _corpus(tmp_path / "later", ("train", "later"), seal=OPENED)
    with pytest.raises(ValueError, match="1 unassigned"):
        read_split(tmp_path / "later", "o")


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", ["ai_trailers", "backport_share", "reviewer_overlap"])
def test_each_listing_script_follows_the_seal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, on, name: str
) -> None:
    script = _script(name)
    if name == "ai_trailers":
        monkeypatch.setattr(script, "http_transport", lambda: None)
        monkeypatch.setattr(script, "fetch_changes", lambda *a, **k: ([], {"count": 0}))
    out = tmp_path / "out.json"
    _corpus(tmp_path)
    # A real organization's name, which the trailer search needs for its host.
    (tmp_path / "o").rename(tmp_path / "openstack")
    monkeypatch.setattr(sys, "argv", [name, "--root", f"openstack={tmp_path}", "--out", str(out)])
    on("2027-02-01")
    with pytest.raises(SystemExit, match="sealed"):
        script.main()
    assert not out.exists()
    split.seal_path(tmp_path, "openstack").write_text(json.dumps(OPENED))
    script.main()
    assert "openstack" in json.loads(out.read_text())["orgs"]
