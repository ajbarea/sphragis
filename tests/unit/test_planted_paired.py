"""Check 5's runs against the unplanted runs of the same partitions, post hoc."""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Callable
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
        results[f"base|{half}"] = [
            {**row, "logprob_per_token": -2.0} for row in results[f"adapter:{half}|{half}|s{seed}"]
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
    pair["qt-a"]["rewritten"] = 0
    counted = planted_paired.count([{"partition": 3, "halves": pair}], "qt-a")
    assert counted["planted_not_above_zero_partitions"] == [3]
    assert counted["unplanted_estimate_negative_partitions"] == [3]
    assert (counted["planted_above_zero"], counted["difference_above_zero"]) == (0, 1)


def test_a_difference_the_sibling_alone_makes_is_not_the_halfs_own_gain(tmp_path: Path) -> None:
    """The sibling scores half a lower once planted, half a's own adapter scores it as before."""
    gain = {"qt-a": 0.1, "qt-b": 0.1}
    unplanted = _run(tmp_path, "unplanted.json", gain)
    run = json.loads(_run(tmp_path, "planted.json", gain).read_text())
    for i, row in enumerate(run["results"]["adapter:qt-b|qt-a|s2"]):
        row["logprob_per_token"] -= 0.05 + 0.001 * (i // 2)
    run["results"]["base|qt-a"][0]["logprob_per_token"] = -3.0
    drop = 0.05 + 0.001 * 5.5
    run["verdict"]["binding"]["qt-a"]["estimate"] += drop
    planted = tmp_path / "planted.json"
    planted.write_text(json.dumps(run))
    pair = planted_paired.read_pair(planted, unplanted, "qt")
    assert pair["qt-a"]["difference"]["estimate"] == pytest.approx(drop)
    assert pair["qt-a"]["difference"]["low"] > 0
    assert pair["qt-a"]["own_change"] == {"estimate": 0, "low": 0, "high": 0}
    assert pair["qt-a"]["sibling_change"]["estimate"] == pytest.approx(-drop)
    assert (pair["qt-a"]["held_out"], pair["qt-a"]["rescored"]) == (24, 1)
    pair["qt-a"]["rewritten"] = 7
    counted = planted_paired.count([{"partition": 3, "halves": pair}], "qt-a")
    assert (counted["own_change_above_zero"], counted["own_change_below_zero"]) == (0, 0)
    assert counted["sibling_change_below_zero"] == 1
    assert (counted["rescored_min"], counted["rewritten_max"]) == (1, 7)
    # One rescored example is too few changes for an interval, so none is read.
    assert pair["qt-a"]["own_over_base_change_on_rescored"] is None
    assert counted["on_rescored_read"] == 0


def test_text_harder_for_every_model_is_not_read_as_a_habit_lost(tmp_path: Path) -> None:
    """Rewritten text costs the base model and the sibling what it does not cost the half's own."""
    gain = {"qt-a": 0.1, "qt-b": 0.1}
    unplanted = _run(tmp_path, "unplanted.json", gain)
    run = json.loads(_run(tmp_path, "planted.json", gain).read_text())
    for arm, drop in (("adapter:qt-b|qt-b|s2", 0.01), ("adapter:qt-a|qt-b|s2", 0.3), ("base", 0.3)):
        for row in run["results"][arm if arm != "base" else "base|qt-b"]:
            row["logprob_per_token"] -= drop
    run["verdict"]["binding"]["qt-b"]["estimate"] += 0.29
    planted = tmp_path / "planted.json"
    planted.write_text(json.dumps(run))
    row = planted_paired.read_pair(planted, unplanted, "qt")["qt-b"]
    # Every example is rescored, so the two readings are one.
    assert row["own_over_base_change_on_rescored"] == row["own_over_base_change"]
    assert row["own_change"]["estimate"] == pytest.approx(-0.01)
    assert row["own_over_base_change"]["estimate"] == pytest.approx(0.29)
    assert row["sibling_over_base_change"]["estimate"] == pytest.approx(0, abs=1e-12)


def test_runs_that_cannot_be_paired_are_refused(tmp_path: Path) -> None:
    gain = {"qt-a": 0.1, "qt-b": 0.1}
    planted = _run(tmp_path, "planted.json", gain)
    with pytest.raises(ValueError, match="training seed"):
        planted_paired.read_pair(planted, _run(tmp_path, "s3.json", gain, seed=3), "qt")
    with pytest.raises(ValueError, match="same examples"):
        planted_paired.read_pair(planted, _run(tmp_path, "short.json", gain, n=22), "qt")


def _changed(path: Path, name: str, change: Callable[[dict], object]) -> Path:
    run = json.loads(path.read_text())
    change(run)
    out = path.with_name(name)
    out.write_text(json.dumps(run))
    return out


def test_a_run_on_another_metric_is_refused_whichever_of_the_two_it_is(tmp_path: Path) -> None:
    run = _run(tmp_path, "run.json", {"qt-a": 0.1, "qt-b": 0.1})
    other = _changed(run, "other.json", lambda r: r.update(metric="exact_match"))
    for pair in ((run, other), (other, run)):
        with pytest.raises(ValueError, match="is not read on logprob_per_token"):
            planted_paired.read_pair(*pair, "qt")


@pytest.mark.parametrize("arm", ["adapter:qt-a|qt-a|s2", "adapter:qt-b|qt-a|s2", "base|qt-a"])
def test_arms_that_scored_different_examples_are_refused(tmp_path: Path, arm: str) -> None:
    run = _run(tmp_path, "run.json", {"qt-a": 0.1, "qt-b": 0.1})
    short = _changed(run, "short.json", lambda r: r["results"][arm].pop())
    with pytest.raises(ValueError, match="the arms scored different examples of qt-a"):
        planted_paired.read_pair(short, short, "qt")


@pytest.mark.parametrize(
    ("arm", "name"),
    [("adapter:qt-a|qt-a|s2", "own"), ("adapter:qt-b|qt-a|s2", "sibling"), ("base|qt-a", "base")],
)
def test_an_arm_that_repeats_an_example_is_refused(tmp_path: Path, arm: str, name: str) -> None:
    """Keyed by id, the second row would replace the first and the run would read as whole."""
    run = _run(tmp_path, "run.json", {"qt-a": 0.1, "qt-b": 0.1})
    twice = _changed(run, "twice.json", lambda r: r["results"][arm].append(r["results"][arm][0]))
    with pytest.raises(ValueError, match=f"the {name} arm on qt-a repeats example ids .'qt-a0'."):
        planted_paired.read_pair(twice, run, "qt")


def test_a_difference_that_is_not_the_stored_readings_is_refused(tmp_path: Path) -> None:
    run = _run(tmp_path, "run.json", {"qt-a": 0.1, "qt-b": 0.1})

    def move(r: dict) -> None:
        r["verdict"]["binding"]["qt-b"]["estimate"] += 1e-6

    with pytest.raises(ValueError, match="the difference on qt-b is not the readings' own"):
        planted_paired.read_pair(_changed(run, "moved.json", move), run, "qt")


def _check(tmp_path: Path, files: dict[int, str]) -> Path:
    path = tmp_path / "planted-check-qt-code1.0.json"
    plant = {"qt-a": {"changed": 3}, "qt-b": {"changed": 40}}
    runs = [{"partition": p, "file": name, "plant": plant} for p, name in files.items()]
    path.write_text(
        json.dumps({"org": "qt", "convention": "code", "fraction": 1.0, "by_run": runs})
    )
    return path


def _main(check: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    out = check.with_name("paired.json")
    monkeypatch.setattr("sys.argv", ["planted_paired.py", "--check", str(check), "--out", str(out)])
    planted_paired.main()
    return json.loads(out.read_text())


def test_the_artifact_carries_the_plants_counts_and_the_total_over_both_halves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flat = {"qt-a": 0.1, "qt-b": 0.1}
    files = {}
    # The plant raises half a in both runs and half b in one, so 3 of 4 half-runs.
    for p, raised in ((1, {"qt-a": 0.3, "qt-b": 0.1}), (2, {"qt-a": 0.3, "qt-b": 0.3})):
        files[p] = _run(tmp_path, f"run-p{p}-plantcode1.0-rp1.0.json", raised).name
        _run(tmp_path, f"run-p{p}-rp1.0.json", flat)
    out = _main(_check(tmp_path, files), monkeypatch)
    assert out["difference_above_zero"] == 3
    assert {h: c["difference_above_zero"] for h, c in out["by_half"].items()} == {
        "qt-a": 2,
        "qt-b": 1,
    }
    for run in out["by_run"]:
        assert {h: r["rewritten"] for h, r in run["halves"].items()} == {"qt-a": 3, "qt-b": 40}
        assert run["unplanted_file"] == f"run-p{run['partition']}-rp1.0.json"


def test_a_check_that_names_an_unplanted_run_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Paired with itself it would read no difference at all, which looks like a plant unseen."""
    run = _run(tmp_path, "run-p1-rp1.0.json", {"qt-a": 0.1, "qt-b": 0.1})
    with pytest.raises(SystemExit):
        _main(_check(tmp_path, {1: run.name}), monkeypatch)
    assert "run-p1-rp1.0.json names no plant" in capsys.readouterr().err


def test_the_pages_state_what_a_pass_means_in_one_set_of_words() -> None:
    """The paragraph is the same on each page, and its totals over both files are theirs.
    `harvest.py` checks its other figures on the outcome-neutral page."""
    pages = [
        (ROOT / "docs" / page).read_text()
        for page in ("outcome-neutral.md", "registered-decisions.md", "research-log.md")
    ]
    start, end = "Check 5, as registered, asks", "no unplanted adapter scored planted text."
    blocks = {p[p.index(start) : p.index(end, p.index(start)) + len(end)] for p in pages}
    assert len(blocks) == 1
    words = " ".join(blocks.pop().split())
    halves = {
        org: json.loads((RESULTS / f"planted-paired-{org}-code1.0.json").read_text())["by_half"]
        for org in ("apache", "dotnet")
    }
    raised = sum(h["difference_above_zero"] for org in halves.values() for h in org.values())
    assert f"raised the contrast in {raised} of 40 half-runs" in words
    without = {o: sum(h["unplanted_above_zero"] for h in hs.values()) for o, hs in halves.items()}
    said = f"{without['apache']} of 20 half-runs on Apache and {without['dotnet']} of 20 on .NET"
    assert said in words


def test_the_marker_is_said_to_be_detected_on_its_size_not_on_its_pass() -> None:
    check = json.loads((RESULTS / "planted-check-dotnet-marker0.5.json").read_text())
    paired = json.loads((RESULTS / "planted-paired-dotnet-code1.0.json").read_text())
    assert [r["partition"] for r in check["by_run"]] == [r["partition"] for r in paired["by_run"]]
    smallest = min(h["estimate"] for r in check["by_run"] for h in r["halves"].values())
    largest = max(
        h["unplanted"]["estimate"] for r in paired["by_run"] for h in r["halves"].values()
    )
    for page in ("outcome-neutral.md", "registered-decisions.md"):
        words = " ".join((ROOT / "docs" / page).read_text().split())
        assert f"On .NET its smallest estimate is {smallest:+.4f}" in words
        assert f"against at most {largest:+.4f} on the same ten partitions without a plant" in words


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
        rewritten = {h: r["rewritten"] for h, r in pair["halves"].items()}
        assert rewritten == {h: run["plant"][h]["changed"] for h in run["halves"]}
    raised = [r["difference"]["low"] > 0 for p in paired["by_run"] for r in p["halves"].values()]
    assert paired["difference_above_zero"] == sum(raised)
    for half, counted in paired["by_half"].items():
        failed = [r["partition"] for r in check["by_run"] if r["halves"][half]["low"] <= 0]
        assert counted["planted_not_above_zero_partitions"] == failed
