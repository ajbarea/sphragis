"""H1 over repeated partitions on real runs: the cell, the number of runs, and the runs' order.

Takes one single-seed `partition_run` result per admissible partition, in the admissible list's
order, and checks each is the partition and seed that order assigns. Reads H1 with
`h1_over_partitions` over the first K of them at the registered Holm levels, K read from the pilot
artifact's `sizing.runs`, or the K coverage artifact's `runs` (`k_coverage.py`), given as `--sizing`
(all runs, when omitted: the pilot itself); with `--sensitivity`, each level's bound is the
detectable effect that simulation found at `--spread-target` for an H1 over `--h1-cells`
organizations. With `--planted`, the organization's planted dev run must pass outcome-neutral check
5 (`neutral.planted_convention`) or the cell is not read. On the development window it is the pilot,
and `runs_needed` sizes the organization's K from every run computed. A GitHub replication member
takes `--replication` and is read at its registered fixed level instead, as one cell (its bounds
from a simulation of one cell).

    uv run --no-sync --no-active python scripts/partition_pilot.py \\
        --admissible datasets/results/admissible-partitions-openstack.json \\
        datasets/results/rq1-partition-openstack-p2-n1850.json ... \\
        --out datasets/results/partition-pilot-openstack.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from sphragis.corpus.chains import chain_map, chains_sha256, relabel
from sphragis.experiment import decomposition, length
from sphragis.experiment.cells import (
    K_COVERAGE,
    REGISTERED_METRIC,
    REGISTERED_RANK,
    REGISTERED_SENSITIVITIES,
    RERUN_RANK,
    SPREAD_TARGETS,
    TEST_BOOTSTRAP_SEED,
    TEST_RESAMPLES,
    cell_of,
    cluster_of,
    require_resamples,
    require_test_read,
    sensitivity_bounds,
)
from sphragis.experiment.decomposition import (
    COPRIMARY_METRIC,
    FOREIGN_SOURCES,
    H2_ORGANIZATION,
    ORGANIZATIONS,
    REPLICATION_CONFIDENCE,
    REPLICATION_FAMILY,
    SESOI,
    coprimary_read,
    foreign_arm,
    halves,
    holm_levels,
    metric_sesoi,
    registered_read,
    require_registered_analyses,
    valid_bound,
)
from sphragis.experiment.likelihood import COMPONENT_METRICS
from sphragis.experiment.neutral import (
    apparatus_holds,
    battery_holds,
    not_check_5,
    planted_convention,
    recorded_battery,
)
from sphragis.experiment.partitions import (
    eval_ids,
    h1_over_partitions,
    h2_contrast,
    joint_over_partitions,
    partition_run_windows,
    pilot_sizing,
    positive_control_crossed,
    runs_needed,
    spread_targets,
)
from sphragis.experiment.runs import decoder, made_with
from sphragis.experiment.tokens import lexer_unsure
from sphragis.measure.stats import one_sided_alpha
from sphragis.provenance import committed, provenance_header

#: A sensitivity listing's window (`sensitivity_ids.py --window`) to this read's name for it.
READ_WINDOW = {"dev": "development", "test": "test"}

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("runs", type=Path, nargs="+", help="partition runs, in admissible order")
parser.add_argument("--admissible", type=Path, required=True)
parser.add_argument("--org", default="openstack")
parser.add_argument(
    "--sizing",
    type=Path,
    help="the organization's pilot (K is its sizing.runs) or its K coverage artifact (its runs)",
)
# A development read's Holm family size (2 when omitted); a test read takes the registered one.
parser.add_argument("--hypotheses", type=int, help="the Holm family size")
parser.add_argument(
    "--replication",
    action="store_true",
    help="a GitHub replication member, read at its own fixed level, not a Holm step",
)
parser.add_argument("--sensitivity", type=Path, help="a partition-sensitivity artifact")
parser.add_argument(
    "--spread-target",
    choices=SPREAD_TARGETS,
    help="which point on the pilot's run spread the bounds assume",
)
parser.add_argument(
    "--h1-cells", type=int, help="the cells H1 intersects: two scores per admitted organization"
)
# Any fixed value: fixed so the reading reproduces.
parser.add_argument(
    "--planted", type=Path, help="the organization's planted dev run (outcome-neutral check 5)"
)
parser.add_argument(
    "--chains",
    type=Path,
    help="relation_chains.py's artifact: resample relation chains instead of changes",
)
parser.add_argument(
    "--test-chains",
    type=Path,
    help="relation_chains.py --test-window's artifact, which a test read by chain draws from; "
    "--chains stays the frozen one K and the bound were drawn from",
)
parser.add_argument(
    "--without",
    action="append",
    default=[],
    metavar="NAME=FILE",
    help="a registered sensitivity: the cell again without sensitivity_ids.py's NAME ids",
)
# The per-example score H1 is read on: greedy exact match, or the reference's mean log-probability
# per token from `likelihood_score.py` (research log, 2026-10-09), or one token class's
# contribution to it (`likelihood.COMPONENT_METRICS`), which has no SESOI and sizes nothing but
# the non-identifier part, H1's and H2's co-primary (`decomposition.COPRIMARY_METRIC`).
parser.add_argument(
    "--metric",
    choices=("exact_match", "logprob_per_token", "logprob", *COMPONENT_METRICS),
    default="exact_match",
)


# H2 reads each run's sibling adapter against the foreign arm matched to it, on C++ examples
# (`partitions.h2_contrast`), from runs that carry those arms (`foreign_arms.sbatch`). On the
# development window only: its bounds come from its own simulation, which this read sizes.
parser.add_argument("--hypothesis", choices=("H1", "H2"), default="H1")
parser.add_argument("--foreign-source", choices=FOREIGN_SOURCES, help="with --hypothesis H2")
# H2's exploratory second foreign arm (`decomposition.EXPLORATORY_FOREIGN_SOURCE`), read beside the
# registered one on the same runs and binding no verdict.
parser.add_argument("--exploratory", action="store_true", help="with --foreign-source")
parser.add_argument("--bootstrap-seed", type=int, default=TEST_BOOTSTRAP_SEED)
# The gate's registered resample count, as every confirmatory interval here uses.
parser.add_argument("--resamples", type=int, default=TEST_RESAMPLES)
# An exploratory check of a token-class reading (research log, 2026-10-15): the development
# read again without every example a lexer may have misread in any run's arm.
parser.add_argument(
    "--lexer-sure",
    action="store_true",
    help="drop every example a lexer may have misread (tokens.lexer_unsure) from every run",
)
parser.add_argument("--out", type=Path, required=True)


def check_resamples(args: argparse.Namespace, levels: list[float]) -> None:
    """Refuse a resample count that puts any level's bound between draws, before any is taken."""
    for c in levels:
        try:
            require_resamples(args.resamples, alpha=one_sided_alpha(c), org=args.org)
        except ValueError as error:
            raise SystemExit(f"not read: {error}") from error


def sensitivity_listings(specs: list[str], *, org: str) -> dict[str, tuple[str, dict]]:
    """Each --without as (file, listing), checked on the arguments alone, before any run is read."""
    listings: dict[str, tuple[str, dict]] = {}
    for spec in specs:
        name, sep, path = spec.partition("=")
        if not (name and sep and path):
            raise SystemExit(f"--without {spec!r}: give NAME=FILE")
        if name not in REGISTERED_SENSITIVITIES:
            raise SystemExit(f"--without {name!r} is not a registered sensitivity")
        if name in listings:
            raise SystemExit(f"--without names {name!r} twice")
        if not Path(path).is_file():
            raise SystemExit(f"--without {name}: no file {path}")
        listing = json.loads(Path(path).read_text())
        if name not in listing.get("ids", {}):
            raise SystemExit(f"{path} lists no {name!r} ids")
        if listing.get("org") != org:
            raise SystemExit(f"{path} lists {listing.get('org')}'s examples, not {org}'s")
        listings[name] = (path, listing)
    return listings


def lexer_sure(runs: list[tuple[dict, int]]) -> tuple[list[tuple[dict, int]], int]:
    """The runs without every example a lexer may have misread in any arm of any run, and how
    many examples that takes out of the cell (those every run scored)."""
    unsure = {
        row["id"]
        for results, _ in runs
        for rows in results.values()
        for row in rows
        if lexer_unsure(row)
    }
    kept = [
        ({arm: [r for r in rows if r["id"] not in unsure] for arm, rows in results.items()}, k)
        for results, k in runs
    ]
    scored = [{row["id"] for rows in results.values() for row in rows} for results, _ in runs]
    return kept, len(unsure & set.intersection(*scored))


def cluster_by_chain(runs: list[tuple[dict, int]], chains: dict, org: str) -> dict[str, Any]:
    """Relabel every run row's `change_id` with its relation chain, so the bootstrap, which groups
    by `change_id`, resamples chains (research log, 2026-10-21); returns what the report records."""
    chain_of = chain_map(chains, org)
    seen = relabel(
        (row for results, _ in runs for rows in results.values() for row in rows), chain_of
    )
    return {"changes": len(seen), "chains": len({chain_of[c] for c in seen})}


def carries(runs: list[tuple[dict, int]], metric: str) -> bool:
    """Whether every arm of every run scores `metric`."""
    return all(metric in row for results, _ in runs for rows in results.values() for row in rows)


def withdraw(out: Path, org: str, check: Any, *, lora_rank: int) -> None:
    """Write the failed check as the battery that withdraws `org` (`decomposition.confirmatory_
    gate`'s `withdrawn`) at the rank its runs were read at, and stop: none of its cells is read."""
    battery = {
        "org": org,
        "lora_rank": lora_rank,
        "apparatus_holds": False,
        "checks": [{"name": check.name, "passed": check.passed, "evidence": check.evidence}],
        "provenance": provenance_header(),
    }
    out.write_text(json.dumps(battery, indent=2) + "\n")
    raise SystemExit(
        f"not read: {check.name} failed ({check.evidence}); the organization is withdrawn, "
        f"its battery written to {out}"
    )


def recorded_cluster(artifact: dict, path: Path) -> dict | None:
    """`artifact`'s cluster unit with the digest of its chains resolved (`cells.cluster_of`), so
    the report checks it without the artifact."""
    try:
        _, digest = cluster_of(artifact)
    except ValueError as error:
        raise SystemExit(f"{path} was {error}") from error
    recorded = artifact.get("cluster_unit")
    return recorded if digest is None else {**recorded, "sha256": digest}


def main() -> None:
    args = parser.parse_args()
    if args.lexer_sure and (args.sizing or args.sensitivity or args.planted or args.without):
        raise SystemExit(
            "--lexer-sure is an exploratory check: no --sizing, --sensitivity, "
            "--planted or --without"
        )
    sesoi = metric_sesoi(args.metric)
    listings = sensitivity_listings(args.without, org=args.org)
    h2 = args.hypothesis == "H2"
    if h2 != bool(args.foreign_source):
        raise SystemExit("--foreign-source comes with --hypothesis H2, and H2 needs it")
    if h2 and args.org != H2_ORGANIZATION:
        raise SystemExit(f"H2's cell is {H2_ORGANIZATION}'s, not {args.org}'s")
    if args.exploratory and not h2:
        raise SystemExit("--exploratory reads H2's exploratory arm: it comes with --hypothesis H2")
    if args.exploratory and (args.sizing or args.sensitivity):
        raise SystemExit(
            "the exploratory arm sizes and simulates nothing: no --sizing or --sensitivity"
        )
    registered = None
    if h2:
        try:
            registered = decomposition.registered_pool(
                args.foreign_source, exploratory=args.exploratory
            )
        except ValueError as error:
            raise SystemExit(str(error)) from error
    if h2 and args.replication:
        raise SystemExit("H2 is a Gerrit cell; --replication reads the GitHub family's H1")
    # Every check on the arguments alone, before any run is read.
    if args.replication != (args.org in REPLICATION_FAMILY):
        raise SystemExit(
            f"{args.org}: --replication is for the GitHub family {REPLICATION_FAMILY} only, "
            "and every member needs it"
        )
    if not args.replication and args.org not in ORGANIZATIONS:
        raise SystemExit(f"{args.org} is not a registered Gerrit organization {ORGANIZATIONS}")
    if args.replication:
        frozen = decomposition.REPLICATION_MEMBERS
        if frozen is not None and args.org not in frozen:
            raise SystemExit(f"{args.org} is not among the frozen members {frozen}")
        if args.hypotheses is not None:
            raise SystemExit("--replication reads one fixed level; --hypotheses does not apply")
        # A member is read alone, so its simulation is of one cell at that level.
        if args.h1_cells not in (None, 1):
            raise SystemExit("--replication reads a member as one cell: --h1-cells 1")
        args.h1_cells = 1
    levels = (
        [REPLICATION_CONFIDENCE]
        if args.replication
        else holm_levels(2 if args.hypotheses is None else args.hypotheses)
    )
    # A development read's levels are final here; a test read's are replaced by the registered
    # ones and checked again below.
    check_resamples(args, levels)
    listing = json.loads(args.admissible.read_text())
    admissible, train_size = listing["admissible"], listing["size_floor"]
    if len(args.runs) > len(admissible):
        raise SystemExit(f"{len(args.runs)} runs, more than the {len(admissible)} admissible")
    runs = []
    pools: set[str | None] = set()
    windows: set[str] = set()
    decoders: set[str] = set()
    ranks: set[Any] = set()
    cell_made: dict[str, list[Any]] = {}
    batteries = []
    left_out: dict[str, length.LeftOut | None] = {}
    for k, path in enumerate(args.runs, start=1):
        run = json.loads(path.read_text())
        battery = recorded_battery(run, path)
        batteries.append(
            {"file": str(path), "recorded": battery is not None, "holds": battery_holds(battery)}
        )
        try:
            windows |= partition_run_windows(
                run, position=k, admissible=admissible, train_size=train_size
            )
        except ValueError as error:
            raise SystemExit(f"{path}: {error}") from error
        missing = sorted(
            arm for arm, rows in run["results"].items() if rows and args.metric not in rows[0]
        )
        if missing:
            raise SystemExit(f"{path}: arms {missing} carry no {args.metric}")
        if h2:
            first, second = halves(args.org)
            arms = {
                foreign_arm(args.foreign_source, second): first,
                foreign_arm(args.foreign_source, first): second,
            }
            if run.get("foreign") != arms:
                raise SystemExit(f"{path}: carries foreign arms {run.get('foreign')}, not {arms}")
            pools.add((run.get("foreign_pool") or {}).get("pool_sha256"))
        try:
            left_out[str(path)] = length.of_run(run, path, org=args.org, accept=(length.UNKNOWN,))
        except ValueError as error:
            raise SystemExit(str(error)) from error
        runs.append((run["results"], k))
        decoders.add(json.dumps(decoder(run), sort_keys=True))
        ranks.add(run.get("lora_rank"))
        for name, value in made_with(run).items():
            cell_made.setdefault(name, []).append(value)
    # Runs at the registered rank and the rerun's are two studies of one grid (Stage 1 report,
    # "Rank 256"), never one cell.
    if len(ranks) != 1:
        raise SystemExit(f"runs trained at ranks {sorted(map(str, ranks))}, not one study")
    lora_rank = next(iter(ranks))
    if len(decoders) != 1:
        raise SystemExit(f"runs decoded differently, not one study: {sorted(decoders)}")
    # An example too long for the model is in no measure (registered decisions, "Added after
    # registration", 2026-12-25): the runs' one set of them is stated here, before any score is
    # read, and runs decoded before the rule are cut to it.
    try:
        left = length.agreed(left_out, accept=(length.UNKNOWN,))
    except ValueError as error:
        raise SystemExit(f"not read: {error}") from error
    evaluated = ", ".join(sorted(w.split(" -> ")[-1] for w in windows))
    print(f"{args.org} {evaluated} window, {length.said(left)}", flush=True)
    if left is not None:
        runs = [(length.without(results, left), k) for results, k in runs]
    cluster_unit: dict[str, Any] = {"unit": "change"}
    if args.chains:
        chains = json.loads(args.chains.read_text())
        if "train" not in chains["windows"]:
            raise SystemExit(
                f"{args.chains} has no training chains: --chains takes the frozen file"
            )
        cluster_unit = {
            "unit": "chain",
            "file": str(args.chains),
            "sha256": chains_sha256(chains),
        }
        if args.test_chains:
            chain_map(chains, args.org)  # the frozen file is this organization's too
            # One file per organization, fixed before a result is seen (registered decisions,
            # "Relation chains for test changes").
            if args.test_chains.name != f"relation-chains-{args.org}-test.json":
                raise SystemExit(
                    f"{args.test_chains} is not {args.org}'s one test chain file, "
                    f"relation-chains-{args.org}-test.json"
                )
            if not committed(args.test_chains):
                raise SystemExit(f"{args.test_chains} is not committed as it stands")
            chains = json.loads(args.test_chains.read_text())
            if set(chains["windows"]) != {"test"}:
                raise SystemExit(f"{args.test_chains} holds {sorted(chains['windows'])}, not test")
            cluster_unit["test_file"] = str(args.test_chains)
            cluster_unit["test_sha256"] = chains_sha256(chains, "test")
            unknown = "authored_patch_sets_without_parents"
            cluster_unit[unknown] = chains[unknown]
        cluster_unit |= cluster_by_chain(runs, chains, args.org)
    if h2 and (len(pools) != 1 or None in pools):
        raise SystemExit("an H2 cell's runs must all draw their arms from one recorded pool")
    if h2 and pools != {registered}:
        raise SystemExit(
            f"an H2 cell's arms drew from {pools.pop()}, not the registered pool {registered}"
        )
    if windows == {"train -> test"}:
        window = "test"
    elif windows == {"train -> dev"}:
        window = "development"
    else:
        raise SystemExit(f"runs read on {sorted(windows)}, not one of the two windows")
    if h2 and args.exploratory and window != "development":
        raise SystemExit("H2's exploratory arm is read on the development window only")
    lexer_dropped = None
    if args.lexer_sure:
        if window != "development":
            raise SystemExit("--lexer-sure is a check on the development window only")
        try:
            runs, dropped_examples = lexer_sure(runs)
        except ValueError as error:
            raise SystemExit(f"--lexer-sure: {error}") from error
        lexer_dropped = {"examples_dropped": dropped_examples}
    # A development report published before the rule states no count where the listing names none.
    state = length.stated if window == "test" else length.stated_if_new
    if window == "test" and left is None:
        raise SystemExit("not read: a test read states what its runs left out for length: unknown")
    if window == "test":
        # Fixed before the test window: who is read, its K, and the draws its interval takes.
        if not args.sizing:
            raise SystemExit("a test-window read needs --sizing: K from the development pilot")
        # Levels, cell count and spread target come from the registration, never the command.
        try:
            expected = registered_read(args.org, hypothesis=args.hypothesis)
        except ValueError as error:
            raise SystemExit(f"not read: {error}") from error
        # A Gerrit H1 or H2 cell is read on each co-primary score, its registration otherwise the
        # same (research log, 2026-10-30, 2026-11-13).
        if args.org not in REPLICATION_FAMILY and args.metric == COPRIMARY_METRIC:
            expected = coprimary_read(expected)
        # A test read is of the registered rank, or of the rerun at 256 that reads beside it.
        if lora_rank not in (REGISTERED_RANK, RERUN_RANK):
            raise SystemExit(
                f"not read: runs at rank {lora_rank!r}, registered {REGISTERED_RANK} and "
                f"{RERUN_RANK}"
            )
        expected["lora_rank"] = lora_rank
        chosen = {
            "levels": None if args.hypotheses is None else holm_levels(args.hypotheses),
            "cells": args.h1_cells,
            "spread_target": args.spread_target,
        }
        chosen["metric"] = args.metric
        conflicts = {k: v for k, v in chosen.items() if v is not None and v != expected[k]}
        if conflicts:
            raise SystemExit(f"not read: {conflicts} differ from the registered {expected}")
        levels = expected["levels"]
        args.h1_cells, args.spread_target = expected["cells"], expected["spread_target"]
        # Checked again on the report by require_test_read; here before any draw is taken.
        if (args.resamples, args.bootstrap_seed) != (TEST_RESAMPLES, TEST_BOOTSTRAP_SEED):
            raise SystemExit(
                f"not read: {args.resamples} resamples, seed {args.bootstrap_seed}; "
                f"registered {TEST_RESAMPLES} at {TEST_BOOTSTRAP_SEED}"
            )
    if window == "test":
        check_resamples(args, levels)
        # A failed outcome-neutral test withdraws the organization, so no run whose battery did
        # not hold, or that recorded none, enters a test read.
        failed = [b["file"] for b in batteries if not b["holds"]]
        if failed:
            raise SystemExit(
                f"not read: outcome-neutral battery missing or failed in {failed}; the "
                "organization is withdrawn"
            )
    # Check 5 is part of the withdrawal rule, so a read of the sealed window cannot go without it.
    # A K, a bound or a test read rests on the SESOI, so none is taken on an unregistered metric.
    if sesoi is None and (args.sizing or args.sensitivity or window == "test"):
        raise SystemExit(
            f"{args.metric} has no registered SESOI: no --sizing, --sensitivity or test read"
        )
    # A K or a bound carries the units of the metric it was made on.
    for artifact in (args.sizing, args.sensitivity):
        made_on = (
            json.loads(artifact.read_text()).get("metric", "exact_match") if artifact else None
        )
        if made_on is not None and made_on != args.metric:
            raise SystemExit(f"{artifact} was made on {made_on}, this read is on {args.metric}")
    # Check 5 tests the apparatus once per cell, on the registered score, so a co-primary read
    # takes its cell's (`decomposition.coprimary_read`).
    cell_metric = REGISTERED_METRIC if args.metric == COPRIMARY_METRIC else args.metric
    if window == "test" and not args.planted:
        raise SystemExit(
            "a test-window read needs --planted: outcome-neutral check 5 withdraws an "
            "organization that fails it"
        )
    # Bounds are registered before the test window, so it is never read without them.
    if window == "test" and not args.sensitivity:
        raise SystemExit("a test-window read needs --sensitivity: its registered bounds")
    planted = None
    if args.planted:
        planted_run = json.loads(args.planted.read_text())
        try:
            planted_left = length.of_verdict(
                planted_run, args.planted, org=args.org, accept=(length.UNKNOWN,)
            )
        except ValueError as error:
            raise SystemExit(str(error)) from error
        planted_said = f"{args.planted.name}, {length.said(planted_left)}"
        # Its verdict may count an example too long for the model, so check 5 cannot rest on it.
        if window == "test" and planted_left is None:
            raise SystemExit(f"not read: a test read's check 5 run does not say: {planted_said}")
        print(planted_said, flush=True)
        # Check 5 reads the planted run's verdict, which is on the metric the run was scored by.
        if planted_run.get("metric", "exact_match") != cell_metric:
            raise SystemExit(
                f"{args.planted} is scored on {planted_run.get('metric', 'exact_match')}"
            )
        try:
            # The plan names no rank for the rerun's planted run, so it may be the registered one's
            # or the cell's own.
            made = {**cell_made, "lora_rank": [REGISTERED_RANK, lora_rank]}
            check = planted_convention(planted_run, org=args.org, train_size=train_size, made=made)
        except ValueError as error:
            raise SystemExit(str(error)) from error
        wrong_file = not_check_5(check.evidence)
        if wrong_file is not None:
            raise SystemExit(f"{args.planted} is not {args.org}'s check 5 run: {wrong_file}")
        planted = {"file": str(args.planted), "passed": check.passed, **check.evidence}
        planted |= state(planted_left)
        if not apparatus_holds([check]):
            if window == "test":
                withdraw(args.out, args.org, check, lora_rank=lora_rank)
            raise SystemExit(
                f"{args.planted}: check 5 failed ({check.evidence}); the organization is "
                "withdrawn and its cells are not read"
            )
    runs_fixed, k_source, k_from = len(runs), "all runs", None
    if args.sizing:
        sizing_artifact = json.loads(args.sizing.read_text())
        try:
            runs_fixed = pilot_sizing(
                sizing_artifact,
                str(args.sizing),
                org=args.org,
                require_org=window == "test",
                cell=(args.hypothesis, args.foreign_source),
            )
        except ValueError as error:
            raise SystemExit(str(error)) from error
        coverage = sizing_artifact.get("kind") == K_COVERAGE
        if window == "test" and not coverage:
            raise SystemExit(
                f"not read: {args.sizing} is not a K coverage artifact; a test read takes its K "
                "from the coverage rule (k_coverage.py)"
            )
        k_source = f"{args.sizing}: {'runs' if coverage else 'sizing.runs'}"
        k_from = {
            "file": str(args.sizing),
            "org": sizing_artifact.get("org"),
            "runs": runs_fixed,
            # Set where the coverage rule was read at a registered K (`k_coverage.py
            # --registered-runs`), which a co-primary or H2 test read requires.
            "registered_runs": sizing_artifact.get("registered_runs"),
            "metric": sizing_artifact.get("metric", "exact_match"),
            "kind": sizing_artifact.get("kind", "pilot"),
            "cluster_unit": recorded_cluster(sizing_artifact, args.sizing),
            # A critical p calibrated at a registered K (`partitions.registered_coverage`).
            "calibrated": bool(sizing_artifact.get("calibrated")),
            "critical_p": sizing_artifact.get("critical_p"),
            # The cell the K was found for, which a test read checks (`require_test_read`).
            "cell": list(cell_of(sizing_artifact)),
            # The test sizes the coverage rule was simulated at, the second where the training
            # rate was refused; absent from an artifact that does not say (`require_both_sizes`).
            "planned_changes": sizing_artifact.get("planned_changes"),
            **(
                {"refused_changes": (sizing_artifact["refused_rate"] or {}).get("planned_changes")}
                if "refused_rate" in sizing_artifact
                else {}
            ),
        }
        # Only a test read is checked against its simulation's calibration.
        if window == "test":
            try:
                k_from["spread_targets"] = (
                    sizing_artifact["spread_targets"]
                    if coverage
                    else spread_targets(sizing_artifact)
                )
            except (KeyError, TypeError, ValueError) as error:
                raise SystemExit(
                    f"{args.sizing}: no per-run spread to calibrate on ({error})"
                ) from error
    bounds = None
    simulation = None
    if args.sensitivity:
        if not args.spread_target:
            raise SystemExit("--sensitivity needs --spread-target")
        if not args.h1_cells:
            raise SystemExit("--sensitivity needs --h1-cells")
        sensitivity = json.loads(args.sensitivity.read_text())
        if sensitivity.get("org") != args.org:
            raise SystemExit(
                f"{args.sensitivity} simulates {sensitivity.get('org')}, not {args.org}"
            )
        try:
            bounds = sensitivity_bounds(
                sensitivity,
                args.spread_target,
                levels,
                cells=args.h1_cells,
                cell=(args.hypothesis, args.foreign_source),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise SystemExit(f"not read: {args.sensitivity}: {error}") from error
        invalid = {c: b for c, b in bounds.items() if not valid_bound(b)}
        if invalid:
            raise SystemExit(f"{args.sensitivity}: bounds {invalid} are not detectable effects")
        simulation = {
            "file": str(args.sensitivity),
            "org": sensitivity["org"],
            "cell": list(cell_of(sensitivity)),
            "runs": sensitivity.get("runs"),
            "spread_target": args.spread_target,
            "cells": args.h1_cells,
            "spread_targets": sensitivity.get("spread_targets"),
            "planned_changes": sensitivity.get("planned_changes"),
            **{key: sensitivity[key] for key in ("refused_changes",) if key in sensitivity},
            "metric": sensitivity.get("metric", "exact_match"),
            "cluster_unit": recorded_cluster(sensitivity, args.sensitivity),
            "calibrated": bool(sensitivity.get("calibrated")),
        }
    # Each sensitivity's listing checked against this read before any draw is taken: its window,
    # and the corpus it was made from, which must hold every example any run scored (the runs
    # past K are read too, so their examples are checked as well).
    read = set.intersection(*(eval_ids(results, "adapter") for results, _ in runs[:runs_fixed]))
    scored = set().union(*(eval_ids(results, "adapter") for results, _ in runs))
    for path, ids_listing in listings.values():
        listed = ids_listing.get("window")
        if READ_WINDOW.get(listed) != window:
            raise SystemExit(f"{path} lists the {listed} window, not this read's {window}")
        outside = sorted(scored - set(ids_listing.get("universe", [])))
        if outside:
            raise SystemExit(
                f"{path} was made from another corpus: {len(outside)} of the runs' examples, "
                f"{outside[:3]}, are not in it"
            )
    if window == "test":
        missing = [n for n in REGISTERED_SENSITIVITIES if n not in listings]
        if missing:
            raise SystemExit(f"a test-window read needs --without for {missing}")
    # Chains are a Gerrit test read's cluster unit (research log, 2026-10-21), and a K or a
    # bound carries the unit it was simulated in; the GitHub replication has no relation chains.
    if window == "test" and not args.replication and not args.chains:
        raise SystemExit("a test-window read resamples relation chains: give --chains")
    if (window == "test" and bool(args.chains)) != bool(args.test_chains):
        raise SystemExit("--test-chains goes with --chains on a test-window read, and only there")
    unit = cluster_unit["unit"]
    for artifact, summary in ((args.sizing, k_from), (args.sensitivity, simulation)):
        if summary is None:
            continue
        made_by, made_from = cluster_of(summary)
        if made_by != unit:
            raise SystemExit(f"{artifact} was made by {made_by}, this read is by {unit}")
        if made_from != cluster_unit.get("sha256"):
            raise SystemExit(f"{artifact} was made from other chains than {args.chains}")
    # Outcome-neutral check 2 is read before the cell, as every check is before a confirmatory
    # comparison: each half's own adapter against the base model on the registered score, over
    # the read's runs on the crossed interval, whatever cell or score the read is of. On the test
    # window a failure withdraws the organization; on the development window it is reported.
    positive_control = None
    if window == "test" or carries(runs[:runs_fixed], REGISTERED_METRIC):
        try:
            check = positive_control_crossed(
                runs,
                org=args.org,
                runs_fixed=runs_fixed,
                bootstrap_seed=args.bootstrap_seed,
                resamples=args.resamples,
                metric=REGISTERED_METRIC,
            )
        except (KeyError, ValueError) as error:
            raise SystemExit(f"not read: check 2: {error}") from error
        if window == "test" and not check.passed:
            withdraw(args.out, args.org, check, lora_rank=lora_rank)
        positive_control = {
            "name": check.name,
            "passed": check.passed,
            "evidence": check.evidence,
        }
    contrast = {"contrast": h2_contrast(args.foreign_source)} if h2 else {}
    calibrated = k_from.get("critical_p") if k_from and k_from.get("calibrated") else None
    cell = h1_over_partitions(
        runs,
        org=args.org,
        runs_fixed=runs_fixed,
        levels=levels,
        bounds=bounds,
        bootstrap_seed=args.bootstrap_seed,
        resamples=args.resamples,
        metric=args.metric,
        sesoi=sesoi or SESOI,
        critical=calibrated,
        **contrast,
    )
    # Beside H2's registered cell on s, binding no verdict: H1 and H2 on the same C++ examples and
    # draws over H2's K runs (Stage 1 report, "Verdicts and Readings"). H2's s' cell, which the
    # gate binds, is its own test read (`--metric logprob_per_token:other`), at its own K source's
    # critical p.
    joint = None
    if h2 and not args.exploratory and args.metric == REGISTERED_METRIC:
        joint = joint_over_partitions(
            runs,
            org=args.org,
            source=args.foreign_source,
            runs_fixed=runs_fixed,
            bootstrap_seed=args.bootstrap_seed,
            resamples=args.resamples,
            metric=args.metric,
        )
    sizing = runs_needed(cell["per_run"] + cell["runs_left_out"], xi=sesoi or SESOI)
    if sesoi is None:
        # The SESOI is 0.01 in exact match and means nothing on this metric, so the verdicts,
        # margins and K that compare against it are dropped or set to None. Intervals and
        # estimates stand.
        for key in (
            "verdicts",
            "below",
            "within_sesoi",
            "meaningful",
            "reproducibility",
            "p_bounded",
        ):
            cell[key] = None
        kept = ("pilot_runs", "sd", "sd_upper", "confidence")
        sizing = {key: value for key, value in sizing.items() if key in kept}
        sizing["runs"] = None
    # The registered sensitivities, beside the cell and binding nothing: the same runs, levels,
    # seed and draws, without each named set of examples.
    without = {}
    for name, (path, ids_listing) in listings.items():
        drop = set(ids_listing["ids"][name])
        # What the rule never reached among the cell's examples, stated beside it: what the
        # AI-trailer searches missed, and a GitHub member's pull requests of unknown branch.
        missed = {"ai_assisted": "ai_unsearched", "backport_only": "backport_unread"}.get(name)
        unsearched = (
            {"unsearched": len(set(ids_listing.get(missed, [])) & read)}
            if missed and (missed in ids_listing or name == "ai_assisted")
            else {}
        )
        kept = [
            ({arm: [r for r in rows if r["id"] not in drop] for arm, rows in results.items()}, k)
            for results, k in runs
        ]
        try:
            reduced = h1_over_partitions(
                kept,
                org=args.org,
                runs_fixed=runs_fixed,
                levels=levels,
                bounds=None,
                bootstrap_seed=args.bootstrap_seed,
                resamples=args.resamples,
                metric=args.metric,
                sesoi=sesoi or SESOI,
                critical=calibrated,
                change_averaged=False,
                **contrast,
            )
        except ValueError as error:
            without[name] = {
                "file": path,
                "listed": len(drop),
                **unsearched,
                "unreadable": str(error),
            }
            continue
        fields = (
            "intervals",
            "within_sesoi",
            "meaningful",
            "p_one_sided",
            "p_bounded",
            "bootstrap_se",
        )
        if sesoi is None:
            fields = ("intervals", "p_one_sided", "bootstrap_se")
        without[name] = {
            "file": path,
            "listed": len(drop),
            **unsearched,
            # The examples that left the cell, not ids that never entered it.
            "removed": cell["examples"] - reduced["examples"],
            "estimate": reduced["estimate"],
            "examples": reduced["examples"],
            **{key: reduced[key] for key in fields},
        }
    stated = state(left)
    head = {
        "hypothesis",
        "foreign_source",
        "exploratory",
        "run_files",
        "metric",
        "sesoi",
        "decoder",
        "lora_rank",
        "admissible",
        "k_source",
        "k_from",
        "levels",
        "window",
        "sensitivity",
        "planted_convention",
        "outcome_neutral_runs",
        "sizing",
        "without",
        "lexer_sure",
        "cluster_unit",
        "provenance",
        "positive_control",
        "joint",
        *stated,
    }
    if head & set(cell):
        raise SystemExit(f"cell keys {sorted(head & set(cell))} would overwrite the report's")
    report = {
        "hypothesis": args.hypothesis,
        "foreign_source": args.foreign_source,
        "exploratory": args.exploratory,
        "run_files": [str(p) for p in args.runs],
        "metric": args.metric,
        "sesoi": sesoi,
        "decoder": json.loads(next(iter(decoders))),
        "lora_rank": lora_rank,
        "admissible": str(args.admissible),
        "k_source": k_source,
        "k_from": k_from,
        "levels": levels,
        "window": window,
        "sensitivity": simulation,
        "planted_convention": planted,
        "outcome_neutral_runs": batteries,
        **stated,
        **cell,
        "sizing": sizing,
        "without": without,
        "lexer_sure": lexer_dropped,
        "cluster_unit": cluster_unit,
        "positive_control": positive_control,
        "joint": joint,
        "provenance": provenance_header(),
    }
    if window == "test":
        try:
            require_test_read(report, org=args.org, expected=expected)
            require_registered_analyses(report, org=args.org, expected=expected)
        except ValueError as error:
            raise SystemExit(f"not read: {error}") from error
    for c in levels:
        interval = cell["intervals"][c]
        print(
            f"{args.hypothesis} {args.org} over {len(cell['per_run'])} partitions at {c}: "
            f"{cell['estimate']:+.4f} "
            f"[{interval['low']:+.4f}, {interval['high']:+.4f}] "
            f"{cell['verdicts'][c] if cell['verdicts'] else 'no registered SESOI'}"
        )
    print(
        f"read over K={cell['runs']} of {cell['runs_computed']} computed; examples "
        f"{cell['examples']}, dropped {cell['dropped']}; reproducible "
        f"{cell['reproducibility']['holds'] if cell['reproducibility'] else None}; "
        f"sizing: sd {sizing['sd']:.4f}, upper "
        f"{sizing['sd_upper']:.4f}, K {sizing['runs']}"
    )
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
