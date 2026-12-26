"""An organization's K under the coverage rule, as the K source a test read takes (`--sizing`).

The reproducibility K the pilot sized (`partition_pilot.py`, `runs_needed` at the metric's
SESOI) sizes agreement between two aggregations, not the crossed interval's coverage. The rule
fixed in the research log on 2026-10-09, before the grid ran, takes the larger of it and the first
K in `partitions.K_GRID` at which a simulated null, at the 90% sizing bound, passes no more often
than nominal at every Holm level (`partitions.coverage_runs`). The grid is the
`partition_sensitivity.py` simulations of that pilot at those K (`RUNS=<K> NULL_ONLY=1`, and the
full simulation at the pilot's own K); every K up to the first that holds must be among them.

    R=datasets/results S=$R/partition-sensitivity-wikimedia-rp1.0-logprob_per_token
    uv run --no-sync --no-active python scripts/k_coverage.py \\
        --pilot $R/partition-pilot-wikimedia-likelihood.json --org wikimedia \\
        --grid $S.json $S-k*-null.json --out $R/k-coverage-wikimedia-likelihood.json

From a pilot read under chains the artifact is `k-coverage-<org>-likelihood-chains.json`; a name
that does not say the pilot's unit is refused, since the docs and the papers pick a K by its name.

A replication member sized from its development window because its training rate was refused has a
second grid, at the size the refused rate gives (`PLANNED_FROM=refused`): `--refused-grid` reads it
by the same rule, and K is the larger of the two (registered decisions, 2026-12-22).

Where the registration fixes K rather than the grid (research log, 2026-10-30), `--registered-runs`
reads the one simulation at that K (`partitions.registered_coverage`): H2's cell at `H2_RUNS`, and
an H1 cell's co-primary score at the K its whole score took, its pilot that score's own. Where the
null misses there, the simulation must be calibrated, and the artifact carries its critical p.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sphragis.experiment import length
from sphragis.experiment.cells import (
    K_COVERAGE,
    REGISTERED_SPREAD_TARGET,
    cluster_of,
    cluster_unit_of,
)
from sphragis.experiment.decomposition import COPRIMARY_METRIC, H2_RUNS, REPLICATION_FAMILY
from sphragis.experiment.partitions import (
    COVERAGE_NULL_TRIALS,
    coverage_runs,
    registered_coverage,
)
from sphragis.provenance import provenance_header

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--pilot", type=Path, required=True, help="the development pilot the K source is made from"
)
parser.add_argument("--org", required=True)
parser.add_argument("--grid", type=Path, nargs="+", required=True, help="its simulations by K")
parser.add_argument(
    "--refused-grid", type=Path, nargs="+", help="the simulations at the refused rate's size, by K"
)
parser.add_argument(
    "--registered-runs", type=int, help="the K the registration fixes: one simulation, no search"
)
parser.add_argument("--out", type=Path, required=True)


def both_sizes(
    pilot: dict,
    grid: list[tuple[str, dict]],
    refused: list[tuple[str, dict]],
    *,
    org: str,
    name: str,
) -> dict:
    """K by the coverage rule at the planned size, or the larger of its K there and at the refused
    rate's size where the simulations record one. Neither grid passes for the other, and a
    replication member's simulation that does not say whether a rate was refused is refused. A
    member's K records the sizes; another organization's artifact is as it was."""
    unsaid = [file for file, simulation in [*grid, *refused] if "refused_changes" not in simulation]
    if unsaid and org in REPLICATION_FAMILY:
        raise ValueError(f"{unsaid} do not record refused_changes; simulate them again")
    k = coverage_runs(pilot, grid, org=org, name=name)
    wanted = {simulation.get("refused_changes") for _, simulation in [*grid, *refused]}
    if len(wanted) != 1:
        raise ValueError(f"the simulations record different refused sizes: {wanted}")
    (size,) = wanted
    if org not in REPLICATION_FAMILY and size is None and not refused:
        return k
    k["planned_changes"] = planned = grid[0][1].get("planned_changes")
    if size is None:
        if refused:
            raise ValueError("--refused-grid is given, and no rate was refused")
        return {**k, "refused_rate": None}
    if not refused:
        raise ValueError(f"{org}: K is simulated at {size} changes too; give --refused-grid")
    if planned == size:
        raise ValueError(f"--grid is at {size} changes, the refused rate's size")
    beside = coverage_runs(pilot, refused, org=org, name=name)
    if refused[0][1].get("planned_changes") != size:
        raise ValueError(
            f"--refused-grid is at {refused[0][1].get('planned_changes')} changes, not {size}"
        )
    return {
        **k,
        "runs": max(k["runs"], beside["runs"]),
        "refused_rate": {
            "planned_changes": size,
            **{key: beside[key] for key in ("coverage_runs", "runs", "grid")},
        },
    }


def main() -> None:
    args = parser.parse_args()
    pilot = json.loads(args.pilot.read_text())
    unit = cluster_unit_of(pilot)
    if (unit == "chain") != args.out.name.endswith("-chains.json"):
        raise SystemExit(
            f"not written: {args.out.name} does not say the pilot's unit, {unit} "
            "(a K made by chain is named *-chains.json, a K made by change is not)"
        )
    grid = [(str(path), json.loads(path.read_text())) for path in args.grid]
    # The pilot's unit, with the digest of its chains resolved where the pilot predates it.
    try:
        _, chains = cluster_of(pilot)
    except ValueError as error:
        raise SystemExit(f"not sized: {args.pilot} was {error}") from error
    cluster = pilot.get("cluster_unit")
    if chains is not None:
        cluster = {**cluster, "sha256": chains}
    try:
        left_out = length.carried(pilot, where=str(args.pilot), accept=(length.UNSTATED,))
        if args.registered_runs is None:
            refused = [
                (str(path), json.loads(path.read_text())) for path in args.refused_grid or ()
            ]
            k = both_sizes(pilot, grid, refused, org=args.org, name=str(args.pilot))
        else:
            registered = (
                args.registered_runs == H2_RUNS
                if pilot.get("hypothesis") == "H2"
                else pilot.get("metric") == COPRIMARY_METRIC
            )
            if not registered:
                raise ValueError(
                    f"K = {args.registered_runs} is registered only for H2, at {H2_RUNS}, and for "
                    f"an H1 cell's {COPRIMARY_METRIC} score"
                )
            if len(grid) != 1 or args.refused_grid:
                raise ValueError(
                    "--registered-runs reads one simulation, at that K, and no other grid"
                )
            ((file, simulation),) = grid
            k = registered_coverage(
                pilot,
                simulation,
                org=args.org,
                name=str(args.pilot),
                file=file,
                runs=args.registered_runs,
            )
    except (KeyError, TypeError, ValueError) as error:
        raise SystemExit(f"not sized: {error}") from error
    out = {
        "kind": K_COVERAGE,
        "org": args.org,
        "metric": pilot.get("metric", "exact_match"),
        # The cell this K sizes when it is H2's against a source (`partitions.pilot_sizing`); an
        # H1 artifact names none, as every one did before H2 had a cell over partitions.
        **(
            {"hypothesis": "H2", "foreign_source": pilot["foreign_source"]}
            if pilot.get("hypothesis") == "H2"
            else {}
        ),
        "pilot": str(args.pilot),
        # A coverage artifact is made in the unit of the pilot it covers; `partition_pilot.py`
        # refuses a K from another unit.
        **({"cluster_unit": cluster} if cluster else {}),
        "spread_target": REGISTERED_SPREAD_TARGET,
        "null_trials": COVERAGE_NULL_TRIALS,
        **left_out,
        **k,
        "provenance": provenance_header(),
    }
    beside = k.get("refused_rate")
    for at in (k, beside) if beside else (k,):
        size = f" at {at['planned_changes']} changes" if at.get("planned_changes") else ""
        for row in at["grid"]:
            print(
                f"K = {row['runs']}{size}: null false positive {row['null_false_positive']}"
                f"{' within nominal' if row['within_nominal'] else ''}"
            )
        print(f"coverage K{size}: {at['coverage_runs']}")
    print(f"{args.org}: reproducibility K {k['reproducibility_runs']}, K = {k['runs']}")
    args.out.write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
