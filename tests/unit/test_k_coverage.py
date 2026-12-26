"""`k_coverage.py --registered-runs`: who may take a K the registration fixes."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from sphragis.experiment import length
from sphragis.experiment.decomposition import COPRIMARY_METRIC, H2_RUNS
from sphragis.experiment.partitions import COVERAGE_NULL_TRIALS, spread_targets

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "k_coverage.py"

PILOT = {
    "org": "qt",
    "window": "development",
    "metric": COPRIMARY_METRIC,
    "levels": [0.975, 0.95],
    "per_run": [0.004, -0.003, 0.006, 0.001, -0.002, 0.005],
    "runs_left_out": [],
    "sizing": {"runs": 10, "sd_upper": 0.008},
}


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("k_coverage", SCRIPT)
    assert spec and spec.loader
    k_coverage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(k_coverage)
    return k_coverage


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pilot: dict, runs: int) -> Path:
    simulation = {
        "org": "qt",
        "metric": pilot["metric"],
        "runs": runs,
        "null_trials": COVERAGE_NULL_TRIALS,
        "planned_changes": 1_000,
        "spread_targets": spread_targets(pilot),
        "by_target": {"sizing_bound_90": {"null_false_positive": {"0.975": 0.01, "0.95": 0.02}}},
        **{k: pilot[k] for k in ("hypothesis", "foreign_source") if k in pilot},
    }
    (tmp_path / "pilot.json").write_text(json.dumps(pilot))
    (tmp_path / "sim.json").write_text(json.dumps(simulation))
    out = tmp_path / "k-coverage-qt.json"
    argv = ["k_coverage.py", "--pilot", str(tmp_path / "pilot.json"), "--org", "qt"]
    argv += ["--grid", str(tmp_path / "sim.json"), "--registered-runs", str(runs)]
    monkeypatch.setattr(sys, "argv", [*argv, "--out", str(out)])
    _script().main()
    return out


def test_the_coprimary_score_takes_its_cells_k(tmp_path: Path, monkeypatch) -> None:
    out = json.loads(_run(tmp_path, monkeypatch, PILOT, 20).read_text())
    assert (out["runs"], out["registered_runs"], out["calibrated"]) == (20, 20, False)
    assert out["metric"] == COPRIMARY_METRIC


def test_the_whole_score_searches_the_grid(tmp_path: Path, monkeypatch) -> None:
    with pytest.raises(SystemExit, match="registered only for H2"):
        _run(tmp_path, monkeypatch, {**PILOT, "metric": "logprob_per_token"}, 20)


def test_h2_takes_its_registered_k_alone(tmp_path: Path, monkeypatch) -> None:
    h2 = {**PILOT, "metric": "logprob_per_token", "hypothesis": "H2"}
    h2 |= {"foreign_source": "chromium"}
    with pytest.raises(SystemExit, match=f"registered only for H2, at {H2_RUNS}"):
        _run(tmp_path, monkeypatch, h2, 35)


def test_h2_at_its_registered_k_is_read(tmp_path: Path, monkeypatch) -> None:
    h2 = {**PILOT, "metric": "logprob_per_token", "hypothesis": "H2"}
    h2 |= {"foreign_source": "chromium"}
    out = json.loads(_run(tmp_path, monkeypatch, h2, H2_RUNS).read_text())
    assert (out["runs"], out["hypothesis"], out["foreign_source"]) == (H2_RUNS, "H2", "chromium")


MEMBER = {
    **PILOT,
    "org": "dotnet",
    "metric": "logprob_per_token",
    "levels": [0.975],
}


def _at(size: int, rates: dict[int, float], refused: int | None = 3_445) -> list[tuple[str, dict]]:
    return [
        (
            f"{size}-k{k}.json",
            {
                "org": "dotnet",
                "metric": "logprob_per_token",
                "runs": k,
                "null_trials": COVERAGE_NULL_TRIALS,
                "planned_changes": size,
                "refused_changes": refused,
                "spread_targets": spread_targets(MEMBER),
                "by_target": {"sizing_bound_90": {"null_false_positive": {"0.975": rate}}},
            },
        )
        for k, rate in rates.items()
    ]


def _both(grid: list, refused: list) -> dict:
    return _script().both_sizes(MEMBER, grid, refused, org="dotnet", name="pilot")


@pytest.mark.parametrize(
    ("planned", "refused", "runs"),
    [
        ({10: 0.02, 12: 0.01}, {10: 0.02, 12: 0.02, 15: 0.01}, 15),
        ({10: 0.02, 12: 0.02, 15: 0.01}, {10: 0.01}, 15),
        ({10: 0.01}, {10: 0.01}, 10),
    ],
)
def test_a_refused_member_takes_the_larger_k_of_both_sizes(
    planned: dict, refused: dict, runs: int
) -> None:
    k = _both(_at(2_925, planned), _at(3_445, refused))
    assert (k["runs"], k["planned_changes"]) == (runs, 2_925)
    assert k["refused_rate"]["planned_changes"] == 3_445


def test_neither_grid_passes_for_the_other() -> None:
    held = {10: 0.01}
    with pytest.raises(ValueError, match="K is simulated at 3445 changes too"):
        _both(_at(2_925, held), [])
    with pytest.raises(ValueError, match="--grid is at 3445"):
        _both(_at(3_445, held), _at(2_925, held))
    with pytest.raises(ValueError, match="--refused-grid is at 2925 changes, not 3445"):
        _both(_at(2_925, held), _at(2_925, held))
    with pytest.raises(ValueError, match="no rate was refused"):
        _both(_at(2_925, held, None), _at(3_445, held, None))
    with pytest.raises(ValueError, match="different refused sizes"):
        _both(_at(2_925, held), _at(3_445, held, None))
    assert _both(_at(2_925, held, None), [])["refused_rate"] is None


def test_a_members_simulation_that_does_not_say_is_refused() -> None:
    """Made by a checkout before the rule, it would read as no rate refused."""
    old = _at(2_925, {10: 0.01})
    del old[0][1]["refused_changes"]
    with pytest.raises(ValueError, match="do not record refused_changes"):
        _both(old, [])


def test_the_command_reads_both_grids_and_names_each_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    (tmp_path / "pilot.json").write_text(json.dumps(MEMBER))
    grids = {"--grid": _at(2_925, {10: 0.01}), "--refused-grid": _at(3_445, {10: 0.02, 12: 0.01})}
    out = tmp_path / "k.json"
    argv = ["x", "--pilot", str(tmp_path / "pilot.json"), "--org", "dotnet", "--out", str(out)]
    for flag, grid in grids.items():
        argv.append(flag)
        for file, simulation in grid:
            (tmp_path / file).write_text(json.dumps(simulation))
            argv.append(str(tmp_path / file))
    monkeypatch.setattr(sys, "argv", argv)
    _script().main()
    assert json.loads(out.read_text())["runs"] == 12
    printed = capsys.readouterr().out
    assert "coverage K at 2925 changes: 10" in printed
    assert "coverage K at 3445 changes: 12" in printed
    monkeypatch.setattr(sys, "argv", [*argv, "--registered-runs", "10"])
    with pytest.raises(SystemExit, match="not sized"):
        _script().main()


def test_a_second_grid_is_no_part_of_a_registered_k(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(tmp_path, monkeypatch, PILOT, 20)
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--refused-grid", str(tmp_path / "sim.json")])
    with pytest.raises(SystemExit, match="and no other grid"):
        _script().main()


def test_another_organizations_artifact_gains_no_field() -> None:
    """The committed Gerrit artifacts predate the sizes and are reproduced as they are."""
    grid = [(f, {**s, "org": "openstack"}) for f, s in _at(1_000, {10: 0.01}, None)]
    k = _script().both_sizes({**MEMBER, "org": "openstack"}, grid, [], org="openstack", name="p")
    assert not {"planned_changes", "refused_rate"} & set(k)


def test_a_coverage_k_carries_its_pilots_count_and_refuses_an_unknown_one(
    tmp_path: Path, monkeypatch
) -> None:
    long = {"id": "x1", "prompt_tokens": 17_710, "target_tokens": 17_652}
    stated = length.stated(length.LeftOut((long,), length.RECORDED))
    out = json.loads(_run(tmp_path, monkeypatch, {**PILOT, **stated}, 20).read_text())
    assert out[length.KEY] == stated[length.KEY]
    # A pilot from before the rule states none, and its K stays valid.
    out = _run(tmp_path, monkeypatch, PILOT, 20)
    assert length.KEY not in json.loads(out.read_text())
    out.unlink()
    with pytest.raises(SystemExit, match=r"pilot\.json: .*left out for length is unknown"):
        _run(tmp_path, monkeypatch, {**PILOT, **length.stated(None)}, 20)
    assert not out.exists()
