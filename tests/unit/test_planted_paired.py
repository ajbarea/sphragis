"""Check 5's runs against the unplanted runs of the same partitions, post hoc."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "datasets" / "results"
_spec = importlib.util.spec_from_file_location(
    "planted_paired", ROOT / "scripts" / "planted_paired.py"
)
assert _spec is not None and _spec.loader is not None
planted_paired = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(planted_paired)


def _run(tmp_path: Path, name: str, gain: dict[str, float], *, seed: int = 2, n: int = 24) -> Path:
    """A run whose own adapter beats its sibling by `gain[half]`, give or take a fixed wobble."""
    results = {}
    for half, other in (("qt-a", "qt-b"), ("qt-b", "qt-a")):
        for name_, lead in ((half, gain[half]), (other, 0.0)):
            results[f"adapter:{name_}|{half}|s{seed}"] = [
                {
                    "id": f"{half}{i}",
                    "change_id": f"c-{half}{i // 2}",
                    "logprob_per_token": -1.0 + (lead + 0.01 * (-1) ** i if lead else 0.0),
                }
                for i in range(n)
            ]
    binding = {h: {"estimate": g, "low": g - 0.01, "high": g + 0.01} for h, g in gain.items()}
    path = tmp_path / name
    path.write_text(
        json.dumps(
            {
                "metric": "logprob_per_token",
                "seeds": [seed],
                "verdict": {"binding": binding},
                "results": results,
            }
        )
    )
    return path


def test_the_difference_is_the_planted_reading_less_the_unplanted_one(tmp_path: Path) -> None:
    planted = _run(tmp_path, "planted.json", {"qt-a": 0.005, "qt-b": 0.3})
    unplanted = _run(tmp_path, "unplanted.json", {"qt-a": -0.02, "qt-b": 0.3})
    pair = planted_paired.read_pair(planted, unplanted, "qt")
    assert pair["qt-a"]["difference"]["estimate"] == pytest.approx(0.025)
    # Half a does not read above zero with the plant, and the plant moved it all the same; half b
    # passes, and the plant did nothing there.
    assert pair["qt-a"]["planted"]["low"] < 0 < pair["qt-a"]["difference"]["low"]
    assert pair["qt-b"]["planted"]["low"] > 0
    assert pair["qt-b"]["difference"]["estimate"] == pytest.approx(0, abs=1e-12)
    counted = planted_paired.count([{"partition": 3, "halves": pair}], "qt-a")
    assert counted["planted_not_above_zero_partitions"] == [3]
    assert counted["unplanted_negative_partitions"] == [3]
    assert (counted["planted_above_zero"], counted["difference_above_zero"]) == (0, 1)


def test_runs_that_cannot_be_paired_are_refused(tmp_path: Path) -> None:
    gain = {"qt-a": 0.1, "qt-b": 0.1}
    planted = _run(tmp_path, "planted.json", gain)
    with pytest.raises(ValueError, match="training seed"):
        planted_paired.read_pair(planted, _run(tmp_path, "s3.json", gain, seed=3), "qt")
    with pytest.raises(ValueError, match="same examples"):
        planted_paired.read_pair(planted, _run(tmp_path, "short.json", gain, n=22), "qt")


@pytest.mark.parametrize("name", ["apache-code1.0", "dotnet-code1.0"])
def test_the_committed_pairs_are_the_check_5_runs_and_their_own_partitions(name: str) -> None:
    paired = json.loads((RESULTS / f"planted-paired-{name}.json").read_text())
    check = json.loads((RESULTS / f"planted-check-{name}.json").read_text())
    assert paired["status"].startswith("post hoc")
    for pair, run in zip(paired["by_run"], check["by_run"], strict=True):
        assert (pair["partition"], pair["planted_file"]) == (run["partition"], run["file"])
        assert f"-p{run['partition']}-" in pair["unplanted_file"]
        assert "plant" not in pair["unplanted_file"]
        assert {h: r["planted"] for h, r in pair["halves"].items()} == run["halves"]
    for half, counted in paired["by_half"].items():
        failed = [r["partition"] for r in check["by_run"] if r["halves"][half]["low"] <= 0]
        assert counted["planted_not_above_zero_partitions"] == failed
