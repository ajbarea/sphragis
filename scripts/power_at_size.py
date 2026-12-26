"""Power at the registered bound for a test window that came in below its projected size.

"Fetch horizon" (registered-decisions.md): a window whose changes fall short of the simulation's
projection is reported beside its verdict with the simulation's power at the realised size. This
reruns that simulation's trials at the number of changes the test read was read on, at the lift
that registered each level's bound and the run shift it was calibrated to, and records the share
of trials supported at that level with its Monte Carlo standard error (Morris, White and Crowther,
Stat. Med. 2019). Power is at the registered bound, never at an observed effect. Beside it, the
smallest effect the cell detects at the realised size, by the simulation's own bisection at its
registered per-cell power: a cell that detects no effect as small as δ there is exploratory
("Sample size", Stage 1 report: a smaller test window is read at its size, and a cell that then
cannot detect δ is exploratory; `decomposition.small_window` reads it).

Every input is read from an artifact: the realised size, levels, cell count and spread target
from the test report (`require_test_read` fixed them); K, trials, resamples, churn, the run shift
and each level's lift from the simulation the report was read under. The pilot clusters and the
partitions are rebuilt from the corpus as the simulation built them (`partition_sensitivity.pools`):
on a continuous metric from the pilot's runs, with the change-by-run noise the simulation recorded.
A simulation that drew relation chains (the Gerrit organizations) is rebuilt by chain, from the
frozen chain file it drew, checked by digest; its sizes and the report's already count chains.

    uv run --no-sync --no-active python scripts/power_at_size.py \\
        --report datasets/results/partition-test-openstack.json \\
        --simulation datasets/results/partition-sensitivity-openstack.json \\
        --placebo datasets/results/rq1-placebo-openstack-v3.json \\
        --pilot datasets/results/partition-pilot-openstack.json \\
        --corpus datasets/gerrit \\
        --admissible datasets/results/admissible-partitions-openstack.json \\
        --chains datasets/results/relation-chains-openstack.json \\
        --out datasets/results/power-at-size-openstack.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import fmean
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import partition_sensitivity  # noqa: E402
from partition_sensitivity import (  # noqa: E402
    Pool,
    PowerNotReached,
    _init,
    detectable_lift,
    lift_ceiling,
    pools,
    realised_effect,
    supported,
    trials_at,
    worker_args,
)

from sphragis.corpus.chains import chain_map, chains_sha256  # noqa: E402
from sphragis.experiment import length  # noqa: E402
from sphragis.experiment.cells import (  # noqa: E402
    by_level,
    cluster_of,
    is_count,
    level_key,
    same_calibration,
)
from sphragis.provenance import provenance_header  # noqa: E402

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--report", type=Path, required=True, help="partition_pilot.py's test read")
parser.add_argument(
    "--simulation", type=Path, required=True, help="the partition_sensitivity.py artifact it read"
)
parser.add_argument(
    "--placebo",
    type=Path,
    help="the simulation's placebo run (exact match; a continuous one has none)",
)
parser.add_argument("--pilot", type=Path, required=True, help="the simulation's pilot artifact")
parser.add_argument("--corpus", type=Path, required=True, help="the corpus root, for projects")
parser.add_argument("--admissible", type=Path, required=True, help="the admissible list")
parser.add_argument(
    "--chains",
    type=Path,
    help="the frozen relation-chain file a simulation by chain drew (relation_chains.py)",
)
parser.add_argument("--workers", type=int, default=6)
parser.add_argument("--out", type=Path, required=True)


def registered_lifts(
    report: Mapping[str, Any], simulation: Mapping[str, Any]
) -> tuple[float, dict[float, dict[str, float]]]:
    """The run shift and, per level the report was read at, the lift and bound it registered.

    The report must have been read under this simulation: its organization, K, projected size and
    calibration, and the bound it recorded at each level.
    """
    length.count(report, where="the read")
    recorded = report["sensitivity"]
    if report.get("org") != recorded.get("org"):
        raise ValueError(f"the report for {report.get('org')!r} records {recorded.get('org')!r}")
    for name in ("org", "runs", "planned_changes"):
        if simulation.get(name) != recorded.get(name):
            raise ValueError(
                f"the report was read under a simulation with {name} {recorded.get(name)!r}, "
                f"this one has {simulation.get(name)!r}"
            )
    if not same_calibration(simulation.get("spread_targets"), recorded.get("spread_targets")):
        raise ValueError("the report was read under a simulation calibrated on another pilot")
    target = simulation["by_target"][recorded["spread_target"]]
    levels = by_level(target["by_level"])
    read_under = by_level(report["bounds"])
    out: dict[float, dict[str, float]] = {}
    for c in report["levels"]:
        at = levels[level_key(c)]["by_cells"][str(recorded["cells"])]
        if read_under.get(level_key(c)) != at["minimum_detectable_effect"]:
            raise ValueError(f"the report's bound at {c} is not this simulation's")
        out[level_key(c)] = {"lift": at["lift"], "bound": at["minimum_detectable_effect"]}
    return target["calibration"]["sigma_run"], out


def registered_critical(
    report: Mapping[str, Any], simulation: Mapping[str, Any]
) -> dict[float, float] | None:
    """The critical p the report's read applies, per level, where its K calibrated one: its K's,
    which must be the simulation's at the spread target the report read."""
    k_from = report.get("k_from") or {}
    if bool(k_from.get("calibrated")) != bool(simulation.get("calibrated")):
        raise ValueError("the report's K and the simulation disagree on a calibrated critical p")
    if not k_from.get("calibrated"):
        return None
    at_k = by_level(k_from.get("critical_p") or {})
    target = simulation["by_target"][report["sensitivity"]["spread_target"]]
    if by_level(target.get("critical_p") or {}) != at_k:
        raise ValueError("the report's K applies another critical p than the simulation's")
    return at_k


def recorded_pilot(simulation: Mapping[str, Any]) -> str:
    """The file name of the pilot the simulation calibrated on, from its recorded inputs."""
    source = simulation.get("inputs", {}).get("calibration_changes", "")
    path, sep, field = source.rpartition(": ")
    if not sep or field != "changes":
        raise ValueError(f"the simulation records no pilot ({source!r})")
    return Path(path).name


def simulated_chains(
    simulation: Mapping[str, Any],
    report: Mapping[str, Any],
    pilot: Mapping[str, Any],
    chains: Mapping[str, Any] | None,
) -> dict[str, str] | None:
    """The map from Change-Id to chain that `simulation` drew its clusters by, or None by change.

    `chains` must be the file it drew, by digest (`cells.cluster_of`). The pilot must have
    resampled by the same unit and chains, and the report by the same unit, naming this file's
    digest as the one its K and bounds were drawn from: it resamples the test window's own chains
    (`cluster_unit.test_sha256`). A size counted in chains is no size in changes.
    """
    unit, drawn = cluster_of(simulation)
    for name, artifact in (("report", report), ("pilot", pilot)):
        if cluster_of(artifact) != (unit, drawn):
            raise ValueError(
                f"the {name} names another cluster unit or chain file than the simulation, "
                f"which drew by {unit}"
            )
    if (chains is not None) != (unit == "chain"):
        raise ValueError(f"the simulation drew by {unit}; --chains must match it")
    if chains is None:
        return None
    if chains_sha256(chains) != drawn:
        raise ValueError("--chains is not the chains file the simulation drew")
    return chain_map(chains, simulation["org"])


def simulation_seed(simulation: Mapping[str, Any]) -> int:
    """The seed the simulation's trials took: recorded, or `partition_sensitivity.py`'s default,
    which every simulation that predates the record ran at."""
    return simulation.get("seed", partition_sensitivity.parser.get_default("seed"))


def power_at(
    executor: Any,
    pool: Pool,
    *,
    changes: int,
    sigma_run: float,
    lifts: Mapping[float, Mapping[str, float]],
    simulation: Mapping[str, Any],
    critical: Mapping[float, float] | None = None,
    cells: int,
    pilot_halves: list[list[Any]],
) -> dict[float, dict[str, float]]:
    """Each level's power at its registered lift on `changes` changes, with its Monte Carlo SE,
    and the smallest effect the cell detects there at its registered per-cell power.

    The trials take the simulation's own seed, churn, resamples, K and bisection steps. One set of
    trials per distinct lift reads every level, as the simulation's bisection does. With a
    `critical` p, calibrated at the projected size, a trial reads supported only below it too, as
    the read applies it at any size. The detectable effect is the simulation's own bisection
    (`partition_sensitivity.detectable_lift`) at `changes`, at the cell power the simulation
    registered for `cells`: above δ, the cell cannot detect δ at this size and is exploratory
    ("Sample size", Stage 1 report; `decomposition.small_window`).
    """
    if not is_count(changes):
        raise ValueError(f"changes {changes!r} is not a positive whole number")
    levels = list(lifts)
    trials = simulation["trials"]
    continuous = simulation.get("metric", "exact_match") != "exact_match"
    target_power = simulation["cell_power"][str(cells)]
    at_lift: dict[float, list[dict]] = {}

    def at(lift: float) -> list[dict]:
        if lift not in at_lift:
            at_lift[lift] = trials_at(
                executor,
                pool,
                size=changes,
                lift=lift,
                sigma_run=sigma_run,
                redraw=simulation["redraw"],
                resamples=simulation["resamples"],
                seed=simulation_seed(simulation),
                levels=levels,
                runs=simulation["runs"],
                count=trials,
            )
        return at_lift[lift]

    out: dict[float, dict[str, float]] = {}
    for c, registered in lifts.items():
        power = fmean(supported(t, c, critical) for t in at(registered["lift"]))
        try:
            lift = detectable_lift(
                at,
                level=c,
                target_power=target_power,
                critical=None if critical is None else dict(critical),
                continuous=continuous,
                steps=simulation_steps(simulation),
            )
        except PowerNotReached:
            # Not reached under the bracket's top: the cell detects nothing as small as it.
            lift = None

        def effect(lift: float) -> float:
            return realised_effect(
                lift,
                continuous=continuous,
                pilot_halves=pilot_halves,
                seed=simulation_seed(simulation),
            )

        out[c] = {
            **registered,
            "power": power,
            "mc_se": math.sqrt(power * (1.0 - power) / trials),
            "cell_power": target_power,
            "detectable_lift": lift,
            "detectable": None if lift is None else effect(lift),
            "detectable_above": effect(lift_ceiling(continuous)) if lift is None else None,
        }
    return out


def simulation_steps(simulation: Mapping[str, Any]) -> int:
    """The bisection steps the simulation's detectable effects took: recorded, or
    `partition_sensitivity.py`'s default, which every simulation that predates the record ran."""
    return simulation.get("steps", partition_sensitivity.parser.get_default("steps"))


def main() -> None:
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    simulation = json.loads(args.simulation.read_text())
    if report.get("window") != "test":
        raise SystemExit(f"{args.report} is not a test-window read")
    recorded = report.get("sensitivity") or {}
    if Path(recorded.get("file", "")).name != args.simulation.name:
        raise SystemExit(f"{args.report} was read under {recorded.get('file')}")
    if not report.get("changes", 0) < recorded.get("planned_changes", 0):
        raise SystemExit(
            f"{args.report}: {report.get('changes')} changes against "
            f"{recorded.get('planned_changes')} projected; only a window below it needs this"
        )
    # By name: the simulation records the path it ran on, which differs between machines.
    recorded_placebo = simulation.get("placebo")
    given = None if args.placebo is None else args.placebo.name
    if (None if recorded_placebo is None else Path(recorded_placebo).name) != given:
        raise SystemExit(f"{args.simulation} was simulated on {recorded_placebo}, not {given}")
    try:
        if recorded_pilot(simulation) != args.pilot.name:
            raise ValueError(f"the simulation calibrated on {recorded_pilot(simulation)}")
        sigma_run, lifts = registered_lifts(report, simulation)
        critical = registered_critical(report, simulation)
        pilot = json.loads(args.pilot.read_text())
        chains = None if args.chains is None else json.loads(args.chains.read_text())
        chain_of = simulated_chains(simulation, report, pilot, chains)
    except (KeyError, TypeError, ValueError) as error:
        raise SystemExit(f"{args.report}: {error}") from error
    # Old artifacts predate the field and are exact match.
    metric = simulation.get("metric", "exact_match")
    if report.get("metric", "exact_match") != metric:
        raise SystemExit(f"{args.report} is read on {report.get('metric')}, simulated on {metric}")
    org, changes = report["org"], report["changes"]
    pool, partitions, tried, noise, shrink = pools(
        args.placebo,
        args.corpus,
        org,
        args.admissible,
        simulation["partitions_pooled"],
        simulation["partition_seeds_tried"],
        metric,
        pilot,
        chain_of,
    )
    # The rebuild must be the simulation's own: the same pilot clusters and the same partitions,
    # and on a continuous metric the same noise and shrinkage.
    if (len(pool), tried) != (simulation["pilot_changes"], simulation["partition_seeds_tried"]):
        raise SystemExit(
            f"{args.corpus} rebuilt {len(pool)} pilot clusters and partitions to seed {tried}; "
            f"the simulation had {simulation['pilot_changes']} and "
            f"{simulation['partition_seeds_tried']}"
        )
    if metric != "exact_match":
        recorded_noise = simulation["change_by_run_noise"]
        rebuilt = {"shared_by_change": noise[0], "per_example": noise[1], "shrink": shrink}
        expected = {**recorded_noise, "shrink": simulation["truth_shrinkage"]}
        if any(
            not math.isclose(rebuilt[k], expected[k], rel_tol=1e-9, abs_tol=1e-12) for k in expected
        ):
            raise SystemExit(f"{args.pilot} rebuilt noise {rebuilt}, the simulation had {expected}")
    initargs = worker_args(partitions, metric, noise)
    if initargs[2] != simulation.get("sesoi", initargs[2]):
        raise SystemExit(
            f"{metric}'s SESOI is {initargs[2]}, the simulation's {simulation['sesoi']}"
        )
    # The halves the simulation realised a lift on: its first pooled partition's.
    first = partitions[0]
    pilot_halves = [[c for c, p in pool if first[p] == side] for side in (0, 1)]
    with ProcessPoolExecutor(args.workers, initializer=_init, initargs=initargs) as executor:
        try:
            by_level_ = power_at(
                executor,
                pool,
                changes=changes,
                sigma_run=sigma_run,
                lifts=lifts,
                simulation=simulation,
                critical=critical,
                cells=report["sensitivity"]["cells"],
                pilot_halves=pilot_halves,
            )
        except ValueError as error:
            raise SystemExit(f"{args.report}: {error}") from error
    for c, at in by_level_.items():
        print(
            f"{org} at {c}: power {at['power']:.3f} (MC SE {at['mc_se']:.3f}) at bound "
            f"{at['bound']:+.4f} on {changes} changes, {simulation['planned_changes']} projected; "
            + (
                f"detects {at['detectable']:+.4f}"
                if at["detectable"] is not None
                else f"detects nothing up to {at['detectable_above']:+.4f}"
            )
            + f" at power {at['cell_power']:.4f} (SESOI {initargs[2]})"
        )
    out = {
        "org": org,
        "metric": metric,
        "report": str(args.report),
        "simulation": str(args.simulation),
        "cluster_unit": {
            "unit": "change" if chain_of is None else "chain",
            "file": None if args.chains is None else str(args.chains),
            "sha256": cluster_of(simulation)[1],
        },
        "changes": changes,
        "planned_changes": simulation["planned_changes"],
        "runs": simulation["runs"],
        "spread_target": report["sensitivity"]["spread_target"],
        "cells": report["sensitivity"]["cells"],
        "levels": report["levels"],
        "sigma_run": sigma_run,
        "critical_p": None if critical is None else {str(c): v for c, v in critical.items()},
        "trials": simulation["trials"],
        "resamples": simulation["resamples"],
        "seed": simulation_seed(simulation),
        "steps": simulation_steps(simulation),
        "sesoi": initargs[2],
        "by_level": {str(c): at for c, at in by_level_.items()},
        "provenance": provenance_header(),
    }
    args.out.write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
