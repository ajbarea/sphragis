"""`relation_chains.py --test-window` writes the test window's chains beside the frozen file."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from sphragis.corpus import lookup
from sphragis.corpus.storage import write_snapshot

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "relation_chains.py"


def _change(number: int, day: str) -> dict[str, Any]:
    """A merged change of one patch set, whose commit is named after its number."""
    revision = {"_number": 1, "kind": "REWORK", "created": f"{day} 00:00:00.000000000"}
    return {
        "_number": number,
        "project": "p",
        "change_id": f"I{number}",
        "status": "MERGED",
        "created": f"{day} 00:00:00.000000000",
        "submitted": f"{day} 12:00:00.000000000",
        "current_revision": f"sha{number}",
        "revisions": {f"sha{number}": revision},
    }


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Runs the script on three merged changes: a development one, and two in the test window, the
    later of which was uploaded on top of the earlier before it merged."""
    asked: list[list[str]] = []
    examples = {"dev": ["I1"], "test": ["I2", "I3"]}

    def read(root: Path, org: str, windows: list[str]) -> dict[str, list[dict]]:
        asked.append(windows)
        return {w: [{"project": "p", "change_id": c} for c in examples.get(w, [])] for w in windows}

    monkeypatch.setattr(lookup, "read_windows", read)
    write_snapshot(tmp_path, "o", "2025-09", [_change(1, "2025-09-10")], record={})
    test = [_change(2, "2025-12-10"), _change(3, "2025-12-10")]
    write_snapshot(tmp_path, "o", "2025-12", test, record={})
    (tmp_path / "parents").mkdir()
    parents = {"sha1": ["x"], "sha2": ["y"], "sha3": ["sha2"]}
    held = json.dumps({"org": "o", "parents": parents})
    (tmp_path / "parents" / "2025-12.json").write_text(held)
    (tmp_path / "parents" / "2025-09.json").write_text(held)
    (tmp_path / "lookup.json").write_text(json.dumps({"org": "o", "projects": {}}))
    spec = importlib.util.spec_from_file_location("relation_chains", SCRIPT)
    assert spec and spec.loader
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    def _run(*extra: str) -> tuple[dict[str, Any], list[list[str]]]:
        out = tmp_path / "chains.json"
        argv = ["--root", tmp_path, "--org", "o", "--clones", tmp_path / "clones", "--out", out]
        argv += ["--lookup", tmp_path / "lookup.json", "--parents", tmp_path / "parents", *extra]
        monkeypatch.setattr(sys, "argv", ["relation_chains.py", *map(str, argv)])
        script.main()
        return json.loads(out.read_text()), asked

    return _run


def test_the_test_windows_chains_hold_its_changes_alone(run) -> None:
    report, asked = run("--test-window")
    assert asked == [["test"]]
    assert list(report["windows"]) == ["test"]
    chain = report["change_chain"]
    assert set(chain) == {"I2", "I3"} and chain["I2"] == chain["I3"]
    # The rule runs over every merged change held, the development one included.
    assert report["merged_changes"] == 3


@pytest.mark.parametrize("extra", [(), ("--test-window",)])
def test_a_month_without_its_parents_is_refused(run, tmp_path: Path, extra: tuple) -> None:
    """Its changes would link to nothing, and each would be resampled as its own chain."""
    if not extra:
        _before_the_fetch(tmp_path)
    (tmp_path / "parents" / "2025-09.json").unlink()
    with pytest.raises(SystemExit, match=r"no parents for \['2025-09'\]"):
        run(*extra)
    assert not (tmp_path / "chains.json").exists()


def _before_the_fetch(root: Path) -> None:
    (root / "o" / "raw" / "2025-12.ndjson.gz").unlink()


def test_the_frozen_file_holds_no_test_change(run, tmp_path: Path) -> None:
    _before_the_fetch(tmp_path)
    report, asked = run()
    assert asked == [["pilot", "train", "dev"]]
    assert set(report["change_chain"]) == {"I1"}


def test_the_test_windows_chains_never_replace_a_file(run, tmp_path: Path) -> None:
    (tmp_path / "chains.json").write_text("{}")
    with pytest.raises(SystemExit, match="a file of their own"):
        run("--test-window")


def test_the_frozen_file_is_not_rebuilt_once_the_test_fetch_is_in(run, tmp_path: Path) -> None:
    """A later change can sit on two earlier chains and join them."""
    _before_the_fetch(tmp_path)
    write_snapshot(tmp_path, "o", "2025-11", [_change(4, "2025-10-20")], record={})
    with pytest.raises(SystemExit, match="months from the test fetch"):
        run()
    assert not (tmp_path / "chains.json").exists()
