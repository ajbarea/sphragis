"""H1 over repeated partitions: the sizing of K, the common-example guard, the cell."""

from __future__ import annotations

import json
import math
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from statistics import NormalDist, stdev

import pytest

from sphragis.corpus.chains import chains_sha256
from sphragis.experiment import cells, decomposition, length
from sphragis.experiment.cells import (
    CHAINS_PINNED_UNTIL,
    CHAINS_SHA256_BEFORE_RECORDED,
    REGISTERED_SENSITIVITIES,
    REGISTERED_SPREAD_TARGET,
    SPREAD_TARGETS,
    cluster_of,
    cluster_unit_of,
    sensitivity_bounds,
)
from sphragis.experiment.decomposition import COPRIMARY_METRIC, SESOI
from sphragis.experiment.grid import EvalRun, run_id
from sphragis.experiment.partitions import (
    BETA,
    COVERAGE_NULL_TRIALS,
    K_COVERAGE,
    K_GRID,
    K_MAX,
    K_MIN,
    MAX_DROPPED_SHARE,
    XI,
    chi2_quantile,
    common_runs,
    coverage_runs,
    h1_over_partitions,
    pilot_sizing,
    reproducibility,
    runs_needed,
    sd_bound,
    spread_targets,
)
from sphragis.measure.stats import one_sided_alpha


def test_reproducibility_is_ritzwoller_and_romanos_criterion() -> None:
    cv = 0.5 * (XI / NormalDist().inv_cdf(1 - BETA / 2)) ** 2
    tight = [0.001 * (i % 2) for i in range(12)]
    out = reproducibility(tight)
    assert out["critical_value"] == pytest.approx(cv)
    assert out["variance_of_mean"] == pytest.approx(stdev(tight) ** 2 / len(tight))
    assert out["holds"]
    assert not reproducibility([(-1) ** i * 0.2 for i in range(K_MAX)])["holds"]


@pytest.mark.parametrize(
    ("p", "df", "expected"),
    # Standard table values.
    [
        (0.10, 21, 13.240),
        (0.05, 10, 3.940),
        (0.5, 1, 0.4549),
        (0.975, 3, 9.348),
        (0.9, 40, 51.805),
        # Past the first bracket of 10 x df: the search must widen, not stop at its edge.
        (0.999, 1, 10.828),
        (1 - 1e-6, 3, 30.664),
    ],
)
def test_chi2_quantile_matches_the_table(p: float, df: int, expected: float) -> None:
    assert chi2_quantile(p, df) == pytest.approx(expected, abs=1e-3)


def test_runs_needed_is_the_sizing_formula_at_the_upper_bound() -> None:
    pilot = [0.02, -0.01, 0.005, 0.03, -0.02, 0.0, 0.01, 0.015, -0.005, 0.025, 0.012, -0.012]
    out = runs_needed(pilot)
    upper = stdev(pilot) * math.sqrt((len(pilot) - 1) / chi2_quantile(0.10, len(pilot) - 1))
    z = NormalDist().inv_cdf(1 - BETA / 2)
    assert out["sd_upper"] == pytest.approx(upper)
    assert out["formula"] == pytest.approx(2 * upper**2 * (z / XI) ** 2)
    assert out["runs"] == min(K_MAX, max(K_MIN, math.ceil(out["formula"])))


def test_sd_bounds_bracket_the_estimate_and_widen_with_confidence() -> None:
    pilot = [0.02, -0.01, 0.005, 0.03, -0.02, 0.0, 0.01, 0.015, -0.005, 0.025]
    s = stdev(pilot)
    lower, upper = sd_bound(pilot, 0.90, upper=False), sd_bound(pilot, 0.90, upper=True)
    assert lower < s < upper < sd_bound(pilot, 0.99, upper=True)
    assert upper == pytest.approx(s * math.sqrt(9 / chi2_quantile(0.10, 9)))
    assert lower == pytest.approx(s * math.sqrt(9 / chi2_quantile(0.90, 9)))


def test_runs_needed_clamps_to_the_burn_in_and_the_list() -> None:
    low, high = runs_needed([0.001, 0.0011, 0.0009]), runs_needed([0.2, -0.2, 0.1, -0.1])
    assert (low["runs"], low["clamped"]) == (K_MIN, "min")
    assert (high["runs"], high["clamped"]) == (K_MAX, "max")
    with pytest.raises(ValueError, match="at least two"):
        runs_needed([0.01])


def _results(
    seed: int, wins: dict[str, set[int]], n: int = 24, missing: int | None = None, org: str = "org"
):
    """Placebo results for one run: each half's own and sibling adapter on each half's changes."""
    results = {}
    halves = (f"{org}-a", f"{org}-b")
    wins = {h: wins[w] for h, w in zip(halves, ("org-a", "org-b"), strict=True)}
    for window, first in ((halves[0], 0), (halves[1], n)):
        for trained in halves:
            rows = [
                {
                    "id": f"x{i}",
                    "change_id": f"c{i}",
                    "exact_match": 1.0 if (trained == window and i in wins[window]) else 0.0,
                }
                for i in range(first, first + n)
                if i != missing
            ]
            results[run_id(EvalRun(f"adapter:{trained}", window, seed))] = rows
    return results


def test_a_cell_reads_the_mean_over_runs_on_common_examples() -> None:
    everything = {"org-a": set(range(24)), "org-b": set(range(24, 48))}
    nothing = {"org-a": set(), "org-b": set()}
    runs = [(_results(1, everything), 1), (_results(2, nothing), 2)]
    cell = h1_over_partitions(
        runs,
        org="org",
        runs_fixed=2,
        levels=[0.95],
        bounds={0.95: 0.5},
        bootstrap_seed=0,
        resamples=500,
    )
    assert cell["estimate"] == pytest.approx(0.5)
    assert cell["per_run"] == pytest.approx([1.0, 0.0])
    assert cell["examples"] == 48 and cell["dropped"] == 0
    assert set(cell["verdicts"]) == {0.95}


def test_runs_scored_on_different_examples_beyond_the_cap_are_refused() -> None:
    wins = {"org-a": set(), "org-b": set()}
    assert MAX_DROPPED_SHARE < 1 / 48
    with pytest.raises(ValueError, match="missing from some run"):
        common_runs([(_results(1, wins), 1), (_results(2, wins, missing=3), 2)], org="org")


def test_a_cell_reads_only_the_first_k_runs() -> None:
    same = {"org-a": set(range(0, 24, 2)), "org-b": set(range(24, 48, 2))}
    runs = [(_results(s, same), s) for s in range(1, K_MIN + 4)]
    cell = h1_over_partitions(
        runs,
        org="org",
        runs_fixed=K_MIN,
        levels=[0.95],
        bounds=None,
        bootstrap_seed=0,
        resamples=50,
    )
    assert cell["runs"] == K_MIN and cell["runs_computed"] == K_MIN + 3
    assert len(cell["per_run"]) == K_MIN and len(cell["runs_left_out"]) == 3
    assert set(cell["reproducibility"]) >= {"holds", "variance_of_mean"}


def test_a_cell_refuses_fewer_runs_than_k() -> None:
    same = {"org-a": set(), "org-b": set()}
    with pytest.raises(ValueError, match="fewer than the 5 fixed"):
        h1_over_partitions(
            [(_results(1, same), 1)],
            org="org",
            runs_fixed=5,
            levels=[0.95],
            bounds=None,
            bootstrap_seed=0,
        )


@pytest.mark.parametrize(("p", "df"), [(0.0, 3), (1.0, 3), (0.5, 0)])
def test_chi2_quantile_refuses_a_probability_or_df_outside_its_domain(p: float, df: int) -> None:
    with pytest.raises(ValueError, match="needs 0 < p < 1"):
        chi2_quantile(p, df)


def test_a_run_past_k_never_changes_the_cell() -> None:
    same = {"org-a": set(range(0, 24, 2)), "org-b": set(range(24, 48, 2))}
    runs = [(_results(s, same), s) for s in range(1, K_MIN + 1)]
    alone = h1_over_partitions(
        runs,
        org="org",
        runs_fixed=K_MIN,
        levels=[0.95],
        bounds=None,
        bootstrap_seed=0,
        resamples=50,
    )
    # A run past K missing examples, far beyond the refusal share, must neither refuse the cell
    # nor shrink the examples it reads.
    extra = (_results(K_MIN + 1, same, missing=3), K_MIN + 1)
    extra[0].update({k: rows[:10] for k, rows in extra[0].items()})
    with_extra = h1_over_partitions(
        [*runs, extra],
        org="org",
        runs_fixed=K_MIN,
        levels=[0.95],
        bounds=None,
        bootstrap_seed=0,
        resamples=50,
    )
    assert with_extra["examples"] == alone["examples"] == 48
    assert with_extra["estimate"] == alone["estimate"]
    assert with_extra["intervals"] == alone["intervals"]
    assert len(with_extra["runs_left_out"]) == 1


def test_a_cell_refuses_fewer_than_two_runs() -> None:
    same = {"org-a": set(), "org-b": set()}
    with pytest.raises(ValueError, match="at least two runs"):
        h1_over_partitions(
            [(_results(1, same), 1)],
            org="org",
            runs_fixed=1,
            levels=[0.95],
            bounds=None,
            bootstrap_seed=0,
        )


def test_sensitivity_bounds_read_the_named_spread_target_and_cell_count() -> None:
    def at(one: float, two: float) -> dict:
        return {
            "by_cells": {
                "1": {"minimum_detectable_effect": one},
                "2": {"minimum_detectable_effect": two},
            }
        }

    artifact = {
        "by_target": {
            "pilot_estimate": {"by_level": {"0.975": at(0.024, 0.026), "0.95": at(0.022, 0.024)}}
        }
    }
    assert sensitivity_bounds(artifact, "pilot_estimate", [0.975, 0.95], cells=1) == {
        0.975: 0.024,
        0.95: 0.022,
    }
    assert sensitivity_bounds(artifact, "pilot_estimate", [0.975, 0.95], cells=2) == {
        0.975: 0.026,
        0.95: 0.024,
    }
    with pytest.raises(ValueError, match="no spread target"):
        sensitivity_bounds(artifact, "sizing_bound_90", [0.975], cells=1)
    with pytest.raises(ValueError, match="no bound for 3"):
        sensitivity_bounds(artifact, "pilot_estimate", [0.975], cells=3)
    h2 = artifact | {"hypothesis": "H2", "foreign_source": "aosp"}
    with pytest.raises(ValueError, match=r"not \('H1', None\)"):
        sensitivity_bounds(h2, "pilot_estimate", [0.975], cells=1)


def test_pilot_sizing_reads_the_pilot_and_refuses_a_reading_at_another_k() -> None:
    assert pilot_sizing({"sizing": {"runs": 24}}, "pilot", org="openstack") == 24
    assert pilot_sizing({"k_source": "all runs", "sizing": {"runs": 24}}, "p", org="qt") == 24
    reading = {"k_source": "pilot.json: sizing.runs", "sizing": {"runs": 22}}
    with pytest.raises(ValueError, match="read its K from"):
        pilot_sizing(reading, "k24", org="openstack")
    with pytest.raises(ValueError, match="no sizing.runs"):
        pilot_sizing({"sizing": {}}, "empty", org="openstack")
    checked = {"sizing": {"runs": 10}, "lexer_sure": {"examples_dropped": 70}}
    with pytest.raises(ValueError, match="without lexer-unsure rows"):
        pilot_sizing(checked, "lexer-sure", org="qt")
    assert pilot_sizing({**checked, "lexer_sure": None}, "pilot", org="qt") == 10


def test_sensitivity_bounds_name_a_missing_level() -> None:
    artifact = {"by_target": {"t": {"by_level": {"0.95": {"by_cells": {"1": {}}}}}}}
    with pytest.raises(ValueError, match="no bound at level 0.975"):
        sensitivity_bounds(artifact, "t", [0.975], cells=1)


def test_a_cell_carries_the_inputs_of_the_readings_beside_the_pass_rule() -> None:
    """p-value and standard error from the interval's own draws; meaningful clears the SESOI."""
    everything = {"org-a": set(range(24)), "org-b": set(range(24, 48))}
    some = {"org-a": set(range(0, 24, 2)), "org-b": set(range(24, 48, 2))}
    runs = [(_results(1, everything), 1), (_results(2, some), 2)]
    cell = h1_over_partitions(
        runs,
        org="org",
        runs_fixed=2,
        levels=[0.975, 0.95],
        bounds=None,
        bootstrap_seed=0,
        resamples=500,
    )
    assert 0.0 <= cell["p_one_sided"] <= 1.0 and cell["bootstrap_se"] > 0
    for level, interval in cell["intervals"].items():
        assert cell["meaningful"][level] == (interval["low"] > SESOI)
        if interval["low"] > 0:
            assert cell["p_one_sided"] <= (1 - level) / 2


@pytest.mark.parametrize(
    ("wins", "every_run", "bound", "verdict"),
    [
        ({"org-a": set(range(0, 24, 2)), "org-b": set(range(24, 48, 2))}, True, 0.4, "supported"),
        ({"org-a": set(), "org-b": set()}, True, 0.4, "bounded"),
        # Inside the registered bound but not the SESOI: the margin is the SESOI.
        ({"org-a": {0}, "org-b": set()}, False, 0.4, "inconclusive"),
        ({"org-a": {0}, "org-b": set()}, False, 0.01, "inconclusive"),
    ],
)
def test_a_cell_written_to_json_reads_the_same_through_the_replication_gate(
    monkeypatch: pytest.MonkeyPatch, wins: dict, every_run: bool, bound: float, verdict: str
) -> None:
    monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", ("apache",))
    # Apache stands for a member whose ten check 5 runs registered the code plant.
    monkeypatch.setattr(cells, "PLANT_BY_ORG", {**cells.PLANT_BY_ORG, "apache": ("code", 1.0)})
    nothing = {"org-a": set(), "org-b": set()}
    runs = [
        (_results(s, wins if every_run or s == 1 else nothing, org="apache"), s)
        for s in range(1, 5)
    ]
    level = decomposition.REPLICATION_CONFIDENCE
    cell = h1_over_partitions(
        runs,
        org="apache",
        runs_fixed=4,
        levels=[level],
        bounds={level: bound},
        bootstrap_seed=7,
        resamples=10_000,
    )
    assert cell["verdicts"][level] == verdict
    calibration = {"pilot_estimate": 0.01, "sizing_bound_90": 0.02}
    report = {
        **cell,
        "window": "test",
        "lora_rank": 32,
        "planted_convention": {
            "passed": True,
            "convention": "code",
            "fraction": 1.0,
            **length.stated(length.LeftOut((), length.RECORDED)),
        },
        "run_files": ["run-1.json"],
        "outcome_neutral_runs": [{"file": "run-1.json", "recorded": True, "holds": True}],
        **length.stated(length.LeftOut((), length.RECORDED)),
        "metric": "logprob_per_token",
        "positive_control": {
            "name": "positive_control_crossed:apache",
            "passed": True,
            "evidence": {
                "runs": 4,
                "metric": "logprob_per_token",
                "confidence": 0.95,
                "low": 0.1,
            },
        },
        "without": {
            name: {"estimate": cell["estimate"], "intervals": cell["intervals"]}
            for name in REGISTERED_SENSITIVITIES
        },
        "levels": [level],
        "k_from": {
            "kind": "k_coverage",
            "org": "apache",
            "runs": 4,
            "spread_targets": calibration,
            "metric": "logprob_per_token",
            "planned_changes": cell["changes"] + 1,
            "refused_changes": None,
        },
        "sensitivity": {
            "metric": "logprob_per_token",
            "org": "apache",
            "refused_changes": None,
            "cells": 1,
            "runs": 4,
            "spread_target": "sizing_bound_90",
            "spread_targets": calibration,
            "planned_changes": cell["changes"] + 1,
        },
    }
    by_cells = {"1": {"minimum_detectable_effect": bound}}
    simulation = {
        "org": "apache",
        "runs": 4,
        "planned_changes": cell["changes"] + 1,
        "spread_targets": calibration,
        "by_target": {"sizing_bound_90": {"by_level": {str(level): {"by_cells": by_cells}}}},
    }
    power = {
        "org": "apache",
        "changes": cell["changes"],
        "planned_changes": cell["changes"] + 1,
        "spread_target": "sizing_bound_90",
        "cells": 1,
        "trials": 1_000,
        "by_level": {
            str(level): {
                "bound": bound,
                "power": 0.5,
                "mc_se": (0.25 / 1_000) ** 0.5,
                "detectable": 0.012,
            }
        },
    }
    loaded = json.loads(json.dumps({"report": report, "simulation": simulation, "power": power}))
    out = decomposition.replication_gate(
        {"apache": loaded["report"]},
        simulations={"apache": loaded["simulation"]},
        powers={"apache": loaded["power"]},
    )
    assert out["cells"]["apache"]["verdict"] == verdict
    assert out["partial_conjunction"]["at_least"] == (verdict == "supported")
    assert out["cells"]["apache"]["size"]["realised"] == cell["changes"]
    assert out["below_projection"] == ["apache"]
    assert out["cells"]["apache"]["size"]["power"] == {
        level: {
            "power": 0.5,
            "mc_se": (0.25 / 1_000) ** 0.5,
            "detectable": 0.012,
            "detectable_above": None,
        }
    }


@pytest.mark.parametrize(
    ("artifact", "match"),
    [
        ({"window": "test", "sizing": {"runs": 24}}, "test window"),
        ({"org": "llvm", "sizing": {"runs": 24}}, "llvm's pilot"),
        ({"org": "apache", "sizing": {"runs": True}}, "got True"),
        ({"org": "apache", "sizing": {"runs": 0}}, "got 0"),
    ],
)
def test_k_comes_from_the_organizations_own_development_pilot(artifact: dict, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        pilot_sizing(artifact, "pilot", org="apache")


def test_a_test_read_sizes_k_only_on_a_pilot_that_names_its_organization() -> None:
    legacy = {"k_source": "all runs", "sizing": {"runs": 24}}
    assert pilot_sizing(legacy, "pilot", org="openstack") == 24
    with pytest.raises(ValueError, match="does not name its organization"):
        pilot_sizing(legacy, "pilot", org="wikimedia", require_org=True)


def test_spread_targets_name_each_point_on_the_pilots_run_spread() -> None:
    pilot = {
        "per_run": [0.02, -0.01, 0.005, 0.03],
        "runs_left_out": [0.0],
        "sizing": {"sd_upper": 9.0},
    }
    targets = spread_targets(pilot)
    estimates = [0.02, -0.01, 0.005, 0.03, 0.0]
    assert targets["pilot_estimate"] == pytest.approx(stdev(estimates))
    assert targets["sizing_bound_90"] == 9.0
    assert targets["pilot_lower_90"] < targets["pilot_estimate"] < targets["pilot_upper_99"]


def test_spread_targets_are_named_by_the_one_registered_list() -> None:
    pilot = {"per_run": [0.02, -0.01, 0.005], "runs_left_out": [0.0], "sizing": {"sd_upper": 1.0}}
    assert tuple(spread_targets(pilot)) == SPREAD_TARGETS
    assert REGISTERED_SPREAD_TARGET in SPREAD_TARGETS


_CHAIN = {"unit": "chain", "file": "c.json", "sha256": "a" * 64}
_COVERAGE_PILOT = {
    "org": "wikimedia",
    "window": "development",
    "metric": "logprob_per_token",
    "levels": [0.975, 0.95],
    "per_run": [0.004, -0.003, 0.006, 0.001, -0.002, 0.005],
    "runs_left_out": [],
    "sizing": {"runs": 10, "sd_upper": 0.008},
}


def _grid_point(k: int, at_975: float, at_95: float, **fields: object) -> tuple[str, dict]:
    """One simulation of the coverage grid: the null's one-sided rates at the sizing bound."""
    rates = {"0.975": at_975, "0.95": at_95}
    simulation = {
        "org": "wikimedia",
        "metric": "logprob_per_token",
        "runs": k,
        "null_trials": COVERAGE_NULL_TRIALS,
        "planned_changes": 2_848,
        "spread_targets": spread_targets(_COVERAGE_PILOT),
        "by_target": {"sizing_bound_90": {"null_false_positive": rates}},
    }
    return f"k{k}.json", simulation | fields


def test_k_rises_to_the_first_grid_point_whose_null_holds_at_every_level() -> None:
    grid = [
        _grid_point(10, 0.0195, 0.0325),
        _grid_point(12, 0.0165, 0.03025),
        # Within nominal at 95% but not at 97.5%: both levels must hold.
        _grid_point(15, 0.0135, 0.0245),
        _grid_point(20, 0.0095, 0.022),
        # Above the first that holds, a K that does not hold decides nothing.
        _grid_point(35, 0.013, 0.02175),
    ]
    k = coverage_runs(_COVERAGE_PILOT, grid, org="wikimedia", name="pilot")
    assert (k["reproducibility_runs"], k["coverage_runs"], k["runs"]) == (10, 20, 20)
    assert [row["runs"] for row in k["grid"]] == [10, 12, 15, 20, 35]
    assert [row["within_nominal"] for row in k["grid"]] == [False, False, False, True, False]
    # Nominal is the one-sided level: a rate exactly at it holds, the next float above does not.
    at = {c: one_sided_alpha(c) for c in (0.975, 0.95)}
    exact = coverage_runs(
        _COVERAGE_PILOT, [_grid_point(10, at[0.975], at[0.95])], org="wikimedia", name="pilot"
    )
    assert exact["runs"] == 10
    above = _grid_point(10, math.nextafter(at[0.975], 1.0), at[0.95])
    with pytest.raises(ValueError, match="no simulation at K = 12"):
        coverage_runs(_COVERAGE_PILOT, [above], org="wikimedia", name="pilot")


def test_the_pilots_reproducibility_k_is_kept_when_it_is_the_larger() -> None:
    pilot = _COVERAGE_PILOT | {"sizing": {"runs": 24, "sd_upper": 0.008}}
    grid = [_grid_point(10, 0.001, 0.002)]
    k = coverage_runs(pilot, grid, org="wikimedia", name="pilot")
    assert (k["coverage_runs"], k["runs"]) == (10, 24)


@pytest.mark.parametrize(
    ("grid", "match"),
    [
        ([_grid_point(10, 0.02, 0.03), _grid_point(15, 0.01, 0.02)], "no simulation at K = 12"),
        ([_grid_point(10, 0.02, 0.03)], "no simulation at K = 12"),
        ([], "no simulation at K = 10"),
        ([_grid_point(10, 0.001, 0.002, org="openstack")], "simulates openstack"),
        ([_grid_point(10, 0.001, 0.002, metric="exact_match")], "is on exact_match"),
        ([_grid_point(10, 0.001, 0.002, null_trials=1_000)], "1000 null studies"),
        (
            [_grid_point(10, 0.001, 0.002, cluster_unit=_CHAIN)],
            "was simulated by chain, the pilot by change",
        ),
        (
            [_grid_point(10, 0.001, 0.002, hypothesis="H2", foreign_source="aosp")],
            "not the pilot's",
        ),
        ([_grid_point(11, 0.001, 0.002)], "K = 11 is not a grid point"),
        ([_grid_point(10, 0.02, 0.03), _grid_point(10, 0.001, 0.002)], "K = 10 is not a grid"),
        (
            [_grid_point(10, 0.001, 0.002, spread_targets={"sizing_bound_90": 0.009})],
            "calibrated on another pilot",
        ),
        (
            [_grid_point(10, 0.02, 0.03), _grid_point(12, 0.001, 0.002, planned_changes=2_000)],
            "different projected sizes",
        ),
        (
            [
                _grid_point(
                    10,
                    0.001,
                    0.002,
                    by_target={"sizing_bound_90": {"null_false_positive": {"0.975": 0.001}}},
                )
            ],
            "the pilot reads",
        ),
        ([_grid_point(k, 0.02, 0.03) for k in K_GRID], "no K in"),
    ],
)
def test_a_grid_the_rule_cannot_read_is_refused(grid: list, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        coverage_runs(_COVERAGE_PILOT, grid, org="wikimedia", name="pilot")


def test_a_grid_is_read_in_the_pilots_cluster_unit() -> None:
    chain = {"cluster_unit": _CHAIN}
    by_change = [_grid_point(10, 0.001, 0.002)]
    by_chain = [_grid_point(10, 0.001, 0.002, **chain)]
    pilot = _COVERAGE_PILOT | chain
    with pytest.raises(ValueError, match="was simulated by change, the pilot by chain"):
        coverage_runs(pilot, by_change, org="wikimedia", name="pilot")
    read = coverage_runs(pilot, by_chain, org="wikimedia", name="pilot")
    assert read == coverage_runs(_COVERAGE_PILOT, by_change, org="wikimedia", name="pilot")
    # One chains path, regenerated between the pilot and the grid.
    regenerated = [_grid_point(10, 0.001, 0.002, cluster_unit=_CHAIN | {"sha256": "b" * 64})]
    with pytest.raises(ValueError, match="another chains file than the pilot"):
        coverage_runs(pilot, regenerated, org="wikimedia", name="pilot")
    with pytest.raises(ValueError, match="with no digest of it"):
        coverage_runs(
            pilot | {"cluster_unit": {"unit": "chain", "file": "c.json"}},
            by_chain,
            org="wikimedia",
            name="pilot",
        )


def test_every_committed_chain_artifact_names_the_chains_it_was_drawn_from() -> None:
    """Each resolves to the digest its chains file has now, recorded or pinned: chains rebuilt
    into other clusters leave the artifacts drawn from the old ones refused, not matched."""
    root = Path(__file__).resolve().parents[3]
    artifacts = sorted(
        path
        for path in (root / "datasets/results").glob("*chains*.json")
        if not path.name.startswith("relation-chains-")
    )
    assert artifacts
    for path in artifacts:
        artifact = json.loads(path.read_text())
        named = root / artifact["cluster_unit"]["file"]
        assert cluster_of(artifact) == ("chain", chains_sha256(json.loads(named.read_text()))), (
            path.name
        )


def test_only_an_artifact_made_before_digests_were_recorded_takes_the_pinned_one() -> None:
    file = next(iter(CHAINS_SHA256_BEFORE_RECORDED))
    pinned = {"unit": "chain", "file": file}
    made = {"generated_at": CHAINS_PINNED_UNTIL.isoformat()}
    early = {"cluster_unit": pinned, "provenance": made}
    assert cluster_of(early) == ("chain", CHAINS_SHA256_BEFORE_RECORDED[file])
    recorded = early | {"cluster_unit": pinned | {"sha256": "c" * 64}}
    assert cluster_of(recorded) == ("chain", "c" * 64)
    assert cluster_of({}) == ("change", None)
    # Written later by code that records no digest, or with no provenance: nothing to pin.
    later = {"generated_at": "2026-10-27T00:00:00+00:00"}
    for artifact in (early | {"provenance": later}, {"cluster_unit": pinned}):
        with pytest.raises(ValueError, match="with no digest of it"):
            cluster_of(artifact)
    for digest in ("", None, "c" * 63, "Z" * 64):
        with pytest.raises(ValueError, match="not a sha256"):
            cluster_of(early | {"cluster_unit": pinned | {"sha256": digest}})


def test_a_coverage_artifact_is_a_k_source_for_its_own_organization() -> None:
    artifact = {"kind": K_COVERAGE, "org": "wikimedia", "runs": 20}
    assert pilot_sizing(artifact, "k-coverage", org="wikimedia", require_org=True) == 20
    with pytest.raises(ValueError, match="'openstack''s K, not wikimedia's"):
        pilot_sizing(artifact | {"org": "openstack"}, "k-coverage", org="wikimedia")
    with pytest.raises(ValueError, match="no runs"):
        pilot_sizing(artifact | {"runs": 0}, "k-coverage", org="wikimedia")


@pytest.mark.parametrize(
    ("org", "suffix"),
    [
        ("openstack", ""),
        ("wikimedia", ""),
        ("qt", ""),
        ("openstack", "-chains"),
        ("wikimedia", "-chains"),
        ("qt", "-chains"),
    ],
)
def test_the_committed_coverage_k_is_what_the_rule_reads_from_the_committed_grid(
    org: str, suffix: str, tmp_path: Path
) -> None:
    """`k_coverage.py` rerun on the committed pilot and grid reproduces the committed artifact."""
    root = Path(__file__).resolve().parents[3]
    results = root / "datasets/results"
    committed = json.loads((results / f"k-coverage-{org}-likelihood{suffix}.json").read_text())
    assert cluster_unit_of(committed) == ("chain" if suffix else "change")
    grid = [Path(row["file"]) for row in committed["grid"]]
    out = tmp_path / f"k-coverage-{org}-likelihood{suffix}.json"
    # A name that does not say the pilot's unit is refused before anything is written.
    misnamed = tmp_path / f"k-coverage-{org}-likelihood{'' if suffix else '-chains'}.json"
    refused = subprocess.run(
        [sys.executable, str(root / "scripts/k_coverage.py"), "--pilot", committed["pilot"]]
        + ["--org", org, "--grid", *map(str, grid), "--out", str(misnamed)],
        cwd=root,
        capture_output=True,
        text=True,
    )
    assert refused.returncode != 0 and "not written" in refused.stderr
    assert not misnamed.exists()
    subprocess.run(
        [sys.executable, str(root / "scripts/k_coverage.py"), "--pilot", committed["pilot"]]
        + ["--org", org, "--grid", *map(str, grid), "--out", str(out)],
        cwd=root,
        check=True,
        capture_output=True,
    )
    rerun = json.loads(out.read_text())
    # A rerun records the chains it drew by digest, which the committed artifact resolves to.
    if suffix:
        assert rerun["cluster_unit"].pop("sha256") == cluster_of(committed)[1]
    drop = {"provenance"}
    assert {k: v for k, v in rerun.items() if k not in drop} == {
        k: v for k, v in committed.items() if k not in drop
    }


def _h2_results(seed: int, sibling_wins: set[int], n: int = 20) -> dict:
    """One H2 run on qt's halves: its halves' adapters on both halves, and each half's matched
    foreign arm on it; even examples are C++, odd ones Python."""
    from sphragis.experiment.decomposition import foreign_arm

    results = {}
    halves = ("qt-a", "qt-b")
    for window, sibling, first in (("qt-a", "qt-b", 0), ("qt-b", "qt-a", n)):

        def rows(win: Callable[[int], bool], first: int = first) -> list[dict]:
            return [
                {
                    "id": f"qt:c{i}:src/f{i}.{'cpp' if i % 2 == 0 else 'py'}:1:1",
                    "change_id": f"c{i}",
                    "exact_match": 1.0 if win(i) else 0.0,
                }
                for i in range(first, first + n)
            ]

        for trained in halves:
            wins = (lambda i: i in sibling_wins) if trained == sibling else (lambda i: False)
            results[run_id(EvalRun(f"adapter:{trained}", window, seed))] = rows(wins)
        # The foreign arm wins every Python example, which the C++ population never reads.
        arm = foreign_arm("aosp", sibling)
        results[run_id(EvalRun(f"adapter:{arm}", window, seed))] = rows(lambda i: i % 2 == 1)
    return results


def test_the_h2_cell_reads_sibling_against_matched_foreign_on_cpp_examples_only() -> None:
    from sphragis.experiment.partitions import h2_contrast

    every_cpp = {i for i in range(40) if i % 2 == 0}
    runs = [(_h2_results(1, every_cpp), 1), (_h2_results(2, set()), 2)]
    cell = h1_over_partitions(
        runs,
        org="qt",
        runs_fixed=2,
        levels=[0.95],
        bounds=None,
        bootstrap_seed=0,
        resamples=500,
        contrast=h2_contrast("aosp"),
    )
    assert cell["per_run"] == pytest.approx([1.0, 0.0])
    assert cell["estimate"] == pytest.approx(0.5)
    assert cell["changes"] == 20


def test_the_h2_cell_refuses_a_run_without_its_foreign_arms() -> None:
    from sphragis.experiment.partitions import h2_contrast

    runs = [(_results(1, {"org-a": set(), "org-b": set()}, org="qt"), 1)] * 2
    with pytest.raises((KeyError, ValueError)):
        h1_over_partitions(
            runs,
            org="qt",
            runs_fixed=2,
            levels=[0.95],
            bounds=None,
            bootstrap_seed=0,
            resamples=500,
            contrast=h2_contrast("aosp"),
        )


def test_an_h2_k_sizes_h2_and_never_h1(tmp_path: Path) -> None:
    """`k_coverage.py` names the H2 cell its K sizes, and `pilot_sizing` reads it only there."""
    pilot = _COVERAGE_PILOT | {"hypothesis": "H2", "foreign_source": "aosp"}
    (tmp_path / "pilot.json").write_text(json.dumps(pilot))
    name, point = _grid_point(10, 0.001, 0.002, hypothesis="H2", foreign_source="aosp")
    (tmp_path / name).write_text(json.dumps(point))
    root = Path(__file__).resolve().parents[3]
    argv = [sys.executable, str(root / "scripts/k_coverage.py"), "--pilot", "pilot.json"]
    argv += ["--org", "wikimedia", "--grid", name, "--out", "k.json"]
    subprocess.run(argv, cwd=tmp_path, check=True, capture_output=True)
    k = json.loads((tmp_path / "k.json").read_text())
    assert pilot_sizing(k, "k.json", org="wikimedia", cell=("H2", "aosp")) == 10
    for cell in (("H1", None), ("H2", "fuchsia")):
        with pytest.raises(ValueError, match="sizes the cell"):
            pilot_sizing(k, "k.json", org="wikimedia", cell=cell)


def test_an_h2_pilot_is_sized_only_by_its_own_grid() -> None:
    pilot = _COVERAGE_PILOT | {"hypothesis": "H2", "foreign_source": "aosp"}
    own = _grid_point(10, 0.001, 0.002, hypothesis="H2", foreign_source="aosp")
    assert coverage_runs(pilot, [own], org="wikimedia", name="pilot")["runs"] == 10
    for other in ({}, {"hypothesis": "H2", "foreign_source": "fuchsia"}):
        with pytest.raises(ValueError, match="not the pilot's"):
            coverage_runs(
                pilot, [_grid_point(10, 0.001, 0.002, **other)], org="wikimedia", name="p"
            )


def test_a_registered_k_reads_one_simulation_and_calibrates_only_a_miss() -> None:
    """H2's K and the co-primary's are fixed, not searched (research log, 2026-10-30)."""
    from sphragis.experiment.partitions import registered_coverage

    held = registered_coverage(
        _COVERAGE_PILOT,
        _grid_point(40, 0.012, 0.024)[1],
        org="wikimedia",
        name="p",
        file="f",
        runs=40,
    )
    assert (held["runs"], held["calibrated"], held["critical_p"]) == (40, False, None)
    assert held["grid"][0]["within_nominal"] is True
    critical = {"0.975": 0.011, "0.95": 0.025}
    missed = _grid_point(40, 0.01325, 0.0245, calibrated=True)[1]
    measured = {"0.975": 0.0128, "0.95": 0.0251}
    missed["by_target"]["sizing_bound_90"]["critical_p"] = critical
    missed["by_target"]["sizing_bound_90"]["null_false_positive_calibrated"] = measured
    read = registered_coverage(
        _COVERAGE_PILOT, missed, org="wikimedia", name="p", file="f", runs=40
    )
    assert (read["calibrated"], read["critical_p"]) == (True, critical)
    assert read["null_false_positive_calibrated"] == measured
    assert read["grid"][0]["within_nominal"] is False


@pytest.mark.parametrize(("strict", "loose"), [(0.0188, 0.0251), (0.0128, 0.0376)])
def test_a_calibration_that_does_not_carry_to_the_second_null_half_is_refused(
    strict: float, loose: float
) -> None:
    """Above Bradley's liberal bound, 1.5 alpha, on the half that did not set the critical p."""
    from sphragis.experiment.partitions import registered_coverage

    missed = _grid_point(40, 0.01325, 0.0245, calibrated=True)[1]
    entry = missed["by_target"]["sizing_bound_90"]
    entry["critical_p"] = {"0.975": 0.011, "0.95": 0.025}
    entry["null_false_positive_calibrated"] = {"0.975": strict, "0.95": loose}
    with pytest.raises(ValueError, match="second null half"):
        registered_coverage(_COVERAGE_PILOT, missed, org="wikimedia", name="p", file="f", runs=40)
    # At the bound itself the test still holds.
    entry["null_false_positive_calibrated"] = {"0.975": 0.01875, "0.95": 0.0375}
    registered_coverage(_COVERAGE_PILOT, missed, org="wikimedia", name="p", file="f", runs=40)


@pytest.mark.parametrize(
    ("simulation", "runs", "match"),
    [
        (
            _grid_point(40, 0.01325, 0.0245)[1],
            40,
            "misses nominal at K = 40, and the simulation is not calibrated",
        ),
        (
            _grid_point(40, 0.012, 0.024, calibrated=True)[1],
            40,
            "holds nominal at K = 40, and the simulation is calibrated",
        ),
        (_grid_point(35, 0.012, 0.024)[1], 40, "is at K = 35, not 40"),
        (_grid_point(40, 0.012, 0.024, org="qt")[1], 40, "simulates qt"),
        (_grid_point(40, 0.012, 0.024, null_trials=40)[1], 40, "40 null studies"),
        (
            _grid_point(40, 0.012, 0.024, spread_targets={"sizing_bound_90": 1.0})[1],
            40,
            "calibrated on another pilot",
        ),
    ],
)
def test_a_registered_k_refuses_a_simulation_it_cannot_read(
    simulation: dict, runs: int, match: str
) -> None:
    from sphragis.experiment.partitions import registered_coverage

    with pytest.raises(ValueError, match=match):
        registered_coverage(
            _COVERAGE_PILOT, simulation, org="wikimedia", name="p", file="f", runs=runs
        )


# --- The spread rule (Stage 1 report, Execution step 1; sphragis#253).

from sphragis.experiment.partitions import (  # noqa: E402
    BRADLEY_LIBERAL,
    TEST_SPREAD_TARGET,
    run_spread,
    spread_reading,
)

_TARGETS = {
    "pilot_lower_90": 0.004,
    "pilot_estimate": 0.006,
    "sizing_bound_90": 0.008,
    "pilot_upper_99": 0.011,
}
_UNIT = {"unit": "chain", "file": "chains-qt.json", "sha256": "a" * 64}


def _read(per_run: list[float]) -> dict:
    """A test read of Qt's H1 cell at K = 4, its K calibrated on `_TARGETS`."""
    return {
        "org": "qt",
        "metric": "logprob_per_token",
        "runs": len(per_run),
        "changes": 900,
        "levels": [0.975, 0.95],
        "per_run": per_run,
        "cluster_unit": _UNIT,
        "k_from": {"spread_targets": _TARGETS},
    }


def _spread_sim(report: dict, null: dict, **fields: object) -> dict:
    """A null at `report`'s own spread, as `partition_sensitivity.py --test-read` writes it."""
    spread = run_spread(report)
    return {
        "org": "qt",
        "metric": "logprob_per_token",
        "runs": report["runs"],
        "planned_changes": report["changes"],
        "null_trials": COVERAGE_NULL_TRIALS,
        "spread_targets": _TARGETS,
        "cluster_unit": _UNIT,
        "calibrated": "critical_p" in null,
        "test_read": {"spread": spread},
        "by_target": {TEST_SPREAD_TARGET: {"calibration": {"target": spread}, **null}},
        **fields,
    }


_WIDE = [0.0, 0.01, -0.01, 0.02]  # sd 0.0129, above the 0.008 bound
_NARROW = [0.0, 0.001, -0.001, 0.002]  # sd 0.0013, within it


def test_a_read_within_its_sizing_bound_reads_no_spread_simulation() -> None:
    out = spread_reading(_read(_NARROW), None, name="qt")
    assert out["above"] is False and out["critical_p"] is None and out["refused_at"] == []
    with pytest.raises(ValueError, match="within its bound; nothing to read"):
        spread_reading(_read(_NARROW), _spread_sim(_read(_NARROW), {}), name="qt")


def test_a_read_above_its_bound_needs_its_spread_simulated() -> None:
    assert run_spread(_read(_WIDE)) == pytest.approx(stdev(_WIDE))
    with pytest.raises(ValueError, match="above its sizing bound 0.00800, with no simulation"):
        spread_reading(_read(_WIDE), None, name="qt")


def test_a_null_that_holds_at_the_test_spread_changes_nothing() -> None:
    report = _read(_WIDE)
    null = {"null_false_positive": {"0.975": 0.012, "0.95": 0.024}}
    out = spread_reading(report, _spread_sim(report, null), name="qt")
    assert out["above"] and out["within_nominal"] and out["critical_p"] is None
    assert out["refused_at"] == []


def test_a_miss_at_the_test_spread_is_calibrated() -> None:
    report = _read(_WIDE)
    null = {
        "null_false_positive": {"0.975": 0.019, "0.95": 0.03},
        "critical_p": {"0.975": 0.008, "0.95": 0.02},
        "null_false_positive_calibrated": {"0.975": 0.013, "0.95": 0.026},
    }
    out = spread_reading(report, _spread_sim(report, null), name="qt")
    assert out["within_nominal"] is False
    assert out["critical_p"] == {0.975: 0.008, 0.95: 0.02} and out["refused_at"] == []
    # Only a miss is calibrated: a miss without a critical p is refused.
    plain = {"null_false_positive": null["null_false_positive"]}
    with pytest.raises(ValueError, match="misses nominal at the test spread"):
        spread_reading(report, _spread_sim(report, plain), name="qt")


def test_a_calibration_above_bradleys_bound_is_refused_at_its_level() -> None:
    report = _read(_WIDE)
    nominal = one_sided_alpha(0.975)
    null = {
        "null_false_positive": {"0.975": 0.03, "0.95": 0.03},
        "critical_p": {"0.975": 0.004, "0.95": 0.02},
        # At 0.975 above 1.5 alpha; at 0.95 exactly at it, which holds.
        "null_false_positive_calibrated": {
            "0.975": BRADLEY_LIBERAL * nominal + 0.001,
            "0.95": BRADLEY_LIBERAL * one_sided_alpha(0.95),
        },
    }
    out = spread_reading(report, _spread_sim(report, null), name="qt")
    assert out["refused_at"] == [0.975]


@pytest.mark.parametrize(
    ("fields", "match"),
    [
        ({"org": "openstack"}, "simulates openstack"),
        ({"metric": COPRIMARY_METRIC}, "is on"),
        ({"hypothesis": "H2", "foreign_source": "chromium"}, "simulates"),
        ({"cluster_unit": {"unit": "change"}}, "was not drawn as the read was"),
        ({"spread_targets": {**_TARGETS, "sizing_bound_90": 0.009}}, "another pilot"),
        ({"null_trials": 1_000}, "1000 null studies"),
        ({"runs": 5}, "is at K = 5"),
        ({"planned_changes": 1_913}, "is at 1913 changes, the read at 900"),
        ({"test_read": {"spread": 0.02}}, "was simulated at spread 0.02"),
        ({"by_target": {"sizing_bound_90": {}}}, "has no test-spread point"),
    ],
)
def test_a_spread_simulation_must_be_the_reads_own(fields: dict, match: str) -> None:
    report = _read(_WIDE)
    null = {"null_false_positive": {"0.975": 0.012, "0.95": 0.024}}
    with pytest.raises(ValueError, match=match):
        spread_reading(report, _spread_sim(report, null, **fields), name="qt")


def test_a_spread_simulation_calibrated_to_another_spread_is_refused() -> None:
    report = _read(_WIDE)
    sim = _spread_sim(report, {"null_false_positive": {"0.975": 0.012, "0.95": 0.024}})
    sim["by_target"][TEST_SPREAD_TARGET]["calibration"]["target"] = 0.02
    with pytest.raises(ValueError, match="calibrated its run shift to another spread"):
        spread_reading(report, sim, name="qt")


def test_a_critical_p_of_zero_is_a_refused_calibration() -> None:
    """No p falls below zero: the null resolves no alpha-quantile, so the cell is exploratory."""
    report = _read(_WIDE)
    null = {
        "null_false_positive": {"0.975": 0.03, "0.95": 0.03},
        "critical_p": {"0.975": 0.0, "0.95": 0.02},
        "null_false_positive_calibrated": {"0.975": 0.0, "0.95": 0.024},
    }
    out = spread_reading(report, _spread_sim(report, null), name="qt")
    assert out["refused_at"] == [0.975]
    assert out["refused_why"] == {"0.975": "its critical p is zero, which no p falls below"}


@pytest.mark.parametrize("per_run", [[0.01], [0.01, None], [0.01, float("nan")], [0.01, True]])
def test_a_per_run_spread_needs_two_finite_runs(per_run: list) -> None:
    with pytest.raises(ValueError, match="two finite runs"):
        run_spread({"per_run": per_run})


def test_a_spread_simulation_without_its_calibration_is_refused() -> None:
    report = _read(_WIDE)
    sim = _spread_sim(report, {"null_false_positive": {"0.975": 0.012, "0.95": 0.024}})
    sim["by_target"][TEST_SPREAD_TARGET]["calibration"] = None
    with pytest.raises(ValueError, match="calibrated its run shift to another spread"):
        spread_reading(report, sim, name="qt")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("critical_p", None),
        ("critical_p", -0.001),
        ("critical_p", 1.5),
        ("null_false_positive_calibrated", float("nan")),
        ("null_false_positive", -0.5),
        ("null_false_positive", None),
        ("null_false_positive", 1.5),
    ],
)
def test_a_spread_calibration_out_of_range_is_refused(field: str, value: object) -> None:
    report = _read(_WIDE)
    null = {
        "null_false_positive": {"0.975": 0.019, "0.95": 0.03},
        "critical_p": {"0.975": 0.008, "0.95": 0.02},
        "null_false_positive_calibrated": {"0.975": 0.013, "0.95": 0.026},
    }
    null[field] = {**null[field], "0.975": value}
    with pytest.raises(ValueError, match=r"is not in \[0, 1\]"):
        spread_reading(report, _spread_sim(report, null), name="qt")


def _with_base(results: dict, org: str, seed: int, *, base: float) -> dict:
    """`results` with the base model scored `base` on every example of both halves."""
    for window in (f"{org}-a", f"{org}-b"):
        rows = results[run_id(EvalRun(f"adapter:{window}", window, seed))]
        results[run_id(EvalRun("base", window, None))] = [
            {"id": r["id"], "change_id": r["change_id"], "exact_match": base} for r in rows
        ]
    return results


def test_check_2_reads_own_against_base_on_the_crossed_interval_over_the_cells_runs() -> None:
    from sphragis.experiment.partitions import positive_control_crossed

    everything = {"org-a": set(range(24)), "org-b": set(range(24, 48))}
    nothing = {"org-a": set(), "org-b": set()}
    runs = [(_with_base(_results(s, everything), "org", s, base=0.0), s) for s in (1, 2, 3)]
    check = positive_control_crossed(
        runs, org="org", runs_fixed=2, bootstrap_seed=7, resamples=500, metric="exact_match"
    )
    assert check.passed and check.name == "positive_control_crossed:org"
    assert check.evidence["runs"] == 2 and check.evidence["confidence"] == 0.95
    assert check.evidence["low"] > 0.0 and check.evidence["estimate"] == pytest.approx(1.0)
    # An adapter no better than base fails, though one run past K would have passed.
    flat = [(_with_base(_results(s, nothing), "org", s, base=0.0), s) for s in (1, 2)]
    check = positive_control_crossed(
        [*flat, runs[0]],
        org="org",
        runs_fixed=2,
        bootstrap_seed=7,
        resamples=500,
        metric="exact_match",
    )
    assert not check.passed and check.evidence["low"] == 0.0
    with pytest.raises(ValueError, match="reads 3 runs of the 2"):
        positive_control_crossed(
            flat, org="org", runs_fixed=3, bootstrap_seed=7, resamples=10, metric="exact_match"
        )


def test_a_cell_reports_its_change_averaged_estimate_beside_its_pooled_one() -> None:
    everything = {"org-a": set(range(24)), "org-b": set(range(24, 48))}
    some = {"org-a": set(range(6)), "org-b": set(range(24, 36))}
    runs = [(_results(1, everything), 1), (_results(2, some), 2)]
    with_it, without = (
        h1_over_partitions(
            runs,
            org="org",
            runs_fixed=2,
            levels=[0.95],
            bounds=None,
            bootstrap_seed=0,
            resamples=300,
            change_averaged=averaged,
        )
        for averaged in (True, False)
    )
    # The pooled reading is the same draw for draw either way.
    assert {k: v for k, v in with_it.items() if k != "change_averaged"} == {
        k: v for k, v in without.items() if k != "change_averaged"
    }
    assert without["change_averaged"] is None
    # One example per change: change-averaged and pooled agree.
    averaged = with_it["change_averaged"]
    assert averaged["estimate"] == pytest.approx(with_it["estimate"])
    assert averaged["intervals"][0.95] == pytest.approx(with_it["intervals"][0.95])
    assert 0.0 <= averaged["p_one_sided"] <= 1.0


def test_the_joint_reading_sums_h1_and_h2_on_the_same_cpp_draws() -> None:
    from sphragis.experiment.partitions import h2_contrast, joint_over_partitions

    every_cpp = {i for i in range(40) if i % 2 == 0}
    runs = [(_h2_results(1, every_cpp), 1), (_h2_results(2, set()), 2), (_h2_results(3, set()), 3)]
    joint = joint_over_partitions(
        runs,
        org="qt",
        source="aosp",
        runs_fixed=2,
        bootstrap_seed=7,
        resamples=400,
        metric="exact_match",
    )
    h2 = h1_over_partitions(
        runs,
        org="qt",
        runs_fixed=2,
        levels=[0.95],
        bounds=None,
        bootstrap_seed=7,
        resamples=400,
        contrast=h2_contrast("aosp"),
    )
    # Own against sibling and sibling against foreign share the sibling, so they sum to own
    # against foreign: on C++ the own adapter never matches and the foreign arm never does.
    assert joint["summed"]["estimate"] == pytest.approx(
        joint["h1_on_cpp"]["estimate"] + h2["estimate"]
    )
    assert joint["h1_on_cpp"]["estimate"] == pytest.approx(-0.5)
    assert joint["summed"]["estimate"] == pytest.approx(0.0)
    assert joint["runs"] == 2 and joint["population"] == "cpp" and joint["examples"] == 20
    assert set(joint["above_zero"]) == {"H1", "H2"}
    assert sum(joint["shares"].values()) == pytest.approx(1.0)
