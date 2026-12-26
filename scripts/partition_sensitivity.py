"""Operating characteristics of a cell over repeated partitions at the registered K, by simulation.

H1's cell, or H2's (`--foreign-source`, from `partition_pilot.py --hypothesis H2`), simulated on
the contrast and rows its pilot was read on (`power.cell_contrast`), at the cell counts and
planned changes `plan_cell` gives it.

Each simulated study draws the test window's changes from a pilot run's clusters on its cell's
contrast, own against sibling for H1 (sign-flip null, then a lift, as `decomposition_sensitivity.py`
does), each change keeping its project. K runs then each take the next of a random order over a pool
of admissible partitions built as the runs build them (`partition_pool`: the organization
deduplicated, projects assigned in a seeded order on training-window counts, `split_criteria` at the
fixed size), and score the changes once with seed-by-change churn and a run shift N(0, sigma_run)
(`seed_runs`, one seed). The cell is read off `partitioned_crossed_draws`, the interval the gate
reads. A second set of runs over disjoint partitions on the same changes measures reproducibility:
how often two aggregations differ by more than XI.

On a continuous score (`--metric logprob_per_token`, research log 2026-10-09) the pool is the
pilot's own runs averaged per change, the effect is a location shift (`power.shift_by`) and is its
own detectable effect, and each run adds change-by-run noise, per example and shared by a change, at
the sds measured on the pilot, before its shift (`power.continuous_runs`), the continuous
counterpart of churn; SESOI and XI are the metric's own (`decomposition.metric_sesoi`).

Every input is read from the artifact that fixed it, never typed: K from the pilot's sizing (or
`--runs`, recorded as the K source, for the K coverage rule's grid), the test window's size from the
decomposition sensitivity's projection, N and the split criteria's reference from the admissible
list. sigma_run is calibrated, not chosen: at each of four named points on the pilot's per-run
spread (its 90% lower bound, its estimate, its 90% upper bound, its 99% upper bound), the
shift at which K null runs on the pilot's number of changes spread that much. The artifact records
each input's source.

Reported per point: the calibration, the null's one-sided false-positive rate at each Holm level,
the detectable effect by bisection on the lift at the per-cell power that gives H1
`--hypothesis-power` over each count of cells in `--cells`, how often a null's upper bound falls
below it (the bounded reading before 2026-10-14; the registered margin is now the SESOI, whose null
rate `null_reads_absent`, less the false-positive rate, bounds from below), and the reproducibility
failure rate. `partition-sensitivity-openstack-stopping.json` is the data-dependent stopping rule
this design replaced, as its provenance's commit ran it.

    uv run --no-sync --no-active python scripts/partition_sensitivity.py \\
        --placebo datasets/results/rq1-placebo-openstack-v3.json \\
        --corpus datasets/gerrit --org openstack \\
        --pilot datasets/results/partition-pilot-openstack.json \\
        --projection datasets/results/project-windows-openstack-v3.json \\
        --admissible datasets/results/admissible-partitions-openstack.json \\
        --out datasets/results/partition-sensitivity-openstack.json
"""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import fmean, stdev

from sphragis.corpus.chains import chain_map, chains_sha256, relabel
from sphragis.corpus.frozen import read_kept
from sphragis.corpus.halves import assign, organization_train, project_counts, split_criteria
from sphragis.corpus.halves import halves as build_halves
from sphragis.corpus.load import earlier_examples
from sphragis.corpus.windows import WINDOWS
from sphragis.experiment import length
from sphragis.experiment.across import one_sided_p
from sphragis.experiment.cells import (
    REGISTERED_SPREAD_TARGET,
    SPREAD_TARGETS,
    cell_of,
    cluster_of,
    same_calibration,
)
from sphragis.experiment.decomposition import (
    COPRIMARY_METRIC,
    FAMILY_ALPHA,
    FOREIGN_SOURCES,
    H2_RUNS,
    REPLICATION_FAMILY,
    SESOI,
    halves,
    is_cpp,
    metric_sesoi,
    require_registered_source,
)
from sphragis.experiment.partitions import (
    K_MAX,
    K_MIN,
    TEST_SPREAD_TARGET,
    pilot_sizing,
    run_spread,
    spread_targets,
)
from sphragis.experiment.power import (
    _null,
    _shift,
    averaged_truth,
    cell_contrast,
    continuous_runs,
    realised_difference,
    seed_runs,
    shift_by,
)
from sphragis.experiment.runner import to_clusters
from sphragis.experiment.runs import decoder
from sphragis.measure.stats import (
    MIN_CLUSTERS,
    Cluster,
    equal_halves,
    partitioned_crossed_draws,
    percentile_interval,
)
from sphragis.provenance import provenance_header

parser = argparse.ArgumentParser(description=__doc__)
# Exact match resamples a placebo run; a continuous metric resamples the pilot's runs and reads no
# placebo, so an organization admitted after its placebo was run needs none.
parser.add_argument("--placebo", type=Path, help="a single-seed placebo run (exact match only)")
parser.add_argument("--corpus", type=Path, required=True, help="the corpus root, for projects")
parser.add_argument("--org", required=True)
parser.add_argument(
    "--pilot", type=Path, required=True, help="partition_pilot's artifact: K and the run spread"
)
parser.add_argument(
    "--projection", type=Path, required=True, help="project_windows.py's artifact: test size"
)
parser.add_argument(
    "--admissible", type=Path, required=True, help="the admissible list: N and the reference"
)
# Seed-by-change churn: the share of an arm's outcomes a run redraws (BINARY_REDRAW). Binary
# only: a continuous score's churn is the pilot's change-by-run sd, measured.
parser.add_argument("--redraw", type=float, help="exact match: BINARY_REDRAW; continuous: 0")
# Power per hypothesis test: Nature's registered-report guidelines ask 0.95 or higher for every
# proposed test. H1 passes only when every admitted organization's cell does (intersection-union),
# so over k independent cells each cell needs hypothesis_power ** (1 / k).
parser.add_argument("--hypothesis-power", type=float, default=0.95)
# The admitted set is fixed at Stage 1 submission: one bound per possible count of H1 cells.
parser.add_argument(
    "--cells",
    type=int,
    nargs="+",
    help="cells intersected: H1's (2 4 6 by default, 1 for a replication member), H2's (1 2)",
)
# Monte Carlo error of a power estimate at 1,000 trials: about 0.007 near 0.95, 0.004 near 0.983.
# Trials share seeds across bisection steps, so power is compared on common random numbers.
parser.add_argument("--trials", type=int, default=1000, help="per bisection step")
# Monte Carlo error of a false-positive rate near 0.0125 at 4,000 trials: about 0.0018, a
# quarter of the nominal rate's distance to the next Holm level's.
parser.add_argument("--null-trials", type=int, default=4000, help="for the null's error rates")
# The gate's registered resample count, so the simulated interval is the one the reading uses.
parser.add_argument("--resamples", type=int, default=10_000, help="bootstrap draws per trial")
# Bisection on the lift over [0, LIFT_CEILING]: ten halvings resolve it to 0.3 / 1,024, about
# 0.0003, below the lift change that moves power by the 0.007 Monte Carlo error.
parser.add_argument("--steps", type=int, default=10)
# Studies per point of the sigma_run calibration: one study's spread over K = 24 runs has a
# standard error of about s / sqrt(2 (K - 1)), 0.0026 at 0.0177, so the mean of 100 is good to
# about 0.0003. Ten bisection steps over [0, CALIBRATION_CEILING] resolve sigma_run to 0.00006.
parser.add_argument("--calibration-trials", type=int, default=100)
parser.add_argument("--calibration-steps", type=int, default=10)
# Any fixed value, fixed so the simulation reproduces.
parser.add_argument("--seed", type=int, default=43)
parser.add_argument("--workers", type=int, default=6)
# Enough admissible partitions that two disjoint sets of K_MAX are drawn from many combinations.
parser.add_argument("--partitions", type=int, default=400, help="admissible partitions pooled")
# As `admissible_partitions.py` bounds its search: an organization that rarely qualifies is
# refused rather than searched until the allocation ends.
parser.add_argument("--max-seed", type=int, default=2_000, help="stop searching past this seed")
# The per-example score simulated: exact match, binary, or the reference's mean log-probability
# per token, continuous (research log, 2026-10-09). The pilot and placebo must be scored on it.
parser.add_argument(
    "--metric",
    choices=("exact_match", "logprob_per_token", COPRIMARY_METRIC),
    default="exact_match",
)
parser.add_argument(
    "--chains",
    type=Path,
    help="relation_chains.py's artifact: draw relation chains instead of changes (2026-10-21)",
)
# The coverage search over K (research log, 2026-10-09): K in place of the pilot's sizing, and the
# null alone, without the detectable-effect bisection.
parser.add_argument("--runs", type=int, help="K to simulate in place of the pilot's sizing")
parser.add_argument("--null-only", action="store_true", help="the null's rates only, no bisection")
# A replication member sized from its development rate has its K simulated at the refused rate's
# size too (registered decisions, 2026-12-22); its bound is simulated at the planned size alone.
parser.add_argument(
    "--planned-from",
    choices=("test", "refused"),
    default="test",
    help="the projection's planned size, or the one its refused rate gives (with --null-only)",
)
# H2 at K = 40 holds its null at 95% but not at 97.5% (research log, 2026-10-29), so its critical
# value is calibrated from the simulated null at each spread point (research log, 2026-10-30).
parser.add_argument(
    "--calibrate",
    action="store_true",
    help="read a cell supported at p below the null's alpha-quantile, never above alpha",
)
parser.add_argument(
    "--foreign-source",
    choices=FOREIGN_SOURCES,
    help="H2's source: the pilot must be H2's cell against it; none for H1",
)
# The spread rule (Stage 1 report, Execution step 1): a test read whose per-run spread exceeds its
# sizing bound is simulated at that spread, at its K and realised size, and calibrated on a miss.
parser.add_argument(
    "--test-read",
    type=Path,
    help="a partition_pilot.py test read: simulate its cell's null at the read's own spread",
)
# One or more of the pilot's spread points alone (all four by default). Trial and calibration
# seeds depend on the trial index alone, never on the point, so a point simulated alone reads as
# it does beside the others, and the registered point can be read without the other three.
parser.add_argument(
    "--spread-target",
    choices=SPREAD_TARGETS,
    action="append",
    help="simulate only this spread point (repeatable); every point by default",
)
parser.add_argument("--out", type=Path, required=True)

Pool = list[tuple[Cluster, str]]


def with_projects(
    clusters: list[Cluster], corpus: Path, org: str, chain_of: dict[str, str] | None = None
) -> Pool:
    """Each cluster with its change's, or chain's, project, which must be exactly one."""
    project_of: dict[str, set[str]] = defaultdict(set)
    # Not deduplicated: a pilot whose halves were deduplicated apart scored changes the
    # organization's own deduplication removes.
    for row in earlier_examples(corpus, org):
        key = row["change_id"] if chain_of is None else chain_of.get(row["change_id"])
        if key is not None:
            project_of[key].add(row["project"])
    pool: Pool = []
    for cluster in clusters:
        projects = project_of.get(cluster.change_id, set())
        if len(projects) != 1:
            raise SystemExit(f"change {cluster.change_id} maps to projects {projects}")
        pool.append((cluster, next(iter(projects))))
    return pool


def pilot_pool(
    placebo: Path,
    corpus: Path,
    org: str,
    metric: str = "exact_match",
    chain_of: dict[str, str] | None = None,
) -> Pool:
    """The pilot's own-against-sibling clusters on both halves, each with its change's project;
    with `chain_of`, its chains'."""
    results = json.loads(placebo.read_text())["results"]
    if chain_of is not None:
        relabel((row for rows in results.values() for row in rows), chain_of)
    seed = json.loads(placebo.read_text())["seeds"][0]
    clusters: list[Cluster] = []
    first, second = halves(org)
    for window, sibling in ((first, second), (second, first)):
        own = results[f"adapter:{window}|{window}|s{seed}"]
        other = results[f"adapter:{sibling}|{window}|s{seed}"]
        clusters.extend(to_clusters(own, other, metric=metric))
    return with_projects(clusters, corpus, org, chain_of)


def partition_pool(
    corpus: Path, org: str, reference: Path, size_floor: int, count: int, max_seed: int
) -> tuple[list[dict[str, int]], list[int]]:
    """The first `count` admissible partitions, built as the runs build them, and their seeds.

    The organization deduplicated once, projects assigned in each seed's order on training-window
    counts, and `split_criteria` read at the fixed size against the reference's ceiling
    (`organization_train`: after the organization's dedup a half's own removes nothing).
    """
    rows = read_kept(corpus, org).rows
    train = organization_train(rows, WINDOWS)
    ref = json.loads(reference.read_text())["halves"]
    counts = dict(project_counts(rows, WINDOWS["train"]))
    pool: list[dict[str, int]] = []
    seeds: list[int] = []
    seed = 0
    while len(pool) < count:
        seed += 1
        if seed > max_seed:
            raise SystemExit(f"{org}: {len(pool)} admissible partitions by seed {max_seed}")
        own = build_halves(rows, train, WINDOWS["train"], seed)
        if split_criteria(own, ref, size_floor=size_floor)["qualifies"]:
            pool.append(assign(counts, order_seed=seed))
            seeds.append(seed)
    return pool, seeds


def cpp_change_share(pilot: dict, org: str) -> tuple[int, int]:
    """The pilot's first run's changes with a C++ example, and all its changes, over the examples
    its halves' own adapters scored: what an H2 cell reads of a window, by change."""
    file = pilot["run_files"][0]
    run = json.loads(Path(file).read_text())
    seed = run["seeds"][0]
    rows = []
    for half in halves(org):
        key = f"adapter:{half}|{half}|s{seed}"
        if key not in run["results"]:
            raise ValueError(f"{file} scored no {key}")
        rows += run["results"][key]
    changes = {r["change_id"] for r in rows}
    return len({r["change_id"] for r in rows if is_cpp(r)}), len(changes)


#: The H2 cell counts a simulation's bounds are read at: one score alone, s and s′ in one pair
#: direction, and both directions when Qt and Chromium are both admitted (`registered_read`).
H2_CELL_COUNTS = (1, 2, 4)


def plan_cell(
    pilot: dict,
    *,
    org: str,
    foreign_source: str | None,
    cells: list[int] | None,
    metric: str,
    placebo: Path | None,
    projected: float,
) -> tuple[list[int], int, dict | None]:
    """The cell counts a simulation's bounds are read at and the test changes it plans, for the
    pilot's cell, with the C++ share an H2 plan was scaled by.

    H1's bounds are read at each count of cells in `cells`, on the projected changes. H2 is two
    confirmatory cells per pair direction, s and s′ (research log, 2026-11-13): two against one
    foreign source, four with Qt and Chromium both admitted, read both ways
    (`registered_design`). It is read at 1, 2 and 4 cells by default, as H1 is at every count up
    to its registered six; it is simulated on a continuous metric from its pilot's runs without a
    placebo, and reads a window's C++ examples only, so it plans the projected changes in the
    share of the pilot's changes that carry one. Both round down.
    """
    hypothesis, source = cell_of(pilot)
    if source != foreign_source:
        raise ValueError(
            f"the pilot is {hypothesis}'s cell against {source}, not against {foreign_source}"
        )
    if hypothesis == "H1":
        # Each admitted organization is two H1 cells, one per co-primary score; a GitHub
        # replication member is read alone, as one cell (`registered_read`).
        cells = cells or ([1] if org in REPLICATION_FAMILY else [2, 4, 6])
        if min(cells) < 1:
            raise ValueError("--cells counts H1 cells, at least one")
        return cells, int(projected), None
    # H2 is two cells per pair direction, s and s′ beside it as its co-primary (research log,
    # 2026-11-13): one direction against a foreign source, or `H2_PAIR` both ways when both are
    # admitted (`decomposition._h2_read`); one cell reads it on a single score, as the
    # registration did before.
    cells = cells or list(H2_CELL_COUNTS)
    if not set(cells) <= set(H2_CELL_COUNTS):
        raise ValueError(
            "H2 is read at 1, 2 or 4 cells (s and s′ per pair direction); "
            f"--cells {cells} does not apply"
        )
    if metric == "exact_match" or placebo is not None:
        raise ValueError("H2 is simulated on a continuous metric from its pilot's runs, no placebo")
    cpp, changes = cpp_change_share(pilot, org)
    size = int(projected * cpp / changes)
    if size < 2 * MIN_CLUSTERS:
        raise ValueError(
            f"{size} planned C++ changes: the gate reads no half of fewer than {MIN_CLUSTERS}"
        )
    return sorted(set(cells)), size, {"cpp_changes": cpp, "changes": changes}


def averaged_pool(
    pilot: dict, corpus: Path, org: str, metric: str, chain_of: dict[str, str] | None = None
) -> tuple[Pool, tuple[float, float], float]:
    """A continuous score's pool: each change averaged over the pilot's runs, with its project,
    and the change-by-run noise the simulated runs add back (`power.averaged_truth`), on the
    contrast and rows the pilot's cell was read on (`power.cell_contrast`)."""
    runs = []
    for path in pilot["run_files"]:
        run = json.loads(Path(path).read_text())
        if chain_of is not None:
            relabel((row for rows in run["results"].values() for row in rows), chain_of)
        runs.append((run["results"], run["seeds"][0]))
    arms, keep = cell_contrast(pilot)
    truth, noise, shrink = averaged_truth(
        runs, halves=halves(org), metric=metric, arms=arms, keep=keep
    )
    return with_projects(truth, corpus, org, chain_of), noise, shrink


def pools(
    placebo: Path | None,
    corpus: Path,
    org: str,
    admissible_path: Path,
    count: int,
    max_seed: int,
    metric: str = "exact_match",
    pilot: dict | None = None,
    chain_of: dict[str, str] | None = None,
) -> tuple[Pool, list[dict[str, int]], int, tuple[float, float], float | None]:
    """The pilot's clusters, the first `count` admissible partitions and the last seed tried.

    The partitions are rebuilt from `corpus`, so they must reproduce the committed admissible list
    they extend, and assign every project a pilot change comes from.
    """
    admissible = json.loads(admissible_path.read_text())
    # A binary score resamples the placebo run, its churn calibrated apart (--redraw); a continuous
    # one resamples the pilot's runs averaged, with their change-by-run sd as its churn.
    if metric == "exact_match":
        if placebo is None:
            raise SystemExit("exact match is simulated from a placebo run; no placebo was given")
        pool, noise, shrink = pilot_pool(placebo, corpus, org, metric, chain_of), (0.0, 0.0), None
    elif pilot is None:
        raise SystemExit(f"{metric} is simulated from the pilot's runs; no pilot was given")
    else:
        pool, noise, shrink = averaged_pool(pilot, corpus, org, metric, chain_of)
    partitions, seeds = partition_pool(
        corpus, org, Path(admissible["reference"]), admissible["size_floor"], count, max_seed
    )
    listed = admissible["admissible"]
    if seeds[: len(listed)] != listed:
        raise SystemExit(f"{corpus} does not reproduce the admissible list {admissible_path}")
    missing = {p for _, p in pool} - set(partitions[0])
    if missing:
        raise SystemExit(f"pilot changes from projects no partition assigns: {sorted(missing)}")
    return pool, partitions, seeds[-1], noise, shrink


_PARTITIONS: list[dict[str, int]] = []
# Set once per worker: whether the score is continuous, the SESOI its readings compare to, and a
# continuous score's change-by-run noise (shared by a change, per example).
_CONTINUOUS = False
_SESOI = SESOI
_NOISE = (0.0, 0.0)


def _init(
    partitions: list[dict[str, int]],
    continuous: bool = False,
    sesoi: float = SESOI,
    noise: tuple[float, float] = (0.0, 0.0),
) -> None:
    global _PARTITIONS, _CONTINUOUS, _SESOI, _NOISE
    _PARTITIONS, _CONTINUOUS, _SESOI, _NOISE = partitions, continuous, sesoi, noise


def worker_args(
    partitions: list[dict[str, int]], metric: str, noise: tuple[float, float]
) -> tuple[list[dict[str, int]], bool, float, tuple[float, float]]:
    """`_init`'s arguments for a metric: whether it is continuous and its registered SESOI."""
    sesoi = metric_sesoi(metric)
    if sesoi is None:
        raise SystemExit(f"{metric} has no registered SESOI")
    return partitions, metric != "exact_match", sesoi, noise


def _run(
    truth: Pool, side_of: dict[str, int], *, sigma_run: float, redraw: float, rng: random.Random
) -> list[list]:
    """One run: an admissible partition of the projects, scored once with its own shift."""
    clusters = [c for c, _ in truth]
    if _CONTINUOUS:
        (scored,) = continuous_runs(clusters, seeds=1, sigma_b=sigma_run, noise=_NOISE, rng=rng)
    else:
        (scored,) = seed_runs(clusters, seeds=1, sigma_b=sigma_run, redraw=redraw, rng=rng)
    run: list[list] = [[], []]
    for cluster, (_, project) in zip(scored, truth, strict=True):
        run[side_of[project]].append(cluster)
    return run


def _sequence(
    truth: Pool, order: list[int], k: int, *, sigma_run: float, redraw: float, stream: str
) -> list:
    """K runs, on the first K partitions of `order`, each scored on a stream of its own.

    A run's own stream keeps every run's shift and churn common across lifts; only within a run
    can the churn's draws diverge, where a lifted outcome changes how many are redrawn.
    """
    return [
        _run(
            truth,
            _PARTITIONS[p],
            sigma_run=sigma_run,
            redraw=redraw,
            rng=random.Random(f"{stream}-{i}"),
        )
        for i, p in enumerate(order[:k])
    ]


def trial(job: tuple) -> dict:
    pool, size, lift, sigma_run, redraw, resamples, seed, levels, k, check = job
    rng = random.Random(seed)
    truth: Pool = []
    for _ in range(size):
        cluster, project = pool[rng.randrange(len(pool))]
        # Positional ids: a change drawn twice is two clusters, as the bootstrap assumes.
        nulled = _null(cluster, rng)
        drawn = shift_by(nulled, lift) if _CONTINUOUS else _shift(nulled, lift, rng)
        truth.append((Cluster(f"c{len(truth)}", drawn.treatment, drawn.control), project))
    # Two disjoint sequences of partitions: the second is the independent aggregation the
    # reproducibility check compares against.
    order = rng.sample(range(len(_PARTITIONS)), 2 * K_MAX)
    runs = _sequence(
        truth, order[:K_MAX], k, sigma_run=sigma_run, redraw=redraw, stream=f"run-{seed}"
    )
    # Its own stream, so the bootstrap never replays the draws that built the truth.
    estimate, draws = partitioned_crossed_draws(
        runs, seed=random.Random(f"bootstrap-{seed}").randrange(2**31), resamples=resamples
    )
    intervals = {c: percentile_interval(draws, c) for c in levels}
    out = {
        "estimate": estimate,
        "p": one_sided_p(draws),
        "supported": {c: lo > 0.0 for c, (lo, _) in intervals.items()},
        "high": {c: hi for c, (_, hi) in intervals.items()},
        "absent": {c: lo > -_SESOI and hi < _SESOI for c, (lo, hi) in intervals.items()},
    }
    if check:
        again = _sequence(
            truth, order[K_MAX:], k, sigma_run=sigma_run, redraw=redraw, stream=f"again-{seed}"
        )
        # XI is the SESOI (`partitions.XI`), in the metric's own units.
        out["disagree"] = abs(fmean(equal_halves(r) for r in again) - estimate) > _SESOI
    return out


def spread(job: tuple) -> float:
    """The standard deviation of K null runs' estimates on one simulated set of changes."""
    pool, size, sigma_run, redraw, k, seed = job
    rng = random.Random(seed)
    truth: Pool = []
    for _ in range(size):
        cluster, project = pool[rng.randrange(len(pool))]
        drawn = _null(cluster, rng)
        truth.append((Cluster(f"c{len(truth)}", drawn.treatment, drawn.control), project))
    order = rng.sample(range(len(_PARTITIONS)), k)
    runs = _sequence(truth, order, k, sigma_run=sigma_run, redraw=redraw, stream=f"spread-{seed}")
    return stdev(equal_halves(r) for r in runs)


# Three times the largest shift the four targets have needed (about 0.02); a target it cannot
# reach is refused rather than silently capped.
CALIBRATION_CEILING = 0.06
# Calibration studies take seeds past every trial's (args.seed + t, t below the trial count).
CALIBRATION_SEED_OFFSET = 10_000
# The lift bracket's top, as `decomposition_sensitivity.py` uses: ten times the detectable lifts
# found so far (about 0.03); a target it cannot reach is refused rather than reported at the top.
LIFT_CEILING = 0.3
# A continuous score's bracket, in its own units: five times its SESOI (`likelihood-sesoi.json`)
# rounded up to 0.1, so ten halvings resolve it to about 0.0001, below the shift that moves power
# by the Monte Carlo error near 0.95.
CONTINUOUS_CEILING = 0.1
# Seed-by-change churn on exact match, calibrated against the two identical nulls marker-0 and
# sym-0 (`crossed_coverage.py --calibrate`, research log 2026-09-23).
BINARY_REDRAW = 0.055
# Draws per realised difference, as `decomposition_sensitivity.py`, whose detectable effects
# these replace.
EFFECT_DRAWS = 300


def calibrate(executor, pool, args, target: float, size: int) -> dict:
    """The run shift sigma_run at which K null runs on `size` changes spread by `target`.

    A run's estimate already varies with its partition and with churn; sigma_run is what is
    added on top. Bisection on the mean spread over `--calibration-trials` studies; when the
    spread with no added shift already exceeds the target, sigma_run is 0 and that is recorded.
    """

    def mean_spread(sigma_run: float) -> float:
        jobs = [
            (pool, size, sigma_run, args.redraw, args.runs, args.seed + CALIBRATION_SEED_OFFSET + t)
            for t in range(args.calibration_trials)
        ]
        return fmean(executor.map(spread, jobs, chunksize=1))

    at_zero = mean_spread(0.0)
    if at_zero >= target:
        return {"target": target, "sigma_run": 0.0, "spread": at_zero, "floor": True}
    if mean_spread(CALIBRATION_CEILING) < target:
        raise SystemExit(
            f"a run spread of {target:.4f} is out of reach below sigma_run {CALIBRATION_CEILING}"
        )
    low, high = 0.0, CALIBRATION_CEILING
    for _ in range(args.calibration_steps):
        mid = (low + high) / 2
        if mean_spread(mid) < target:
            low = mid
        else:
            high = mid
    sigma_run = (low + high) / 2
    return {
        "target": target,
        "sigma_run": sigma_run,
        "spread": mean_spread(sigma_run),
        "floor": False,
        "spread_at_zero": at_zero,
    }


def trials_at(
    executor,
    pool: Pool,
    *,
    size: int,
    lift: float,
    sigma_run: float,
    redraw: float,
    resamples: int,
    seed: int,
    levels: list,
    runs: int,
    count: int,
    check: bool = False,
) -> list[dict]:
    """`count` simulated studies on `size` changes at `lift`, trial t seeded `seed + t`."""
    jobs = [
        (pool, size, lift, sigma_run, redraw, resamples, seed + t, levels, runs, check)
        for t in range(count)
    ]
    return list(executor.map(trial, jobs, chunksize=1))


def _trials(executor, pool, args, lift, sigma_run, levels, check=False, count=None) -> list[dict]:
    return trials_at(
        executor,
        pool,
        size=args.size,
        lift=lift,
        sigma_run=sigma_run,
        redraw=args.redraw,
        resamples=args.resamples,
        seed=args.seed,
        levels=levels,
        runs=args.runs,
        count=count or args.trials,
        check=check,
    )


def critical_p(null: list[dict], level: float) -> float:
    """The one-sided p below which a cell reads supported, calibrated on `null`'s studies: their
    alpha-quantile, so no more than alpha of them fall below it (Loh 1987; research log,
    2026-10-30). `supported` also requires the interval, so calibration only ever tightens it."""
    if not null:
        raise ValueError("a critical p needs null studies to calibrate on")
    alpha = (1.0 - level) / 2.0
    ps = sorted(t["p"] for t in null)
    return ps[int(alpha * len(ps))]


def supported(t: dict, level: float, critical: dict[float, float] | None) -> bool:
    """Whether trial `t` reads supported at `level`: its interval, and with a calibrated critical
    p, its p below that too."""
    return t["supported"][level] and (critical is None or t["p"] < critical[level])


class PowerNotReached(ValueError):
    """No lift under the bracket's top reaches the target power: the cell detects nothing below
    it. Separate from every other error a trial can raise, which must not read as this."""


def lift_ceiling(continuous: bool) -> float:
    """The top of the lift bracket a detectable effect is searched under, in the metric's units."""
    return CONTINUOUS_CEILING if continuous else LIFT_CEILING


def detectable_lift(
    trials_at_lift: Callable[[float], list[dict]],
    *,
    level: float,
    target_power: float,
    critical: dict[float, float] | None,
    continuous: bool,
    steps: int,
) -> float:
    """The smallest lift at which the cell reads supported at `level` in `target_power` of its
    trials: bisection over [0, the metric's ceiling] in `steps` halvings, each step's trials from
    `trials_at_lift` (common random numbers across steps). Refused when the ceiling is reached."""
    ceiling = lift_ceiling(continuous)
    low, high = 0.0, ceiling
    for _ in range(steps):
        mid = (low + high) / 2
        if fmean(supported(t, level, critical) for t in trials_at_lift(mid)) >= target_power:
            high = mid
        else:
            low = mid
    if high == ceiling:
        raise PowerNotReached(f"power {target_power} not reached")
    return high


def realised_effect(
    lift: float, *, continuous: bool, pilot_halves: list[list[Cluster]], seed: int
) -> float:
    """The effect a lift realises: a shift realises itself; on exact match a lift realises what
    the pilot's rates allow, averaged over the first pooled partition's halves."""
    if continuous:
        return lift
    return fmean(
        realised_difference(h, lift=lift, seed=seed, draws=EFFECT_DRAWS) for h in pilot_halves
    )


def only_a_miss(
    null: list[dict], levels: list, critical: dict[float, float] | None
) -> dict[float, float] | None:
    """`critical` where the null misses nominal at some level, else None: at a test read's spread
    the rule calibrates a miss alone, as `partitions.null_reading` reads it."""
    holds = all(fmean(t["supported"][c] for t in null) <= (1.0 - c) / 2.0 for c in levels)
    return None if holds else critical


def read_for_spread(
    report: dict, pilot: dict, args: argparse.Namespace, *, runs_given: bool = False
) -> dict:
    """What a test read gives the spread rule's simulation: its per-run spread, K and realised
    size, refused unless it is a test read of this pilot's organization, cell, metric and cluster
    unit whose K was calibrated on this pilot, and whose spread exceeds its sizing bound; and when
    a K was given besides (`runs_given`), since K is the read's."""
    if runs_given:
        raise ValueError("a test read gives the spread rule its K; give no --runs")
    if report.get("window") != "test":
        raise ValueError(f"read on the {report.get('window')} window, not the test window")
    checks = (
        (report.get("org") == args.org, f"is {report.get('org')}'s read, not {args.org}'s"),
        (cell_of(report) == cell_of(pilot), f"reads {cell_of(report)}, the pilot {cell_of(pilot)}"),
        (
            report.get("metric", "exact_match") == args.metric,
            f"is on {report.get('metric', 'exact_match')}, not {args.metric}",
        ),
        (cluster_of(report) == cluster_of(pilot), "was not drawn as the pilot was"),
        (
            same_calibration(
                (report.get("k_from") or {}).get("spread_targets"), spread_targets(pilot)
            ),
            "took its K from another pilot",
        ),
    )
    for holds, reason in checks:
        if not holds:
            raise ValueError(reason)
    length.count(report, where="the read")
    spread = run_spread(report)
    bound = report["k_from"]["spread_targets"][REGISTERED_SPREAD_TARGET]
    if not spread > bound:
        raise ValueError(f"per-run spread {spread:.5f} is within its sizing bound {bound:.5f}")
    return {
        "file": str(args.test_read),
        "spread": spread,
        "bound": bound,
        "runs": report["runs"],
        "changes": report["changes"],
    }


def _cached_trials(
    at_lift: dict[float, list[dict]], executor, pool, args, lift, sigma_run, levels
) -> list[dict]:
    """The trials at `lift`, every level read, simulated once per calibration point."""
    if lift not in at_lift:
        at_lift[lift] = _trials(executor, pool, args, lift, sigma_run, levels)
    return at_lift[lift]


def main() -> None:
    args = parser.parse_args()
    pilot = json.loads(args.pilot.read_text())
    # The pilot's spread and the placebo's outcomes must come from one decoder; a pilot written
    # before pilots recorded theirs is read through its first run.
    pilot_decoder = pilot.get("decoder") or decoder(
        json.loads(Path(pilot["run_files"][0]).read_text())
    )
    if args.placebo is not None:
        placebo_decoder = decoder(json.loads(args.placebo.read_text()))
        if json.dumps(pilot_decoder, sort_keys=True) != json.dumps(placebo_decoder, sort_keys=True):
            raise SystemExit(
                f"{args.pilot} decoded as {pilot_decoder}, {args.placebo} as {placebo_decoder}"
            )
    admissible = json.loads(args.admissible.read_text())
    projection = json.loads(args.projection.read_text())
    if projection["org"] != args.org or projection["test"] is None:
        raise SystemExit(f"{args.projection}: no test-window projection for {args.org}")
    refused = projection.get("refused")
    if args.planned_from == "refused" and (refused is None or not args.null_only):
        raise SystemExit(
            f"--planned-from refused: {args.projection} refused no rate"
            if refused is None
            else "--planned-from refused sizes K alone; it takes --null-only"
        )
    # Chains are drawn instead of changes only on a pilot read under chains, and the other way
    # round; the planned test changes become chains at the training window's ratio, the window
    # nearest the test window's size (a larger window joins more of its changes into chains).
    try:
        unit, pilot_chains = cluster_of(pilot)
    except ValueError as error:
        raise SystemExit(f"{args.pilot} was {error}") from error
    if (args.chains is not None) != (unit == "chain"):
        raise SystemExit(f"the pilot was read by {unit}; --chains must match it")
    chain_of = ratio = drawn = None
    if args.chains is not None:
        chain_artifact = json.loads(args.chains.read_text())
        if pilot["cluster_unit"].get("file") != str(args.chains):
            raise SystemExit(f"the pilot read chains from {pilot['cluster_unit'].get('file')}")
        # The path can name a file regenerated since the pilot read it.
        drawn = chains_sha256(chain_artifact)
        if drawn != pilot_chains:
            raise SystemExit(f"{args.chains} is not the chains file the pilot read")
        chain_of = chain_map(chain_artifact, args.org)
        train = chain_artifact["windows"]["train"]
        ratio = train["clusters_by_chain"] / train["clusters_by_change"]
    # Whole changes (or chains), rounded down: a projection is not an observed count.
    try:
        if args.foreign_source is not None:
            require_registered_source(args.foreign_source)
        sized = pilot_sizing(pilot, str(args.pilot), org=args.org, cell=cell_of(pilot))
        args.cells, args.size, cpp_share = plan_cell(
            pilot,
            org=args.org,
            foreign_source=args.foreign_source,
            cells=args.cells,
            metric=args.metric,
            placebo=args.placebo,
            projected=projection[args.planned_from]["projected_changes"] * (ratio or 1.0),
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error
    k_source = f"{args.pilot}: sizing.runs" if args.runs is None else "--runs"
    args.runs = sized if args.runs is None else args.runs
    hypothesis, foreign_source = cell_of(pilot)
    test_read = None
    if args.test_read is not None:
        try:
            test_read = read_for_spread(
                json.loads(args.test_read.read_text()), pilot, args, runs_given=k_source == "--runs"
            )
        except ValueError as error:
            raise SystemExit(f"{args.test_read}: {error}") from error
        # The read's own K and size, and its null alone: no detectable effect is searched here.
        # The rule calibrates on a miss, so the second null half is always drawn; a null that
        # holds is recorded uncalibrated (below).
        k_source, args.runs, args.size = (
            f"{args.test_read}: runs",
            test_read["runs"],
            test_read["changes"],
        )
        args.null_only = True
        args.calibrate = True
    # A critical value is calibrated only where registered: H2's, at its registered K, and an H1
    # cell's on the co-primary score, should its null miss nominal at the cell's K (research
    # log, 2026-10-30); the whole score's H1 cells read their interval. H2 is simulated on s′ too,
    # at its K and calibrated as on s, to size s′ as H2's co-primary (research log, 2026-11-13).
    # At a test read's spread every cell is calibrated on a miss (the spread rule).
    if (
        args.calibrate
        and test_read is None
        and hypothesis == "H1"
        and args.metric != COPRIMARY_METRIC
    ):
        raise SystemExit("--calibrate is registered for H2 and H1's co-primary score alone")
    if args.calibrate and hypothesis == "H2" and args.runs != H2_RUNS:
        raise SystemExit(f"H2 is calibrated at its registered K = {H2_RUNS}, not {args.runs}")
    cell_power = {str(k): args.hypothesis_power ** (1 / k) for k in sorted(set(args.cells))}
    nulls = args.null_trials * (2 if args.calibrate else 1)
    if max(args.trials, nulls) > CALIBRATION_SEED_OFFSET:
        raise SystemExit(f"trial seeds would reach the calibration's at {CALIBRATION_SEED_OFFSET}")
    if args.partitions < 2 * K_MAX:
        raise SystemExit(f"--partitions {args.partitions}: two disjoint sets of {K_MAX} are drawn")
    if not K_MIN <= args.runs <= K_MAX:
        raise SystemExit(f"the pilot's K {args.runs} lies outside [{K_MIN}, {K_MAX}]")
    # The per-run spread the simulation is calibrated to, each point named for what it is; a test
    # read's run is calibrated to that read's spread alone, the pilot's points kept as its record.
    targets = spread_targets(pilot)
    points = targets if test_read is None else {TEST_SPREAD_TARGET: test_read["spread"]}
    if args.spread_target:
        if test_read is not None:
            raise SystemExit("--spread-target is the pilot's; a test read is simulated at its own")
        points = {label: targets[label] for label in SPREAD_TARGETS if label in args.spread_target}
    continuous = args.metric != "exact_match"
    if args.redraw is None:
        args.redraw = 0.0 if continuous else BINARY_REDRAW
    if continuous and args.redraw:
        raise SystemExit("--redraw is binary churn; a continuous metric takes --redraw 0")
    sesoi = metric_sesoi(args.metric)
    if sesoi is None:
        raise SystemExit(f"{args.metric} has no registered SESOI")
    # The pilot must be read on the metric simulated, against the same SESOI; a binary score's
    # placebo run is its pool, so it must be too.
    if pilot.get("metric", "exact_match") != args.metric:
        raise SystemExit(f"the pilot is scored on {pilot.get('metric', 'exact_match')}")
    if pilot.get("sesoi", sesoi) != sesoi:
        raise SystemExit(
            f"the pilot read against SESOI {pilot['sesoi']}, the registry says {sesoi}"
        )
    if not continuous:
        if args.placebo is None:
            raise SystemExit("exact match is simulated from a placebo run; no placebo was given")
        placebo = json.loads(args.placebo.read_text())
        if placebo.get("metric", "exact_match") != args.metric:
            raise SystemExit(f"the placebo is scored on {placebo.get('metric', 'exact_match')}")
    pool, partitions, tried, noise, shrink = pools(
        args.placebo,
        args.corpus,
        args.org,
        args.admissible,
        args.partitions,
        args.max_seed,
        args.metric,
        pilot,
        chain_of,
    )
    # The pilot's own levels (its Holm levels, or a replication member's fixed level), so the
    # simulation reads at the levels the reading does.
    levels = pilot["levels"]
    report: dict = {
        "cluster_unit": {
            "unit": unit,
            "file": None if args.chains is None else str(args.chains),
            "sha256": drawn,
            "planned_ratio": ratio,
        },
        "placebo": None if args.placebo is None else str(args.placebo),
        "org": args.org,
        "hypothesis": hypothesis,
        "foreign_source": foreign_source,
        "cpp_change_share": cpp_share,
        "inputs": {
            "runs": k_source,
            "levels": f"{args.pilot}: levels",
            "spread_targets": f"{args.pilot}: per_run and runs_left_out, chi-squared bounds",
            "calibration_changes": f"{args.pilot}: changes",
            "planned_changes": f"{args.projection}: {args.planned_from}.projected_changes, "
            "rounded down"
            + (
                ""
                if ratio is None
                else f", times the training window's {ratio:.4f} chains a change"
            )
            if hypothesis == "H1"
            else f"{args.projection}: test.projected_changes x cpp_change_share, rounded down",
            "size_floor": f"{args.admissible}: size_floor",
            "reference": f"{args.admissible}: reference",
        },
        "planned_changes": args.size,
        # Set where the development window's rate replaced a refused training rate:
        # `k_coverage.py` then takes no K without the grid at this size.
        "refused_changes": None if refused is None else int(refused["projected_changes"]),
        "pilot_changes": len(pool),
        "projects": len({p for _, p in pool}),
        "family_alpha": FAMILY_ALPHA,
        "hypothesis_power": args.hypothesis_power,
        "cell_power": cell_power,
        "metric": args.metric,
        "pool": "the pilot's runs, averaged per change" if continuous else "the placebo run",
        "change_by_run_noise": {"shared_by_change": noise[0], "per_example": noise[1]},
        "truth_shrinkage": shrink,
        "sesoi": sesoi,
        "xi": sesoi,
        "runs": args.runs,
        "null_only": args.null_only,
        # A test read's run records itself calibrated only where its null missed (below).
        "calibrated": args.calibrate,
        "levels": levels,
        "trials": args.trials,
        "null_trials": args.null_trials,
        "resamples": args.resamples,
        "redraw": args.redraw,
        "seed": args.seed,
        "steps": args.steps,
        "size_floor": admissible["size_floor"],
        "partitions_pooled": len(partitions),
        "partition_seeds_tried": tried,
        "spread_targets": targets,
        "points_simulated": list(points),
        "calibration_changes": pilot["changes"] if test_read is None else test_read["changes"],
        "test_read": test_read,
        "calibration_trials": args.calibration_trials,
        "by_target": {},
    }
    if test_read is not None:
        report["inputs"]["planned_changes"] = f"{args.test_read}: changes, the realised size"
        report["inputs"]["calibration_changes"] = f"{args.test_read}: changes"
    # The detectable effect as the registered sensitivity reads it: the realised difference per
    # half, averaged (`decomposition_sensitivity.py`), here over the halves of the first pooled
    # partition, which is the first admissible one.
    first = partitions[0]
    pilot_halves = [[c for c, p in pool if first[p] == side] for side in (0, 1)]
    with ProcessPoolExecutor(
        args.workers, initializer=_init, initargs=worker_args(partitions, args.metric, noise)
    ) as executor:
        for label, target in points.items():
            # Each point is calibrated at the size its spread was seen at.
            seen_at = pilot["changes"] if test_read is None else test_read["changes"]
            calibration = calibrate(executor, pool, args, target, seen_at)
            sigma_run = calibration["sigma_run"]
            print(
                f"{label}: spread {target:.4f} at {seen_at} changes -> sigma_run "
                f"{sigma_run:.4f} (realised {calibration['spread']:.4f})",
                flush=True,
            )
            # Calibrating reads twice the null studies: the first half sets the critical p, and
            # the second, independent of it, measures the calibrated test's rate.
            studies = _trials(
                executor,
                pool,
                args,
                0.0,
                sigma_run,
                levels,
                True,
                count=args.null_trials * (2 if args.calibrate else 1),
            )
            null, fresh = studies[: args.null_trials], studies[args.null_trials :]
            critical = {c: critical_p(null, c) for c in levels} if args.calibrate else None
            # At a test read's spread only a miss is calibrated (`partitions.null_reading`).
            if test_read is not None:
                critical = only_a_miss(null, levels, critical)
            entry: dict = {
                "calibration": calibration,
                "null_false_positive": {c: fmean(t["supported"][c] for t in null) for c in levels},
                "critical_p": critical,
                "null_false_positive_calibrated": None
                if critical is None
                else {c: fmean(supported(t, c, critical) for t in fresh) for c in levels},
                "null_reads_absent": {c: fmean(t["absent"][c] for t in null) for c in levels},
                "reproducibility_failure": fmean(t["disagree"] for t in null),
                "by_level": {},
            }
            if args.null_only:
                report["by_target"][label] = entry
                continue
            # One set of trials per lift reads every level, and the bisections for every level
            # and cell count share it: their midpoints coincide until their paths part.
            at_lift: dict[float, list[dict]] = {}
            for level in levels:
                entry["by_level"][level] = {"by_cells": {}}
                for cells, target_power in cell_power.items():
                    try:
                        high = detectable_lift(
                            lambda lift, cache=at_lift, sigma=sigma_run: _cached_trials(
                                cache, executor, pool, args, lift, sigma, levels
                            ),
                            level=level,
                            target_power=target_power,
                            critical=critical,
                            continuous=continuous,
                            steps=args.steps,
                        )
                    except ValueError as error:
                        raise SystemExit(f"{label} at {level}: {error}") from error
                    effect = realised_effect(
                        high, continuous=continuous, pilot_halves=pilot_halves, seed=args.seed
                    )
                    at = {
                        "cell_power": target_power,
                        "lift": high,
                        "minimum_detectable_effect": effect,
                        "null_reads_bounded": fmean(t["high"][level] < effect for t in null),
                    }
                    entry["by_level"][level]["by_cells"][cells] = at
                    print(
                        f"{label} (sigma_run {sigma_run:.4f}) at {level}, {cells} cell(s), power "
                        f"{target_power:.4f}: detects {effect:+.4f}; null FP "
                        f"{entry['null_false_positive'][level]:.3f}"
                        + (
                            ""
                            if critical is None
                            else f" (calibrated p < {critical[level]:.5f}: "
                            f"{entry['null_false_positive_calibrated'][level]:.5f})"
                        )
                        + ", bounded "
                        f"{at['null_reads_bounded']:.3f}; reproducibility failure "
                        f"{entry['reproducibility_failure']:.3f}",
                        flush=True,
                    )
            entry["lifts_simulated"] = len(at_lift)
            report["by_target"][label] = entry
    if test_read is not None:
        report["calibrated"] = any(
            e["critical_p"] is not None for e in report["by_target"].values()
        )
    report["provenance"] = provenance_header()
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
