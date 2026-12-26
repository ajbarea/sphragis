"""The H1 simulation's input guards: decoders, metrics, SESOI and K, and its continuous trial."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from sphragis.experiment import length

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "partition_sensitivity.py"
RUN = {"model_id": "m", "max_new_tokens": 256, "inference_dtype": ["float32"]}


ROOT = Path(__file__).resolve().parents[2]


def _simulate(tmp_path: Path, pilot: dict, placebo: dict) -> subprocess.CompletedProcess[str]:
    (tmp_path / "pilot.json").write_text(json.dumps(pilot))
    (tmp_path / "placebo.json").write_text(json.dumps(placebo))
    argv = ["--placebo", "placebo.json", "--corpus", "c", "--org", "openstack"]
    argv += ["--pilot", "pilot.json", "--projection", "p.json", "--admissible", "a.json"]
    return subprocess.run(
        [sys.executable, str(SCRIPT), *argv, "--out", "o.json"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_penalty_one_pilot_with_an_unrecorded_penalty_placebo_is_refused(tmp_path: Path) -> None:
    """A run that records no penalty decoded at the checkpoint's 1.1."""
    (tmp_path / "run1.json").write_text(json.dumps({**RUN, "repetition_penalty": [1.0]}))
    result = _simulate(tmp_path, {"run_files": ["run1.json"]}, RUN)
    assert result.returncode != 0
    assert "decoded as" in result.stderr


def test_a_pilot_recording_its_decoder_is_read_without_its_runs(tmp_path: Path) -> None:
    """Past the decoder check, the next input the test leaves out is the admissible list."""
    # As partition_pilot.py writes it: keys sorted.
    pilot = json.loads((ROOT / "datasets/results/partition-pilot-wikimedia-rp1.0.json").read_text())
    result = _simulate(tmp_path, pilot, {**RUN, "repetition_penalty": [1.0]})
    assert result.returncode != 0
    assert "decoded as" not in result.stderr
    assert "a.json" in result.stderr


def _module() -> ModuleType:
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("partition_sensitivity", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _likelihood(tmp_path: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    """The registered likelihood simulation's committed inputs, with `extra` arguments."""
    results = ROOT / "datasets/results"
    argv = ["--placebo", str(results / "likelihood-placebo-wikimedia-rp1.0.json")]
    argv += ["--corpus", "datasets/gerrit", "--org", "wikimedia"]
    argv += ["--pilot", str(results / "partition-pilot-wikimedia-likelihood.json")]
    argv += ["--projection", str(results / "project-windows-wikimedia-v3.json")]
    argv += ["--admissible", str(results / "admissible-partitions-wikimedia.json")]
    return subprocess.run(
        [sys.executable, str(SCRIPT), *argv, *extra, "--out", str(tmp_path / "o.json")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--metric", "logprob_per_token", "--redraw", "0.05"], "--redraw is binary churn"),
        (["--metric", "exact_match"], "the pilot is scored on logprob_per_token"),
        (["--metric", "logprob"], "invalid choice"),
        (["--metric", "logprob_per_token", "--runs", "45"], "outside"),
        (["--metric", "logprob_per_token", "--calibrate"], "--calibrate is registered for H2"),
        (["--metric", "logprob_per_token:other"], "the pilot is scored on logprob_per_token"),
    ],
)
def test_a_likelihood_simulation_refuses_inputs_it_cannot_read(
    tmp_path: Path, extra: list[str], message: str
) -> None:
    result = _likelihood(tmp_path, *extra)
    assert result.returncode != 0
    assert message in result.stderr
    assert not (tmp_path / "o.json").exists()


def test_a_likelihood_simulation_reads_no_placebo(tmp_path: Path) -> None:
    """Past every placebo check without one: the next input it fails on is the corpus."""
    results = ROOT / "datasets/results"
    argv = ["--corpus", str(tmp_path / "no-corpus"), "--org", "wikimedia"]
    argv += ["--pilot", str(results / "partition-pilot-wikimedia-likelihood.json")]
    argv += ["--projection", str(results / "project-windows-wikimedia-v3.json")]
    argv += ["--admissible", str(results / "admissible-partitions-wikimedia.json")]
    argv += ["--metric", "logprob_per_token", "--out", str(tmp_path / "o.json")]
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *argv], cwd=ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode != 0
    assert "placebo" not in result.stderr
    assert "corpus not current" in result.stderr
    assert not (tmp_path / "o.json").exists()


def test_exact_match_without_a_placebo_is_refused(tmp_path: Path) -> None:
    pilot = json.loads((ROOT / "datasets/results/partition-pilot-wikimedia-rp1.0.json").read_text())
    (tmp_path / "pilot.json").write_text(json.dumps(pilot))
    argv = ["--corpus", "c", "--org", "wikimedia", "--pilot", "pilot.json"]
    argv += ["--projection", str(ROOT / "datasets/results/project-windows-wikimedia-v3.json")]
    argv += ["--admissible", str(ROOT / "datasets/results/admissible-partitions-wikimedia.json")]
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *argv, "--out", "o.json"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "no placebo was given" in result.stderr


def test_a_continuous_pool_needs_the_pilot(tmp_path: Path) -> None:
    partition_sensitivity = _module()
    (tmp_path / "a.json").write_text("{}")
    with pytest.raises(SystemExit, match="no pilot was given"):
        partition_sensitivity.pools(
            tmp_path / "placebo.json",
            tmp_path,
            "wikimedia",
            tmp_path / "a.json",
            80,
            100,
            "logprob_per_token",
            None,
        )


def test_each_metric_sets_its_workers_continuity_and_sesoi(monkeypatch: pytest.MonkeyPatch) -> None:
    partition_sensitivity = _module()
    from sphragis.experiment.decomposition import SESOI, metric_sesoi

    monkeypatch.chdir(ROOT)
    assert partition_sensitivity.worker_args([], "exact_match", (0.0, 0.0)) == (
        [],
        False,
        SESOI,
        (0.0, 0.0),
    )
    registered = metric_sesoi("logprob_per_token")
    assert registered is not None and registered != SESOI
    assert partition_sensitivity.worker_args([], "logprob_per_token", (0.02, 0.13)) == (
        [],
        True,
        registered,
        (0.02, 0.13),
    )
    assert partition_sensitivity.worker_args([], "logprob_per_token:other", (0.0, 0.0))[2] == (
        registered
    )
    with pytest.raises(SystemExit, match="no registered SESOI"):
        partition_sensitivity.worker_args([], "logprob", (0.0, 0.0))
    with pytest.raises(SystemExit, match="no registered SESOI"):
        partition_sensitivity.worker_args([], "logprob_per_token:identifier", (0.0, 0.0))


def test_the_calibrated_critical_p_holds_the_null_at_alpha_and_never_loosens() -> None:
    """A hot null's alpha-quantile tightens the test; a cold one's never loosens the interval."""
    partition_sensitivity = _module()
    level = 0.975
    hot = [{"p": i / 1000} for i in range(1000)]
    hot[:20] = [{"p": 0.0}] * 20
    critical = partition_sensitivity.critical_p(hot, level)
    assert sum(t["p"] < critical for t in hot) / len(hot) <= 0.0125
    # A cold null's quantile sits above alpha, and the interval still decides.
    cold = [{"p": 0.5}] * 1000
    assert partition_sensitivity.critical_p(cold, level) == 0.5
    with pytest.raises(ValueError, match="needs null studies"):
        partition_sensitivity.critical_p([], level)
    at_alpha = {"p": 0.0125, "supported": {level: False}}
    assert not partition_sensitivity.supported(at_alpha, level, {level: 0.5})
    trial = {"p": 0.01, "supported": {level: True}}
    assert partition_sensitivity.supported(trial, level, None)
    assert not partition_sensitivity.supported(trial, level, {level: 0.01})
    assert partition_sensitivity.supported(trial, level, {level: 0.011})


def test_a_continuous_trial_shifts_by_its_lift_and_reads_against_its_sesoi() -> None:
    """With no noise and equal arms, the null estimate is 0 and a lift's is the lift itself."""
    partition_sensitivity = _module()
    from sphragis.experiment.partitions import K_MAX
    from sphragis.measure.stats import Cluster

    projects = [f"p{i}" for i in range(4)]
    pool = [(Cluster(f"c{i}", (-0.5, -0.7), (-0.5, -0.7)), projects[i % 4]) for i in range(40)]
    sides = [(0, 0, 1, 1), (0, 1, 0, 1), (0, 1, 1, 0), (1, 0, 0, 1)]
    partitions = [dict(zip(projects, sides[i % 4], strict=True)) for i in range(2 * K_MAX)]
    sesoi = 0.02
    partition_sensitivity._init(partitions, True, sesoi, (0.0, 0.0))
    try:
        levels = [0.975]
        null = partition_sensitivity.trial((pool, 40, 0.0, 0.0, 0.0, 200, 3, levels, 10, True))
        lifted = partition_sensitivity.trial((pool, 40, 0.05, 0.0, 0.0, 200, 3, levels, 10, False))
    finally:
        partition_sensitivity._init([])
    assert null["estimate"] == pytest.approx(0.0, abs=1e-12)
    assert null["absent"][0.975] and not null["supported"][0.975] and not null["disagree"]
    assert lifted["estimate"] == pytest.approx(0.05)
    assert lifted["supported"][0.975] and not lifted["absent"][0.975]


def test_a_continuous_null_reads_absent_against_the_sesoi_its_workers_were_given() -> None:
    """A noisy null whose interval is wider than exact match's SESOI and narrower than 0.5."""
    partition_sensitivity = _module()
    from sphragis.experiment.partitions import K_MAX
    from sphragis.measure.stats import Cluster

    projects = [f"p{i}" for i in range(4)]
    pool = [(Cluster(f"c{i}", (-0.5,), (-0.5,)), projects[i % 4]) for i in range(40)]
    sides = [(0, 0, 1, 1), (0, 1, 0, 1), (0, 1, 1, 0), (1, 0, 0, 1)]
    partitions = [dict(zip(projects, sides[i % 4], strict=True)) for i in range(2 * K_MAX)]
    job = (pool, 40, 0.0, 0.0, 0.0, 200, 3, [0.975], 10, False)
    read = {}
    try:
        for sesoi in (0.5, 0.001):
            partition_sensitivity._init(partitions, True, sesoi, (0.0, 0.2))
            read[sesoi] = partition_sensitivity.trial(job)
    finally:
        partition_sensitivity._init([])
    low = read[0.5]["estimate"] - (read[0.5]["high"][0.975] - read[0.5]["estimate"])
    assert read[0.5]["high"][0.975] - low > 2 * 0.01
    assert read[0.5]["absent"][0.975] and not read[0.001]["absent"][0.975]


def _h2_run(tmp_path: Path) -> Path:
    """One run of qt's halves with each half's matched foreign arm: change c0 carries a C++
    example, c1 only Python, c2 both."""
    rows = [
        {"id": "qt:c0:a.cpp:1:1", "change_id": "c0", "lp": -0.5},
        {"id": "qt:c1:b.py:1:1", "change_id": "c1", "lp": -0.5},
        {"id": "qt:c2:c.h:1:1", "change_id": "c2", "lp": -0.5},
        {"id": "qt:c2:d.py:1:1", "change_id": "c2", "lp": -0.5},
    ]
    results = {}
    for window, sibling, part in (("qt-a", "qt-b", rows[:2]), ("qt-b", "qt-a", rows[2:])):
        for trained in ("qt-a", "qt-b", f"foreign-aosp-for-{sibling}"):
            results[f"adapter:{trained}|{window}|s1"] = part
    path = tmp_path / "run.json"
    path.write_text(
        json.dumps({"seeds": [1], "corpora": {"qt-a": {}, "qt-b": {}}, "results": results})
    )
    return path


def test_an_h2_pilot_is_simulated_on_sibling_against_matched_foreign_on_cpp() -> None:
    from sphragis.experiment.decomposition import is_cpp
    from sphragis.experiment.power import cell_contrast, own_against_sibling

    assert cell_contrast({}) == (own_against_sibling, None)
    arms, keep = cell_contrast({"hypothesis": "H2", "foreign_source": "aosp"})
    assert arms("qt-a", "qt-b", 3) == (
        "adapter:qt-b|qt-a|s3",
        "adapter:foreign-aosp-for-qt-b|qt-a|s3",
    )
    assert keep is is_cpp
    for cell in ({"hypothesis": "H2"}, {"hypothesis": "H2", "foreign_source": "gitlab"}):
        with pytest.raises(ValueError, match="no cell is H2"):
            cell_contrast(cell)
    with pytest.raises(ValueError, match="no cell is H1 against 'aosp'"):
        cell_contrast({"foreign_source": "aosp"})


def test_an_h2_plan_reads_the_pilots_cpp_share_by_change(tmp_path: Path) -> None:
    partition_sensitivity = _module()
    pilot = {"run_files": [str(_h2_run(tmp_path))]}
    assert partition_sensitivity.cpp_change_share(pilot, "qt") == (2, 3)
    with pytest.raises(ValueError, match="scored no adapter:wikimedia-a"):
        partition_sensitivity.cpp_change_share(pilot, "wikimedia")


H2_PILOT = {"hypothesis": "H2", "foreign_source": "aosp"}
PLAN = {"org": "qt", "cells": None, "metric": "logprob_per_token", "placebo": None}


@pytest.mark.parametrize(
    ("pilot", "plan", "message"),
    [
        ({}, {"foreign_source": "aosp"}, "H1's cell against None, not against aosp"),
        (H2_PILOT, {"foreign_source": None}, "H2's cell against aosp, not against None"),
        (H2_PILOT, {"cells": [1, 2, 3]}, "H2 is read at 1, 2 or 4 cells"),
        (H2_PILOT, {"cells": [6]}, "H2 is read at 1, 2 or 4 cells"),
        (H2_PILOT, {"cells": [0]}, "H2 is read at 1, 2 or 4 cells"),
        (H2_PILOT, {"metric": "exact_match"}, "continuous metric"),
        (H2_PILOT, {"placebo": Path("placebo.json")}, "no placebo"),
        (H2_PILOT, {"projected": 29}, "19 planned C"),
        ({}, {"foreign_source": None, "cells": [0]}, "at least one"),
    ],
)
def test_a_plan_is_refused_for_another_cell_or_inputs_it_does_not_read(
    tmp_path: Path, pilot: dict, plan: dict, message: str
) -> None:
    partition_sensitivity = _module()
    pilot = {**pilot, "run_files": [str(_h2_run(tmp_path))]}
    args = {**PLAN, "foreign_source": "aosp", "projected": 300.0, **plan}
    with pytest.raises(ValueError, match=message):
        partition_sensitivity.plan_cell(pilot, **args)


def test_a_plan_reads_h1_at_every_cell_count_and_h2_at_one_two_or_four_on_its_cpp_share(
    tmp_path: Path,
) -> None:
    partition_sensitivity = _module()
    run = [str(_h2_run(tmp_path))]
    h1 = partition_sensitivity.plan_cell(
        {"run_files": run}, **{**PLAN, "foreign_source": None, "projected": 300.9}
    )
    # One to three admitted organizations, each two cells on the co-primary scores.
    assert h1 == ([2, 4, 6], 300, None)
    # A GitHub replication member is read alone, as one cell (`registered_read`).
    member = partition_sensitivity.plan_cell(
        {"run_files": run}, **{**PLAN, "org": "apache", "foreign_source": None, "projected": 300.0}
    )
    assert member[0] == [1]
    h2 = {**H2_PILOT, "run_files": run}
    plan = {**PLAN, "foreign_source": "aosp", "projected": 300.0}
    # Two of the pilot's three changes carry a C++ example: 200 of the 300 projected; by default
    # at one cell, at H2's registered two (s and s′) and at four, two per pair direction with Qt and
    # Chromium both admitted.
    assert partition_sensitivity.plan_cell(h2, **plan) == (
        [1, 2, 4],
        200,
        {"cpp_changes": 2, "changes": 3},
    )
    assert partition_sensitivity.plan_cell(h2, **{**plan, "cells": [1]})[0] == [1]
    assert partition_sensitivity.plan_cell(h2, **{**plan, "cells": [2, 1]})[0] == [1, 2]
    assert partition_sensitivity.plan_cell(h2, **{**plan, "cells": [4]})[0] == [4]


@pytest.mark.parametrize(
    "admitted", [("openstack", "qt"), ("openstack", "qt", "chromium")], ids=["one-way", "both-ways"]
)
def test_h2s_default_plan_covers_its_registered_cell_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, admitted: tuple[str, ...]
) -> None:
    """Every count `registered_read` gives H2 is one its simulation's bounds are read at, so the
    test read finds its bound (`cells.require_test_read`)."""
    from sphragis.experiment import decomposition

    partition_sensitivity = _module()
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", admitted)
    registered = decomposition.registered_read("qt", hypothesis="H2")["cells"]
    h2 = {**H2_PILOT, "run_files": [str(_h2_run(tmp_path))]}
    plan = {**PLAN, "foreign_source": "aosp", "projected": 300.0}
    assert registered in partition_sensitivity.plan_cell(h2, **plan)[0]
    assert partition_sensitivity.plan_cell(h2, **{**plan, "cells": [registered]})[0] == [registered]


def test_the_simulation_names_the_cell_it_simulates(tmp_path) -> None:
    sbatch = (ROOT / "scripts" / "partition_sensitivity.sbatch").read_text()
    assert 'FOREIGN_TAG="${FOREIGN_SOURCE:+-foreign$FOREIGN_SOURCE}"' in sbatch
    assert 'RESULT_SUFFIX="$RESULT_SUFFIX$FOREIGN_TAG"' in sbatch
    assert "partition-pilot-$ORG$FOREIGN_TAG$PILOT_TAG.json" in sbatch


def test_chains_are_drawn_only_from_a_pilot_read_under_chains(tmp_path: Path) -> None:
    """The committed pilot was read by change: asking to draw chains from it is refused."""
    result = _likelihood(
        tmp_path, "--metric", "logprob_per_token", "--chains", str(tmp_path / "chains.json")
    )
    assert result.returncode != 0
    assert "the pilot was read by change; --chains must match it" in result.stderr


def test_a_pilot_read_under_chains_is_not_simulated_by_change(tmp_path: Path) -> None:
    pilot = json.loads(
        (ROOT / "datasets/results/partition-pilot-wikimedia-likelihood.json").read_text()
    )
    pilot["cluster_unit"] = {"unit": "chain", "file": "c.json", "sha256": "0" * 64}
    result = _from_pilot(tmp_path, pilot)
    assert result.returncode != 0
    assert "the pilot was read by chain; --chains must match it" in result.stderr


def test_chains_are_drawn_only_from_the_file_the_pilot_read(tmp_path: Path) -> None:
    """The path alone would pass a chains file regenerated since the pilot read it."""
    chains = tmp_path / "chains.json"
    train = {"clusters_by_change": 1, "clusters_by_chain": 1}
    chains.write_text(
        json.dumps({"org": "wikimedia", "change_chain": {}, "windows": {"train": train}})
    )
    pilot = json.loads(
        (ROOT / "datasets/results/partition-pilot-wikimedia-likelihood.json").read_text()
    )
    pilot["cluster_unit"] = {"unit": "chain", "file": str(chains), "sha256": "0" * 64}
    result = _from_pilot(tmp_path, pilot, "--chains", str(chains))
    assert result.returncode != 0
    assert f"{chains} is not the chains file the pilot read" in result.stderr


def _from_pilot(tmp_path: Path, pilot: dict, *extra: str) -> subprocess.CompletedProcess:
    (tmp_path / "pilot.json").write_text(json.dumps(pilot))
    results = ROOT / "datasets/results"
    argv = ["--corpus", "datasets/gerrit", "--org", "wikimedia", "--metric", "logprob_per_token"]
    argv += ["--pilot", str(tmp_path / "pilot.json")]
    argv += ["--projection", str(results / "project-windows-wikimedia-v3.json")]
    argv += ["--admissible", str(results / "admissible-partitions-wikimedia.json")]
    return subprocess.run(
        [sys.executable, str(SCRIPT), *argv, *extra, "--out", str(tmp_path / "o.json")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_chain_pool_takes_each_chains_one_project(tmp_path: Path, monkeypatch) -> None:
    module = _module()
    rows = [
        {"change_id": "I1", "project": "p"},
        {"change_id": "I2", "project": "p"},
        {"change_id": "I3", "project": "q"},
    ]
    monkeypatch.setattr(module, "earlier_examples", lambda corpus, org: rows)
    from sphragis.measure.stats import Cluster

    clusters = [Cluster("chain-1", (1.0,), (0.0,)), Cluster("chain-3", (1.0,), (0.0,))]
    chain_of = {"I1": "chain-1", "I2": "chain-1", "I3": "chain-3"}
    pool = module.with_projects(clusters, Path("c"), "openstack", chain_of)
    assert [project for _, project in pool] == ["p", "q"]
    chain_of["I3"] = "chain-1"  # a chain spanning two projects has no one project
    with pytest.raises(SystemExit, match="maps to projects"):
        module.with_projects(clusters[:1], Path("c"), "openstack", chain_of)


def test_an_h2_simulation_against_an_unregistered_source_is_refused(tmp_path: Path) -> None:
    """Before any pilot is sized: the source is the registered one or nothing runs."""
    result = _likelihood(tmp_path, "--metric", "logprob_per_token", "--foreign-source", "aosp")
    assert result.returncode != 0
    assert "registered foreign source is chromium, not aosp" in result.stderr
    assert not (tmp_path / "o.json").exists()


def _spread_pilot() -> dict:
    """An H1 development pilot of Qt, by chain, its four spread points from these runs."""
    return {
        "org": "qt",
        "metric": "logprob_per_token",
        "per_run": [0.01, 0.012, 0.009, 0.011, 0.0105],
        "runs_left_out": [],
        "sizing": {"sd_upper": 0.002},
        "cluster_unit": {"unit": "chain", "file": "chains-qt.json", "sha256": "a" * 64},
    }


def _spread_read(pilot: dict, per_run: list[float], **fields: object) -> dict:
    from sphragis.experiment.partitions import spread_targets

    return {
        "org": "qt",
        "window": "test",
        "metric": "logprob_per_token",
        "runs": len(per_run),
        "changes": 812,
        "per_run": per_run,
        "cluster_unit": pilot["cluster_unit"],
        "k_from": {"spread_targets": spread_targets(pilot)},
        **length.stated(length.LeftOut((), length.RECORDED)),
        **fields,
    }


def _spread_args(tmp_path: Path) -> object:
    import argparse

    return argparse.Namespace(
        org="qt", metric="logprob_per_token", test_read=tmp_path / "read.json"
    )


def test_a_test_read_above_its_bound_gives_its_spread_k_and_size(tmp_path: Path) -> None:
    """The spread rule's simulation is of the read's own cell, at its K and realised size."""
    from statistics import stdev

    partition_sensitivity = _module()
    pilot = _spread_pilot()
    wide = [0.0, 0.01, 0.02, 0.005]
    out = partition_sensitivity.read_for_spread(
        _spread_read(pilot, wide), pilot, _spread_args(tmp_path)
    )
    assert out["spread"] == pytest.approx(stdev(wide)) and out["bound"] == 0.002
    assert (out["runs"], out["changes"]) == (4, 812)


@pytest.mark.parametrize(
    ("fields", "per_run", "match"),
    [
        ({}, [0.01, 0.0105, 0.011, 0.0102], "within its sizing bound"),
        ({"window": "development"}, None, "not the test window"),
        ({"org": "openstack"}, None, "openstack's read, not qt's"),
        ({"hypothesis": "H2", "foreign_source": "chromium"}, None, "reads"),
        ({"metric": "logprob_per_token:other"}, None, "is on"),
        ({"cluster_unit": {"unit": "change"}}, None, "not drawn as the pilot was"),
        ({"k_from": {"spread_targets": {"sizing_bound_90": 0.002}}}, None, "another pilot"),
        (length.stated(None), None, "left out for length is unknown"),
    ],
)
def test_a_spread_simulation_refuses_a_read_that_is_not_this_pilots_cell(
    tmp_path: Path, fields: dict, per_run: list[float] | None, match: str
) -> None:
    partition_sensitivity = _module()
    pilot = _spread_pilot()
    read = _spread_read(pilot, per_run or [0.0, 0.01, 0.02, 0.005], **fields)
    with pytest.raises(ValueError, match=match):
        partition_sensitivity.read_for_spread(read, pilot, _spread_args(tmp_path))


def test_a_test_read_spread_is_calibrated_only_on_a_miss() -> None:
    partition_sensitivity = _module()
    critical = {0.975: 0.01, 0.95: 0.02}
    # 2 of 200 supported at 97.5% (0.01, within 0.0125), 4 at 95% (0.02, within 0.025): holds.
    null = [{"supported": {0.975: i < 2, 0.95: i < 4}} for i in range(200)]
    assert partition_sensitivity.only_a_miss(null, [0.975, 0.95], critical) is None
    # 3 at 97.5% (0.015): a miss, so the critical p is kept.
    null = [{"supported": {0.975: i < 3, 0.95: i < 4}} for i in range(200)]
    assert partition_sensitivity.only_a_miss(null, [0.975, 0.95], critical) == critical


def test_a_test_read_takes_no_other_k(tmp_path: Path) -> None:
    partition_sensitivity = _module()
    pilot = _spread_pilot()
    read = _spread_read(pilot, [0.0, 0.01, 0.02, 0.005])
    with pytest.raises(ValueError, match="give no --runs"):
        partition_sensitivity.read_for_spread(read, pilot, _spread_args(tmp_path), runs_given=True)


@pytest.mark.parametrize(
    ("env", "args", "status"),
    [
        ({"TEST_READ": "read.json"}, "--test-read read.json", 0),
        ({"TEST_READ": "read.json", "RUNS": "40"}, "", 1),
        ({"TEST_READ": "read.json", "CALIBRATE": "1"}, "", 1),
        ({"TEST_READ": "read.json", "NULL_ONLY": "1"}, "", 1),
        ({}, "", 0),
    ],
)
def test_the_sbatch_passes_a_test_read_and_takes_nothing_beside_it(
    env: dict, args: str, status: int
) -> None:
    """The TEST_READ block of `partition_sensitivity.sbatch`, run by bash on its own."""
    sbatch = (ROOT / "scripts" / "partition_sensitivity.sbatch").read_text()
    start = sbatch.index("# TEST_READ=")
    end = sbatch.index("# CELLS=")
    script = (
        "COVERAGE_ARGS=(); RESULT_SUFFIX=''\n"
        + sbatch[start:end]
        + 'echo "${COVERAGE_ARGS[*]}|$RESULT_SUFFIX"\n'
    )
    run = subprocess.run(
        ["bash", "-c", script], env={"PATH": "/usr/bin:/bin", **env}, capture_output=True, text=True
    )
    assert run.returncode == status
    if status == 0:
        suffix = "-test-spread" if args else ""
        assert run.stdout.strip() == f"{args}|{suffix}"


def _stubbed_main(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The script with its corpus pool, workers and trials stubbed; its own checks run as is."""
    partition_sensitivity = _module()
    pool = [((f"c{i}",), f"p{i % 2}") for i in range(4)]
    monkeypatch.setattr(
        partition_sensitivity,
        "pools",
        lambda *a: (pool, [{"p0": 0, "p1": 1}], 1, (0.0, 0.0), None),
    )

    class _Executor:
        def __init__(self, *a: object, **k: object) -> None: ...

        def __enter__(self) -> _Executor:
            return self

        def __exit__(self, *a: object) -> None: ...

    monkeypatch.setattr(partition_sensitivity, "ProcessPoolExecutor", _Executor)
    monkeypatch.setattr(
        partition_sensitivity,
        "calibrate",
        lambda executor, pool, args, target, seen_at: {"sigma_run": target, "spread": target},
    )
    trial = {
        "supported": {0.975: False, 0.95: False},
        "absent": {0.975: True, 0.95: True},
        "disagree": False,
        "p": 0.5,
    }
    monkeypatch.setattr(partition_sensitivity, "_trials", lambda *a, count, **k: [trial] * count)
    return partition_sensitivity


def _run_main(
    partition_sensitivity: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *extra: str
) -> dict:
    """`main()` on the committed likelihood inputs, its null alone, at 10 null trials."""
    results = ROOT / "datasets/results"
    out = tmp_path / "o.json"
    argv = ["partition_sensitivity.py"]
    argv += ["--placebo", str(results / "likelihood-placebo-wikimedia-rp1.0.json")]
    argv += ["--corpus", "datasets/gerrit", "--org", "wikimedia"]
    argv += ["--pilot", str(results / "partition-pilot-wikimedia-likelihood.json")]
    argv += ["--projection", str(results / "project-windows-wikimedia-v3.json")]
    argv += ["--admissible", str(results / "admissible-partitions-wikimedia.json")]
    argv += ["--metric", "logprob_per_token", "--null-only", "--null-trials", "10"]
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "argv", [*argv, *extra, "--out", str(out)])
    partition_sensitivity.main()
    return json.loads(out.read_text())


def test_main_simulates_every_spread_point_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sphragis.experiment.partitions import SPREAD_TARGETS

    report = _run_main(_stubbed_main(monkeypatch), tmp_path, monkeypatch)
    assert report["points_simulated"] == list(SPREAD_TARGETS)
    assert list(report["by_target"]) == list(SPREAD_TARGETS)


@pytest.mark.parametrize("chosen", [["sizing_bound_90"], ["pilot_upper_99", "pilot_lower_90"]])
def test_main_simulates_only_the_spread_points_asked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chosen: list[str]
) -> None:
    """`--spread-target` keeps the named points alone, in the registry's order."""
    from sphragis.experiment.partitions import SPREAD_TARGETS

    extra = [a for label in chosen for a in ("--spread-target", label)]
    report = _run_main(_stubbed_main(monkeypatch), tmp_path, monkeypatch, *extra)
    expected = [label for label in SPREAD_TARGETS if label in chosen]
    assert report["points_simulated"] == expected
    assert list(report["by_target"]) == expected
    # Every point is still recorded as the pilot's; only the chosen ones are simulated.
    assert list(report["spread_targets"]) == list(SPREAD_TARGETS)


def test_main_refuses_a_spread_target_beside_a_test_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A test read is simulated at its own spread; a pilot point beside it is refused."""
    partition_sensitivity = _stubbed_main(monkeypatch)
    read = tmp_path / "read.json"
    read.write_text("{}")
    spread = {"runs": 20, "changes": 812, "spread": 0.01, "bound": 0.002}
    monkeypatch.setattr(partition_sensitivity, "read_for_spread", lambda *a, **k: spread)
    # The same read without a pilot point is simulated, at its own spread alone.
    report = _run_main(partition_sensitivity, tmp_path, monkeypatch, "--test-read", str(read))
    assert report["points_simulated"] == ["run_spread"]
    with pytest.raises(SystemExit, match="--spread-target is the pilot's"):
        _run_main(
            partition_sensitivity,
            tmp_path,
            monkeypatch,
            "--test-read",
            str(read),
            "--spread-target",
            "sizing_bound_90",
        )


def test_a_refused_rates_size_sizes_k_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The size a refused rate gives is simulated for K's null alone, and every simulation of that
    projection records it, so `k_coverage.py` can ask for its grid."""
    committed = ROOT / "datasets/results/project-windows-wikimedia-v3.json"
    projection = json.loads(committed.read_text())
    size = int(projection["test"]["projected_changes"])
    partition_sensitivity = _stubbed_main(monkeypatch)
    report = _run_main(partition_sensitivity, tmp_path, monkeypatch)
    assert (report["planned_changes"], report["refused_changes"]) == (size, None)
    refuses = ("--planned-from", "refused")
    with pytest.raises(SystemExit, match="refused no rate"):
        _run_main(partition_sensitivity, tmp_path, monkeypatch, *refuses)

    second = tmp_path / "projection.json"
    second.write_text(json.dumps({**projection, "refused": {"projected_changes": size + 520.9}}))
    given = ("--projection", str(second))
    report = _run_main(partition_sensitivity, tmp_path, monkeypatch, *given)
    assert (report["planned_changes"], report["refused_changes"]) == (size, size + 520)
    report = _run_main(partition_sensitivity, tmp_path, monkeypatch, *given, *refuses)
    assert (report["planned_changes"], report["refused_changes"]) == (size + 520, size + 520)
    assert "refused.projected_changes" in report["inputs"]["planned_changes"]
    # A full simulation there would give the bound the rule reads at the planned size alone.
    monkeypatch.setattr(sys, "argv", [a for a in sys.argv if a != "--null-only"])
    with pytest.raises(SystemExit, match="sizes K alone"):
        partition_sensitivity.main()


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"PLANNED_FROM": "refused", "NULL_ONLY": "1"}, "--planned-from refused|-refused-rate"),
        ({"PLANNED_FROM": "refused"}, None),
        ({"PLANNED_FROM": "refused", "NULL_ONLY": "1", "TEST_READ": "read.json"}, None),
        ({"PLANNED_FROM": "test"}, "|"),
        ({}, "|"),
        ({"PLANNED_FROM": "dev"}, None),
    ],
)
def test_the_sbatch_names_the_refused_rates_size(env: dict, expected: str | None) -> None:
    sbatch = (ROOT / "scripts" / "partition_sensitivity.sbatch").read_text()
    block = sbatch[sbatch.index("# PLANNED_FROM=") : sbatch.index("# CALIBRATE=1")]
    script = f"COVERAGE_ARGS=(); RESULT_SUFFIX=''\n{block}" + (
        'echo "${COVERAGE_ARGS[*]}|$RESULT_SUFFIX"\n'
    )
    env = {"PATH": "/usr/bin:/bin", **env}
    run = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
    assert (run.stdout.strip() or None) == expected


def test_a_scored_change_the_organizations_dedup_removes_keeps_its_project(
    tmp_path: Path,
) -> None:
    """Halves deduplicated apart score both copies of a pair that straddles them."""
    from sphragis.corpus.load import refined_dir, write_build_record, write_source_record
    from sphragis.corpus.pipeline import run_dedup
    from sphragis.measure.stats import Cluster

    row = {"path": "f.py", "org": "o", "comments": ["c"], "before": "a b c", "after": "a b d"}
    rows = [
        {**row, "id": f"o:{c}:f:1", "change_id": c, "project": p, "created": f"2025-01-{d} 00"}
        for c, p, d in (("I1", "p", 10), ("I2", "q", 11))
    ]
    assert len(run_dedup(rows)[0]) == 1
    built = tmp_path / "o" / "examples" / "2025-01.jsonl"
    refined = refined_dir(tmp_path, "o") / built.name
    for path in (built, refined):
        path.parent.mkdir(parents=True)
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    write_build_record(built, None, complete=True)
    write_source_record(tmp_path, "o", built, refined)
    pool = _module().with_projects([Cluster("I2", (1.0,), (0.0,))], tmp_path, "o")
    assert [project for _, project in pool] == ["q"]
