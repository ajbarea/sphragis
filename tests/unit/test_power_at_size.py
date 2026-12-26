"""`scripts/power_at_size.py`: the registered lift read from the simulation, power at a size."""

from __future__ import annotations

import importlib.util
import json
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from sphragis.corpus.chains import chains_sha256
from sphragis.experiment import length
from sphragis.experiment.partitions import K_MAX
from sphragis.measure.stats import Cluster

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


power_at_size = _load("power_at_size")
partition_sensitivity = sys.modules["partition_sensitivity"]

_CALIBRATION = {"pilot_estimate": 0.012, "sizing_bound_90": 0.015}


def _simulation(**fields: Any) -> dict:
    by_level = {
        "0.95": {"by_cells": {"2": {"lift": 0.04, "minimum_detectable_effect": 0.02}}},
        "0.975": {"by_cells": {"2": {"lift": 0.05, "minimum_detectable_effect": 0.025}}},
    }
    return {
        "org": "openstack",
        "runs": 4,
        "planned_changes": 2_017,
        "trials": 40,
        "resamples": 200,
        "redraw": 0.055,
        "cell_power": {"2": 0.9},
        "steps": 3,
        "spread_targets": _CALIBRATION,
        "by_target": {
            "sizing_bound_90": {"calibration": {"sigma_run": 0.003}, "by_level": by_level}
        },
        **fields,
    }


def _report(**fields: Any) -> dict:
    return {
        "org": "openstack",
        "window": "test",
        "changes": 1_800,
        "levels": [0.975, 0.95],
        "bounds": {"0.975": 0.025, "0.95": 0.02},
        "sensitivity": {
            "org": "openstack",
            "runs": 4,
            "planned_changes": 2_017,
            "cells": 2,
            "spread_target": "sizing_bound_90",
            "spread_targets": _CALIBRATION,
        },
        **length.stated(length.LeftOut((), length.RECORDED)),
        **fields,
    }


def test_the_lift_and_run_shift_are_the_ones_that_registered_each_bound() -> None:
    sigma_run, lifts = power_at_size.registered_lifts(_report(), _simulation())
    assert sigma_run == 0.003
    assert lifts == {0.975: {"lift": 0.05, "bound": 0.025}, 0.95: {"lift": 0.04, "bound": 0.02}}


@pytest.mark.parametrize(
    ("report", "simulation", "match"),
    [
        (_report(), _simulation(runs=24), "runs 4"),
        (_report(), _simulation(planned_changes=2_000), "planned_changes 2017"),
        (_report(), _simulation(org="wikimedia"), "org 'openstack'"),
        (_report(bounds={"0.975": 0.03, "0.95": 0.02}), _simulation(), "bound at 0.975"),
        (
            _report(),
            _simulation(spread_targets={**_CALIBRATION, "pilot_estimate": 0.02}),
            "calibrated on another pilot",
        ),
        (_report(org="wikimedia"), _simulation(), "report for 'wikimedia'"),
        (_report(**length.stated(None)), _simulation(), "left out for length is unknown"),
    ],
)
def test_a_report_read_under_another_simulation_is_refused(
    report: dict, simulation: dict, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        power_at_size.registered_lifts(report, simulation)


def _halves(pool: list) -> list:
    """The first pooled partition's halves, as `main` builds them."""
    first = partition_sensitivity._PARTITIONS[0]
    return [[c for c, p in pool if first[p] == side] for side in (0, 1)]


@pytest.fixture
def small_pool() -> list:
    """Four projects of binary-outcome changes, and admissible-looking partitions of them."""
    rng = random.Random(5)
    projects = [f"p{i}" for i in range(4)]
    pool = [
        (
            Cluster(f"c{i}", (float(rng.random() < 0.3),) * 2, (float(rng.random() < 0.3),) * 2),
            projects[i % 4],
        )
        for i in range(60)
    ]
    sides = [(0, 0, 1, 1), (0, 1, 0, 1), (0, 1, 1, 0), (1, 0, 0, 1)]
    partitions = [dict(zip(projects, sides[i % 4], strict=True)) for i in range(2 * K_MAX)]
    partition_sensitivity._init(partitions)
    return pool


def test_power_rises_with_the_lift_and_carries_its_monte_carlo_error(small_pool: list) -> None:
    simulation = _simulation()
    lifts = {0.95: {"lift": 0.0, "bound": 0.0}, 0.975: {"lift": 0.6, "bound": 0.3}}
    with ThreadPoolExecutor(2) as executor:
        out = power_at_size.power_at(
            executor,
            small_pool,
            changes=80,
            sigma_run=0.0,
            lifts=lifts,
            simulation=simulation,
            cells=2,
            pilot_halves=_halves(small_pool),
        )
    null, lifted = out[0.95]["power"], out[0.975]["power"]
    assert null < 0.3 < 0.9 < lifted
    for at in out.values():
        p = at["power"]
        assert at["mc_se"] == pytest.approx((p * (1 - p) / simulation["trials"]) ** 0.5)
    assert out[0.975]["lift"] == 0.6 and out[0.975]["bound"] == 0.3


def test_a_size_that_is_not_a_whole_count_is_refused(small_pool: list) -> None:
    with pytest.raises(ValueError, match="whole number"):
        power_at_size.power_at(
            None,
            small_pool,
            changes=0,
            sigma_run=0.0,
            lifts={},
            simulation=_simulation(),
            cells=2,
            pilot_halves=[],
        )


def test_the_trials_take_the_seed_the_simulation_ran_at() -> None:
    assert power_at_size.simulation_seed(_simulation(seed=7)) == 7
    # Simulations that predate the record ran at partition_sensitivity.py's default.
    assert power_at_size.simulation_seed(_simulation()) == (
        partition_sensitivity.parser.get_default("seed")
    )


def test_the_pilot_is_read_from_the_simulations_recorded_inputs() -> None:
    simulation = _simulation(inputs={"calibration_changes": "datasets/results/pp.json: changes"})
    assert power_at_size.recorded_pilot(simulation) == "pp.json"
    with pytest.raises(ValueError, match="records no pilot"):
        power_at_size.recorded_pilot(_simulation())


_NOISE = {"shared_by_change": 0.02, "per_example": 0.13}


def _main(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    report: dict | None = None,
    rebuilt_noise: tuple[float, float] = (0.02, 0.13),
    pilot: str = "pilot.json",
    placebo_arg: str | None = "placebo.json",
    pilot_fields: dict | None = None,
    chains: dict | None = None,
    **fields: Any,
) -> tuple[dict, dict]:
    """`main()` on a continuous simulation, its pool rebuilt in memory rather than from a corpus."""
    from sphragis.experiment.decomposition import metric_sesoi

    monkeypatch.chdir(ROOT)
    sesoi = metric_sesoi("logprob_per_token")
    projects = [f"p{i}" for i in range(4)]
    # Every outcome at 1.0: exact match's lift has no failure to move, so only a continuous
    # shift can find the lift, and the power below says the workers ran continuous.
    pool = [(Cluster(f"c{i}", (1.0,), (1.0,)), projects[i % 4]) for i in range(40)]
    sides = [(0, 0, 1, 1), (0, 1, 0, 1), (0, 1, 1, 0), (1, 0, 0, 1)]
    partitions = [dict(zip(projects, sides[i % 4], strict=True)) for i in range(2 * K_MAX)]
    simulation = (
        _simulation(
            metric="logprob_per_token",
            sesoi=sesoi,
            redraw=0.0,
            placebo="placebo.json",
            inputs={"calibration_changes": "results/pilot.json: changes"},
            pilot_changes=len(pool),
            partitions_pooled=len(partitions),
            partition_seeds_tried=50,
            change_by_run_noise=_NOISE,
            truth_shrinkage=0.7,
            seed=3,
        )
        | fields
    )
    report = report or _report(metric="logprob_per_token")
    report["sensitivity"]["file"] = "sim.json"
    for name, artifact in (
        ("report.json", report),
        ("sim.json", simulation),
        (pilot, pilot_fields or {}),
    ):
        (tmp_path / name).write_text(json.dumps(artifact))
    called: dict = {}

    def pools(*args: Any) -> tuple:
        called["metric"], called["pilot"], called["chain_of"] = args[6], args[7], args[8]
        return pool, partitions, 50, rebuilt_noise, 0.7

    monkeypatch.setattr(power_at_size, "pools", pools)
    monkeypatch.setattr(power_at_size, "ProcessPoolExecutor", ThreadPoolExecutor)
    argv = ["power_at_size.py", "--report", str(tmp_path / "report.json")]
    argv += ["--simulation", str(tmp_path / "sim.json")]
    argv += [] if placebo_arg is None else ["--placebo", placebo_arg]
    argv += ["--pilot", str(tmp_path / pilot), "--corpus", "c", "--admissible", "a.json"]
    if chains is not None:
        (tmp_path / "chains.json").write_text(json.dumps(chains))
        argv += ["--chains", str(tmp_path / "chains.json")]
    monkeypatch.setattr(sys, "argv", [*argv, "--out", str(tmp_path / "out.json"), "--workers", "2"])
    try:
        power_at_size.main()
    finally:
        partition_sensitivity._init([])
    return json.loads((tmp_path / "out.json").read_text()), called


def test_a_continuous_simulation_is_rerun_with_its_metric_pilot_and_sesoi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, called = _main(tmp_path, monkeypatch)
    assert called == {"metric": "logprob_per_token", "pilot": {}, "chain_of": None}
    assert out["cluster_unit"] == {"unit": "change", "file": None, "sha256": None}
    assert out["metric"] == "logprob_per_token" and out["changes"] == 1_800
    # Equal arms and no noise beyond the run shift: a lift of 0.05 is found, 0.04 nearly so.
    assert out["by_level"]["0.975"]["power"] > 0.9
    assert set(out["by_level"]) == {"0.975", "0.95"}


def _chains(**fields: Any) -> dict:
    train = {"clusters_by_change": 10, "clusters_by_chain": 9}
    return {
        "org": "openstack",
        "change_chain": {"I1": "I1", "I2": "I1"},
        "windows": {"train": train},
        **fields,
    }


def _by_chain(chains: dict) -> dict:
    """What an artifact drawn by `chains` records of them."""
    return {"cluster_unit": {"unit": "chain", "file": "c.json", "sha256": chains_sha256(chains)}}


@pytest.fixture
def no_trials(monkeypatch: pytest.MonkeyPatch) -> None:
    """The trials are other tests' subject: the chain tests read the pool's inputs, the record and
    the refusals."""
    at = {"power": 0.9, "mc_se": 0.05, "bound": 0.02, "detectable": 0.02, "cell_power": 0.9}
    monkeypatch.setattr(power_at_size, "power_at", lambda *a, **k: {0.975: at})


def test_a_simulation_by_chain_is_rebuilt_from_the_chains_it_drew(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_trials: None
) -> None:
    drawn = _by_chain(_chains())
    report = _report(metric="logprob_per_token", **drawn)
    # A field the read does not take leaves the digest, and so the file, the one drawn.
    out, called = _main(
        tmp_path,
        monkeypatch,
        report=report,
        pilot_fields=drawn,
        chains=_chains(generated="later"),
        **drawn,
    )
    assert called["chain_of"] == {"I1": "I1", "I2": "I1"}
    assert out["cluster_unit"] == {
        "unit": "chain",
        "file": str(tmp_path / "chains.json"),
        "sha256": drawn["cluster_unit"]["sha256"],
    }


@pytest.mark.parametrize(
    "other",
    [
        {"change_chain": {"I1": "I1", "I2": "I2"}},
        {"windows": {"train": {"clusters_by_change": 10, "clusters_by_chain": 8}}},
        {"org": "wikimedia"},
    ],
)
def test_other_chains_than_the_simulations_are_refused_wherever_they_come_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_trials: None, other: dict
) -> None:
    drawn, others = _by_chain(_chains()), _by_chain(_chains(**other))

    def run(report: dict, pilot: dict, chains: dict | None, simulation: dict) -> None:
        read = _report(metric="logprob_per_token", **report)
        _main(tmp_path, monkeypatch, report=read, pilot_fields=pilot, chains=chains, **simulation)

    with pytest.raises(SystemExit, match="not the chains file the simulation drew"):
        run(drawn, drawn, _chains(**other), drawn)
    with pytest.raises(SystemExit, match="the report names another cluster unit or chain file"):
        run(others, drawn, _chains(), drawn)
    with pytest.raises(SystemExit, match="the pilot names another cluster unit or chain file"):
        run(drawn, others, _chains(), drawn)


def test_the_unit_of_the_simulation_the_report_the_pilot_and_the_chains_must_agree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, no_trials: None
) -> None:
    drawn = _by_chain(_chains())
    by_change = _report(metric="logprob_per_token")
    by_chain = _report(metric="logprob_per_token", **drawn)
    with pytest.raises(SystemExit, match="drew by chain; --chains must match it"):
        _main(tmp_path, monkeypatch, report=by_chain, pilot_fields=drawn, **drawn)
    with pytest.raises(SystemExit, match="drew by change; --chains must match it"):
        _main(tmp_path, monkeypatch, chains=_chains())
    with pytest.raises(SystemExit, match="the report names another .* which drew by chain"):
        _main(
            tmp_path, monkeypatch, report=by_change, pilot_fields=drawn, chains=_chains(), **drawn
        )
    with pytest.raises(SystemExit, match="the report names another .* which drew by change"):
        _main(tmp_path, monkeypatch, report=by_chain)
    # A simulation by chain that records no digest, made too late to be pinned, names none.
    undated: dict[str, Any] = {"cluster_unit": {"unit": "chain", "file": "c.json"}}
    with pytest.raises(SystemExit, match="with no digest of it"):
        _main(
            tmp_path,
            monkeypatch,
            report=by_chain,
            pilot_fields=drawn,
            chains=_chains(),
            **undated,
        )


@pytest.mark.parametrize(
    ("chains", "expected"),
    [("", ""), ("0", ""), ("1", "--chains datasets/results/relation-chains-qt.json"), ("x", None)],
)
def test_the_sbatch_passes_the_frozen_chains_only_when_asked(
    chains: str, expected: str | None
) -> None:
    sbatch = (ROOT / "scripts" / "power_at_size.sbatch").read_text()
    block = sbatch[sbatch.index("CHAIN_ARGS=()") : sbatch.index('SIMULATION_NAME="$(basename')]
    script = f'set -eu\nORG=qt CHAINS="{chains}"\n{block}\necho "${{CHAIN_ARGS[*]:-}}"'
    ran = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
    assert (ran.stdout.strip() if ran.returncode == 0 else None) == expected
    assert '${CHAIN_ARGS[@]+"${CHAIN_ARGS[@]}"}' in sbatch


def test_a_rebuild_with_other_noise_or_a_read_on_another_metric_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="rebuilt noise"):
        _main(tmp_path, monkeypatch, rebuilt_noise=(0.03, 0.13))
    with pytest.raises(SystemExit, match="read on exact_match"):
        _main(tmp_path, monkeypatch, report=_report(metric="exact_match"))
    with pytest.raises(SystemExit, match="calibrated on pilot.json"):
        _main(tmp_path, monkeypatch, pilot="other-pilot.json")
    with pytest.raises(SystemExit, match="the simulation's 0.5"):
        _main(tmp_path, monkeypatch, sesoi=0.5)


def test_a_simulation_without_a_placebo_is_rerun_without_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A continuous simulation reads no placebo, so its power at size takes none either."""
    out, _ = _main(tmp_path, monkeypatch, placebo_arg=None, placebo=None)
    assert out["metric"] == "logprob_per_token"


@pytest.mark.parametrize(("given", "recorded"), [("placebo.json", None), (None, "placebo.json")])
def test_a_placebo_the_simulation_did_not_run_on_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: str | None, recorded: str | None
) -> None:
    with pytest.raises(SystemExit, match="was simulated on"):
        _main(tmp_path, monkeypatch, placebo_arg=given, placebo=recorded)


def test_a_calibrated_read_takes_its_ks_critical_p_which_must_be_the_simulations() -> None:
    critical = {"0.975": 0.011, "0.95": 0.024}
    simulation = _simulation(calibrated=True)
    simulation["by_target"]["sizing_bound_90"]["critical_p"] = critical
    report = _report(k_from={"calibrated": True, "critical_p": critical})
    assert power_at_size.registered_critical(report, simulation) == {0.975: 0.011, 0.95: 0.024}
    assert power_at_size.registered_critical(_report(k_from={}), _simulation()) is None
    with pytest.raises(ValueError, match="disagree"):
        power_at_size.registered_critical(_report(k_from={}), simulation)
    other = _report(k_from={"calibrated": True, "critical_p": {"0.975": 0.01, "0.95": 0.024}})
    with pytest.raises(ValueError, match="another critical p"):
        power_at_size.registered_critical(other, simulation)


def test_a_calibrated_critical_p_only_lowers_power(small_pool: list) -> None:
    """The read applies its critical p at any size, so power at size reads it too."""
    lifts = {0.975: {"lift": 0.3, "bound": 0.15}}
    with ThreadPoolExecutor(2) as executor:
        args = {
            "changes": 80,
            "sigma_run": 0.0,
            "lifts": lifts,
            "simulation": _simulation(),
            "cells": 2,
            "pilot_halves": _halves(small_pool),
        }
        plain = power_at_size.power_at(executor, small_pool, **args)
        tight = power_at_size.power_at(executor, small_pool, **args, critical={0.975: 0.0})
    assert plain[0.975]["power"] > 0.0 == tight[0.975]["power"]


def test_the_detectable_effect_at_size_is_the_simulations_own_bisection(small_pool: list) -> None:
    """Stage 1 report, "Sample size": a cell read at a smaller size is exploratory when it cannot
    detect δ there, so the effect it detects at the realised size is recorded beside power."""
    lifts = {0.975: {"lift": 0.05, "bound": 0.025}}
    simulation = _simulation(cell_power={"2": 0.5})
    with ThreadPoolExecutor(2) as executor:
        out = power_at_size.power_at(
            executor,
            small_pool,
            changes=80,
            sigma_run=0.0,
            lifts=lifts,
            simulation=simulation,
            cells=2,
            pilot_halves=_halves(small_pool),
        )[0.975]
        # The same bisection run by hand, on the same trials, finds the same lift.
        expected = partition_sensitivity.detectable_lift(
            lambda lift: partition_sensitivity.trials_at(
                executor,
                small_pool,
                size=80,
                lift=lift,
                sigma_run=0.0,
                redraw=simulation["redraw"],
                resamples=simulation["resamples"],
                seed=power_at_size.simulation_seed(simulation),
                levels=[0.975],
                runs=simulation["runs"],
                count=simulation["trials"],
            ),
            level=0.975,
            target_power=0.5,
            critical=None,
            continuous=False,
            steps=3,
        )
    assert out["cell_power"] == 0.5 and out["detectable_lift"] == expected
    assert out["detectable"] == partition_sensitivity.realised_effect(
        expected, continuous=False, pilot_halves=_halves(small_pool), seed=43
    )
    assert out["detectable"] > 0 and out["detectable_above"] is None


def test_a_cell_that_detects_nothing_under_the_bracket_records_its_top(small_pool: list) -> None:
    """A critical p of zero passes no trial: no lift reaches the cell's power, which is recorded,
    so the gate reads the cell exploratory rather than the script refusing it."""
    with ThreadPoolExecutor(2) as executor:
        out = power_at_size.power_at(
            executor,
            small_pool,
            changes=80,
            sigma_run=0.0,
            lifts={0.975: {"lift": 0.05, "bound": 0.025}},
            simulation=_simulation(),
            cells=2,
            pilot_halves=_halves(small_pool),
            critical={0.975: 0.0},
        )[0.975]
    assert out["detectable"] is None and out["detectable_lift"] is None
    assert out["detectable_above"] == partition_sensitivity.realised_effect(
        partition_sensitivity.LIFT_CEILING,
        continuous=False,
        pilot_halves=_halves(small_pool),
        seed=43,
    )


def test_the_steps_default_to_the_simulations_own() -> None:
    assert power_at_size.simulation_steps(_simulation(steps=7)) == 7
    without = {k: v for k, v in _simulation().items() if k != "steps"}
    assert power_at_size.simulation_steps(without) == partition_sensitivity.parser.get_default(
        "steps"
    )


def test_main_records_the_detectable_effect_and_the_sesoi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sphragis.experiment.decomposition import metric_sesoi

    out, _ = _main(tmp_path, monkeypatch)
    assert out["sesoi"] == metric_sesoi("logprob_per_token") and out["steps"] == 3
    for at in out["by_level"].values():
        # A continuous lift is its own effect.
        assert at["detectable"] == at["detectable_lift"] and at["cell_power"] == 0.9


def test_only_an_unreached_power_reads_as_detecting_nothing(
    small_pool: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any other error in the trials is raised, never read as exploratory."""

    real = power_at_size.trials_at

    def broken(*args: Any, **kwargs: Any) -> list:
        # The registered lift's power is read; a bisection step fails.
        if kwargs["lift"] != 0.05:
            raise ValueError("a trial failed")
        return real(*args, **kwargs)

    monkeypatch.setattr(power_at_size, "trials_at", broken)
    with pytest.raises(ValueError, match="a trial failed"), ThreadPoolExecutor(2) as executor:
        power_at_size.power_at(
            executor,
            small_pool,
            changes=80,
            sigma_run=0.0,
            lifts={0.975: {"lift": 0.05, "bound": 0.025}},
            simulation=_simulation(),
            cells=2,
            pilot_halves=_halves(small_pool),
        )
    assert issubclass(partition_sensitivity.PowerNotReached, ValueError)
