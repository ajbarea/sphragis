"""The dev-window check that decides whether the sealed window may be projected."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "project_windows", ROOT / "scripts" / "project_windows.py"
)
assert _spec is not None and _spec.loader is not None
project_windows = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(project_windows)


@pytest.mark.parametrize(
    ("miss", "reading"),
    [(0.0, "holds"), (0.15, "holds"), (-0.15, "holds"), (0.151, "refuse"), (-0.199, "lower_bound")],
)
def test_only_an_over_prediction_refuses(miss: float, reading: str) -> None:
    """Over-predicting could overstate the window; under-predicting makes it a lower bound."""
    assert project_windows.dev_reading(miss, tolerance=0.15) == reading


def test_only_a_refused_member_is_sized_from_its_dev_rate() -> None:
    planned = project_windows.planned
    assert planned("holds", "apache", 10.0, 8.0) == {"test": 10.0}
    assert planned("lower_bound", "wikimedia", 10.0, 12.0) == {"test": 10.0}
    assert planned("refuse", "dotnet", 10.0, 8.0) == {"test": 8.0, "refused": 10.0}
    assert planned("refuse", "openstack", 10.0, 8.0) is None


def _projected(org: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """`main()` on .NET's counts and captured shares, for `org`."""
    captured = {"train": (0.98012449, 10), "dev": (0.78061906, 2), "test": (0.98849074, 12)}
    windows = {project_windows.WINDOWS[name]: value for name, value in captured.items()}

    def capture(cdf: object, first: str, last: str, fetch: str) -> dict:
        share, months = windows[(first, last)]
        return {"mean_captured": share, "months": [None] * months}

    for name in ("observations", "example_bearing", "lynden_bell"):
        monkeypatch.setattr(project_windows, name, lambda *a, **k: None)
    monkeypatch.setattr(project_windows, "last_collected", lambda *a: "2025-10")
    monkeypatch.setattr(project_windows, "window_capture", capture)
    counts = {"train": {"changes": 2_847}, "dev": {"changes": 385}}
    report, out = tmp_path / "report.json", tmp_path / "out.json"
    report.write_text(json.dumps({org: {"windows": counts}}))
    argv = ["x", "--root", str(tmp_path), "--org", org]
    monkeypatch.setattr(sys, "argv", [*argv, "--window-report", str(report), "--out", str(out)])
    try:
        project_windows.main()
    finally:
        written = json.loads(out.read_text())
    return written


def test_dotnet_is_planned_at_2925_with_the_refused_size_beside_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = _projected("dotnet", tmp_path, monkeypatch)
    assert out["dev_check"]["reading"] == "refuse"
    sizes = {name: int(out[name]["projected_changes"]) for name in ("test", "refused")}
    assert sizes == {"test": 2_925, "refused": 3_445}


def test_the_same_counts_leave_a_gerrit_organization_unprojected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="refusing to project"):
        _projected("openstack", tmp_path, monkeypatch)
    out = json.loads((tmp_path / "out.json").read_text())
    assert out["test"] is None and "refused" not in out
