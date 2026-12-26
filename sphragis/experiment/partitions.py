"""H1 over repeated partitions: the half-split contrast averaged over admissible partitions.

A run is one partition of an organization's projects (`assign(..., order_seed=s)`, admitted by
`split_criteria`) at its own training seed, scored own half against sibling half on every held-out
change. The estimand is the mean over partitions and seeds of the equally weighted half-split
contrast; the interval crosses runs and changes (`partitioned_crossed_draws`). The number of runs K
is fixed before the test window is read by the K coverage rule (`coverage_runs`): the larger
of the development-window pilot's K under Ritzwoller and Romano's sizing formula for
reproducible aggregation (`runs_needed`) and the smallest grid K whose simulated null holds at
nominal. Design of record:
`docs/superpowers/specs/2026-09-29-repeated-partitions-design.md`.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from statistics import NormalDist, stdev, variance
from typing import Any

from sphragis.experiment import length
from sphragis.experiment.across import bounded_p, one_sided_p
from sphragis.experiment.cells import (
    K_COVERAGE,
    POSITIVE_CONTROL_CONFIDENCE,
    REGISTERED_SPREAD_TARGET,
    SPREAD_TARGETS,
    Cell,
    by_level,
    cell_of,
    cluster_of,
    is_count,
    is_real,
    level_key,
    same_calibration,
)
from sphragis.experiment.decomposition import (
    H2_POPULATION,
    SESOI,
    Restricted,
    base_clusters,
    is_cpp,
    joint_reading,
    matched_clusters,
    project_clusters,
    read_intervals,
)
from sphragis.experiment.neutral import Check, source_root, source_windows
from sphragis.measure.stats import (
    MIN_CLUSTERS,
    change_totals,
    equal_halves,
    one_sided_alpha,
    partitioned_crossed_draws,
    percentile_interval,
    pooled_totals,
    shared_partitioned_draws,
)

# Two independent aggregations agree within XI with probability about 1 - BETA (Ritzwoller and
# Romano, arXiv:2311.14204). XI is the SESOI: a disagreement smaller than the smallest effect of
# interest changes no reading. BETA is their recommended default ("suitable for most
# applications", section 5).
XI = SESOI
BETA = 0.05
# K is sized on the one-sided 90% upper bound of the pilot's per-run spread: a pilot that
# understates the spread undersizes K with probability 0.10. A choice, registered with the rule.
SIZING_CONFIDENCE = 0.90
# Ritzwoller and Romano's least recommended burn-in (their section 5): below 10 runs the variance
# estimate is too noisy to size on.
K_MIN = 10
# A cost cap: a run took 1.44 GH200-hours on average over the 24 OpenStack pilot jobs (1.30 to
# 1.56, sacct; research log 2026-09-29), so 40 runs is about 58 GPU-hours an organization. The
# admissible list is this long.
K_MAX = 40
# The K coverage rule (research log 2026-10-09, committed before the grid ran): the reproducibility
# K sizes agreement between aggregations, not the interval's coverage, so K rises to the first of
# these at which a simulated null, at the 90% upper bound of the pilot's per-run spread, passes
# no more often than nominal at every Holm level, each rate over this many null studies.
K_GRID = (10, 12, 15, 20, 25, 30, 35, 40)
COVERAGE_NULL_TRIALS = 4_000
# A calibrated critical p is refused if its test reads above this many times alpha on null
# studies independent of those that set it: Bradley's (1978) liberal bound.
BRADLEY_LIBERAL = 1.5
# Every run scores the organization's deduplicated held-out examples. Only the per-half
# boilerplate stage can still remove one in one partition and not another; above this share of
# examples missing from any run, the runs are refused rather than read on a shrunken set. A
# choice: 1% is five of the pilot's 501 examples, and no real run has dropped one.
MAX_DROPPED_SHARE = 0.01

Results = Mapping[str, Sequence[Mapping[str, Any]]]
#: A run's contrast for one cell: one cluster list per evaluated half (`project_clusters` for H1).
Contrast = Callable[..., list[list[Any]]]


def h2_contrast(source: str) -> Contrast:
    """H2's confirmatory contrast in one run: each evaluated half's sibling adapter against the
    foreign arm matched to that sibling (`matched_clusters`), on the half's C++ examples
    (`H2_POPULATION`)."""

    def contrast(results: Results, *, org: str, seed: int | None, metric: str) -> list[list[Any]]:
        return matched_clusters(
            Restricted(results, is_cpp), org=org, source=source, seed=seed, metric=metric
        )

    return contrast


def h1_cpp_contrast(
    results: Results, *, org: str, seed: int | None, metric: str
) -> list[list[Any]]:
    """H1's contrast in one run on the C++ examples alone (`H2_POPULATION`): each half's own
    adapter against its sibling, where H2's matched contrast is read."""
    return project_clusters(Restricted(results, is_cpp), org=org, seed=seed, metric=metric)


def reproducibility(estimates: Sequence[float], *, xi: float = XI, beta: float = BETA) -> dict:
    """Whether the mean of these per-run estimates is (xi, beta)-reproducible.

    Ritzwoller and Romano's criterion: the plug-in variance of the mean, s^2 / K, at most
    0.5 * (xi / z_{1 - beta/2})^2. Reported beside a reading; it never decides K, since stopping
    when the runs happen to agree narrows the interval with them.
    """
    k = len(estimates)
    if k < 2:
        raise ValueError(f"reproducibility needs at least two runs, got {k}")
    v_hat = variance(estimates) / k
    cv = 0.5 * (xi / NormalDist().inv_cdf(1 - beta / 2)) ** 2
    return {"runs": k, "variance_of_mean": v_hat, "critical_value": cv, "holds": v_hat <= cv}


def _lower_gamma_regularized(a: float, x: float) -> float:
    """P(a, x), the regularized lower incomplete gamma function: series, else continued fraction."""
    if x <= 0:
        return 0.0
    log_front = a * math.log(x) - x - math.lgamma(a)
    if x < a + 1:
        term = total = 1.0 / a
        n = a
        while abs(term) > abs(total) * 1e-15:
            n += 1
            term *= x / n
            total += term
        return total * math.exp(log_front)
    b, c, d = x + 1 - a, 1e300, 1 / (x + 1 - a)
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = 1 / (an * d + b if abs(an * d + b) > 1e-300 else 1e-300)
        c = an / c + b if abs(an / c + b) > 1e-300 else 1e-300
        h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return 1 - math.exp(log_front) * h


def chi2_quantile(p: float, df: int) -> float:
    """The p quantile of the chi-squared distribution with df degrees of freedom, 0 < p < 1."""
    if not 0.0 < p < 1.0 or df < 1:
        raise ValueError(f"chi2_quantile needs 0 < p < 1 and df >= 1, got p={p}, df={df}")
    low, high = 0.0, max(1.0, df * 10.0)
    while _lower_gamma_regularized(df / 2, high / 2) < p:
        low, high = high, high * 2
    for _ in range(200):
        mid = (low + high) / 2
        if _lower_gamma_regularized(df / 2, mid / 2) < p:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def sd_bound(pilot: Sequence[float], confidence: float, *, upper: bool) -> float:
    """A one-sided `confidence` bound on the standard deviation of the pilot's per-run estimates.

    Chi-squared with n - 1 degrees of freedom: the upper bound divides by the 1 - confidence
    quantile, the lower by the confidence quantile.
    """
    n = len(pilot)
    if n < 2:
        raise ValueError(f"a bound needs at least two pilot runs, got {n}")
    q = chi2_quantile(1 - confidence if upper else confidence, n - 1)
    return stdev(pilot) * math.sqrt((n - 1) / q)


def spread_targets(pilot: Mapping[str, Any]) -> dict[str, float]:
    """The per-run spreads a partition simulation is calibrated to, from a development pilot.

    Each point is named for what it is; a test read checks its simulation's against the ones
    recomputed from the development pilot its K source was made from, so both rest on the same
    pilot.
    """
    estimates = list(pilot["per_run"]) + list(pilot["runs_left_out"])
    targets = {
        "pilot_lower_90": sd_bound(estimates, 0.90, upper=False),
        "pilot_estimate": stdev(estimates),
        "sizing_bound_90": pilot["sizing"]["sd_upper"],
        "pilot_upper_99": sd_bound(estimates, 0.99, upper=True),
    }
    return {name: targets[name] for name in SPREAD_TARGETS}


def runs_needed(
    pilot: Sequence[float],
    *,
    xi: float = XI,
    beta: float = BETA,
    confidence: float = SIZING_CONFIDENCE,
) -> dict:
    """K for an organization, from its development-window pilot's per-run estimates.

    Ritzwoller and Romano's sizing formula (their eq. 5.3), K = 2 v (z_{1 - beta/2} / xi)^2, with
    v the per-run variance taken at the upper `confidence` bound of the pilot's standard
    deviation (chi-squared, n - 1 degrees of freedom), clamped to [K_MIN, K_MAX].
    """
    n = len(pilot)
    if n < 2:
        raise ValueError(f"sizing needs at least two pilot runs, got {n}")
    s = stdev(pilot)
    upper = sd_bound(pilot, confidence, upper=True)
    z = NormalDist().inv_cdf(1 - beta / 2)
    raw = 2 * upper**2 * (z / xi) ** 2
    runs = min(K_MAX, max(K_MIN, math.ceil(raw)))
    # At a clamped K the (xi, beta) agreement the formula sizes for is not what K gives: above
    # K_MAX two draws agree less often, below K_MIN more.
    clamped = "max" if math.ceil(raw) > K_MAX else "min" if math.ceil(raw) < K_MIN else None
    return {
        "pilot_runs": n,
        "sd": s,
        "sd_upper": upper,
        "confidence": confidence,
        "formula": raw,
        "runs": runs,
        "clamped": clamped,
    }


def pilot_sizing(
    artifact: Mapping[str, Any],
    name: str,
    *,
    org: str,
    require_org: bool = False,
    cell: Cell = ("H1", None),
) -> int:
    """The K an organization's pilot sized: `sizing.runs` of a reading over all its runs.

    Every reading re-derives `sizing` from the runs it read, so a reading at a K taken from
    elsewhere (its `k_source` names that file) carries a `sizing` that is not the organization's
    K, and a test-window reading's would be sized on confirmatory data; both are refused, as is
    another organization's pilot. A pilot written before readings recorded their window and
    organization is a development-window reading; with `require_org` (a test-window read) it must
    name its organization, so it is regenerated first. A K coverage artifact (`k_coverage.py`)
    carries the K the coverage rule took from that pilot. Either sizes only the `cell` it was made
    for, H1's or H2's against a foreign source (item 6 of the H2 plan: H2's K is its own).
    """
    made_for = cell_of(artifact)
    if made_for != tuple(cell):
        raise ValueError(f"{name} sizes the cell {made_for}, not {tuple(cell)}")
    # K is not sized on runs that may count an example too long for the model.
    length.count(artifact, where=name, accept=(length.UNSTATED,))
    if artifact.get("kind") == K_COVERAGE:
        if "org" not in artifact:
            raise ValueError(f"{name} does not name its organization")
        if artifact["org"] != org:
            raise ValueError(f"{name} is {artifact.get('org')!r}'s K, not {org}'s")
        if not is_count(artifact.get("runs")):
            raise ValueError(f"{name}: no runs to read K from, got {artifact.get('runs')!r}")
        return artifact["runs"]
    if require_org and "org" not in artifact:
        raise ValueError(f"{name} does not name its organization; rerun it to size a test read")
    source = artifact.get("k_source", "all runs")
    if source != "all runs":
        raise ValueError(f"{name} read its K from {source!r}; K comes from the pilot itself")
    if artifact.get("window", "development") != "development":
        raise ValueError(f"{name} read the {artifact['window']} window; K comes from the pilot")
    if artifact.get("org", org) != org:
        raise ValueError(f"{name} is {artifact['org']}'s pilot, not {org}'s")
    # A check on a subset of the rows (`partition_pilot.py --lexer-sure`) sizes nothing: its
    # spread is of other examples than the runs a simulation pools.
    if artifact.get("lexer_sure"):
        raise ValueError(
            f"{name} reads the pilot without lexer-unsure rows; K comes from the pilot"
        )
    runs = artifact.get("sizing", {}).get("runs")
    if not is_count(runs):
        raise ValueError(f"{name}: no sizing.runs to read K from, got {runs!r}")
    return runs


def coverage_runs(
    pilot: Mapping[str, Any],
    grid: Sequence[tuple[str, Mapping[str, Any]]],
    *,
    org: str,
    name: str,
) -> dict[str, Any]:
    """K under the coverage rule: the larger of the pilot's K and the first grid K whose null holds.

    `grid` pairs each simulation's file with its artifact, at most one per K in `K_GRID` and every
    K up to the first that holds, each of `org` on the pilot's metric, calibrated on this pilot,
    at one projected size, in the pilot's cluster unit, and with `COVERAGE_NULL_TRIALS` null
    studies; anything else is refused, as is a grid in which no K holds. The null's rates are read
    at `REGISTERED_SPREAD_TARGET` and each pilot level.
    """
    # The pilot sizes its own cell; the grid's points must be made for that cell too (below).
    cell = cell_of(pilot)
    unit, chains = cluster_of(pilot)
    reproducibility = pilot_sizing(pilot, name, org=org, require_org=True, cell=cell)
    targets = spread_targets(pilot)
    metric = pilot.get("metric", "exact_match")
    levels = [level_key(c) for c in pilot["levels"]]
    nominal = {c: one_sided_alpha(c) for c in levels}
    rates: dict[int, dict[float, float]] = {}
    files: dict[int, str] = {}
    sizes = set()
    for file, simulation in grid:
        k = simulation.get("runs")
        if simulation.get("org") != org:
            raise ValueError(f"{file} simulates {simulation.get('org')}, not {org}")
        if simulation.get("metric", "exact_match") != metric:
            raise ValueError(
                f"{file} is on {simulation.get('metric', 'exact_match')}, not {metric}"
            )
        # An H2 cell's K is its own (item 6 of the H2 plan), so H1's grid never sizes it.
        if cell_of(simulation) != cell:
            raise ValueError(f"{file} simulates {cell_of(simulation)}, not the pilot's {cell}")
        drawn_by, drawn_from = cluster_of(simulation)
        if drawn_by != unit:
            raise ValueError(f"{file} was simulated by {drawn_by}, the pilot by {unit}")
        if drawn_from != chains:
            raise ValueError(f"{file} drew chains from another chains file than the pilot")
        if not same_calibration(simulation.get("spread_targets"), targets):
            raise ValueError(f"{file} was calibrated on another pilot than {name}")
        if simulation.get("null_trials") != COVERAGE_NULL_TRIALS:
            raise ValueError(
                f"{file}: {simulation.get('null_trials')} null studies, not {COVERAGE_NULL_TRIALS}"
            )
        if k not in K_GRID or k in rates:
            raise ValueError(f"{file}: K = {k!r} is not a grid point not already read")
        sizes.add(simulation.get("planned_changes"))
        read = by_level(simulation["by_target"][REGISTERED_SPREAD_TARGET]["null_false_positive"])
        if set(read) != set(levels):
            raise ValueError(f"{file}: null rates at {sorted(read)}, the pilot reads {levels}")
        rates[k], files[k] = read, file
    if len(sizes) > 1:
        raise ValueError(
            f"the grid was simulated at different projected sizes: {sorted(sizes, key=str)}"
        )
    # The first K that holds, read in order; every K below it must have been simulated, since
    # the rule takes the smallest, and those above it decide nothing.
    holds = {k: all(read[c] <= nominal[c] for c in levels) for k, read in rates.items()}
    coverage = None
    for k in K_GRID:
        if k not in rates:
            raise ValueError(f"the grid has no simulation at K = {k}, below any K that holds")
        if holds[k]:
            coverage = k
            break
    if coverage is None:
        raise ValueError(f"no K in {K_GRID} holds the null at nominal {nominal}")
    return {
        "reproducibility_runs": reproducibility,
        "coverage_runs": coverage,
        "runs": max(reproducibility, coverage),
        "nominal": {str(c): a for c, a in nominal.items()},
        "grid": [
            {
                "runs": k,
                "file": files[k],
                "null_false_positive": {str(c): r for c, r in rates[k].items()},
                "within_nominal": holds[k],
            }
            for k in sorted(rates)
        ],
        "spread_targets": targets,
    }


def null_reading(
    entry: Mapping[str, Any],
    levels: Sequence[float],
    *,
    calibrated: bool,
    file: str,
    at: str,
) -> tuple[
    dict[float, float],
    bool,
    dict[float, float] | None,
    dict[float, float] | None,
    dict[float, str],
]:
    """What a simulated null at one spread point says: its rates by level, whether they hold
    nominal at every level, the critical p calibrated where they do not, the calibrated test's rate
    on the second, independent null half, and why the calibration is refused at each level where it
    is: that rate above Bradley's (1978) liberal bound, 1.5 alpha, so it did not carry over, or a
    critical p of zero, which no p falls below.

    Only a miss is calibrated, so a simulation that holds nominal and was calibrated, or misses
    and was not, is refused.
    """
    nominal = {level_key(c): one_sided_alpha(c) for c in levels}
    read = by_level(entry["null_false_positive"])
    bad = [(c, v) for c, v in read.items() if not (is_real(v) and 0.0 <= v <= 1.0)]
    if bad:
        raise ValueError(f"{file}: null rate {bad[0][1]!r} at {bad[0][0]} is not in [0, 1]")
    if set(read) != set(nominal):
        raise ValueError(f"{file}: null rates at {sorted(read)}, the read is at {sorted(nominal)}")
    within = all(read[c] <= nominal[c] for c in nominal)
    if within == calibrated:
        raise ValueError(
            f"{file}: the null {'holds' if within else 'misses'} nominal at {at}, and the "
            f"simulation is {'' if calibrated else 'not '}calibrated; only a miss is calibrated"
        )
    if not calibrated:
        return read, within, None, None, {}
    critical = by_level(entry["critical_p"])
    measured = by_level(entry["null_false_positive_calibrated"])
    bad = [
        (name, c, v)
        for name, values in (("critical p", critical), ("calibrated rate", measured))
        for c, v in values.items()
        if not (is_real(v) and 0.0 <= v <= 1.0)
    ]
    if bad:
        raise ValueError(f"{file}: {bad[0][0]} {bad[0][2]!r} at {bad[0][1]} is not in [0, 1]")
    if set(critical) != set(nominal):
        raise ValueError(
            f"{file}: critical p at {sorted(critical)}, the read is at {sorted(nominal)}"
        )
    if set(measured) != set(nominal):
        raise ValueError(f"{file}: calibrated rates at {sorted(measured)}, not {sorted(nominal)}")
    # A critical p of zero: the null's p resolves no alpha-quantile at its resamples.
    refused = {}
    for c in nominal:
        if not critical[c] > 0.0:
            refused[c] = "its critical p is zero, which no p falls below"
        elif measured[c] > BRADLEY_LIBERAL * nominal[c]:
            refused[c] = (
                f"its calibrated test reads {measured[c]} on the second null half, above "
                f"Bradley's {BRADLEY_LIBERAL} alpha"
            )
    return read, within, critical, measured, refused


def registered_coverage(
    pilot: Mapping[str, Any],
    simulation: Mapping[str, Any],
    *,
    org: str,
    name: str,
    file: str,
    runs: int,
) -> dict[str, Any]:
    """The coverage rule's reading at a K the registration fixes rather than the grid finds.

    H2's K is the grid's cap and the co-primary score is read at its cell's K (research log,
    2026-10-30, 2026-11-13), so no search is run: `simulation`, of `org` on the pilot's metric
    and cell, calibrated on this pilot, in its cluster unit, with `COVERAGE_NULL_TRIALS` null
    studies, at `runs`, says whether the null holds there. Where it does not, the simulation must
    have calibrated its critical p (`partition_sensitivity.py --calibrate`), which the reading
    carries; where it does, it must not have, since only a miss is calibrated.
    """
    cell = cell_of(pilot)
    unit, chains = cluster_of(pilot)
    targets = spread_targets(pilot)
    metric = pilot.get("metric", "exact_match")
    levels = [level_key(c) for c in pilot["levels"]]
    nominal = {c: one_sided_alpha(c) for c in levels}
    checks = (
        (simulation.get("org") == org, f"simulates {simulation.get('org')}, not {org}"),
        (simulation.get("metric", "exact_match") == metric, f"is not on {metric}"),
        (cell_of(simulation) == cell, f"simulates {cell_of(simulation)}, not {cell}"),
        (cluster_of(simulation) == (unit, chains), "was not drawn as the pilot was"),
        (
            same_calibration(simulation.get("spread_targets"), targets),
            f"was calibrated on another pilot than {name}",
        ),
        (
            simulation.get("null_trials") == COVERAGE_NULL_TRIALS,
            f"has {simulation.get('null_trials')} null studies, not {COVERAGE_NULL_TRIALS}",
        ),
        (simulation.get("runs") == runs, f"is at K = {simulation.get('runs')!r}, not {runs}"),
    )
    for holds, reason in checks:
        if not holds:
            raise ValueError(f"{file} {reason}")
    entry = simulation["by_target"][REGISTERED_SPREAD_TARGET]
    read, within, critical, measured, refused = null_reading(
        entry,
        levels,
        calibrated=bool(simulation.get("calibrated")),
        file=file,
        at=f"K = {runs}",
    )
    if refused:
        raise ValueError(
            f"{file}: the calibration is refused: "
            + "; ".join(f"at {c}, {why}" for c, why in refused.items())
        )
    calibrated = critical is not None
    return {
        "reproducibility_runs": None,
        "coverage_runs": None,
        "registered_runs": runs,
        "runs": runs,
        "nominal": {str(c): a for c, a in nominal.items()},
        "grid": [
            {
                "runs": runs,
                "file": file,
                "null_false_positive": {str(c): r for c, r in read.items()},
                "within_nominal": within,
            }
        ],
        "calibrated": calibrated,
        "critical_p": None if critical is None else {str(c): v for c, v in critical.items()},
        "null_false_positive_calibrated": None
        if measured is None
        else {str(c): v for c, v in measured.items()},
        "spread_targets": targets,
    }


#: The spread point a test read's own per-run spread is simulated at (Stage 1 report, Execution
#: step 1 and "Measured calibration of the interval"): named apart from the development pilot's
#: points, which the simulation keeps, so its calibration is checked against the read's K.
TEST_SPREAD_TARGET = "run_spread"


def run_spread(report: Mapping[str, Any]) -> float:
    """A test read's per-run spread: the standard deviation of its K runs' estimates, the
    quantity the sizing bound bounds (`spread_targets`)."""
    per_run = report.get("per_run")
    if not isinstance(per_run, list) or len(per_run) < 2 or not all(map(is_real, per_run)):
        raise ValueError(f"a per-run spread needs at least two finite runs, got {per_run!r}")
    return stdev(per_run)


def spread_reading(
    report: Mapping[str, Any], simulation: Mapping[str, Any] | None, *, name: str
) -> dict[str, Any]:
    """The spread rule for one test-window cell (Stage 1 report, "Measured calibration of the
    interval": a cell whose per-run test spread exceeds its bound is simulated at that spread and
    calibrated if over nominal, exploratory if refused).

    Within the sizing bound its K was read at (`REGISTERED_SPREAD_TARGET` of the read's K source),
    nothing changes and no simulation is read. Above it, `simulation` must be the cell's own null
    at the read's spread (`partition_sensitivity.py --test-read`): `org`'s cell on the read's
    metric and cluster unit, calibrated on the pilot its K came from, at the read's K and realised
    size, with `COVERAGE_NULL_TRIALS` null studies. A null that holds nominal there changes
    nothing; one that misses carries the critical p calibrated on it, which the read then applies,
    and the levels at which that calibration is refused, with why: its rate on the second null half
    above Bradley's 1.5 alpha, or a critical p of zero (`null_reading`). A cell read at a refused
    level is exploratory.
    """
    spread = run_spread(report)
    try:
        bound = report["k_from"]["spread_targets"][REGISTERED_SPREAD_TARGET]
    except (KeyError, TypeError) as error:
        raise ValueError(f"{name}: its K records no sizing bound ({error})") from error
    out: dict[str, Any] = {"spread": spread, "bound": bound, "above": spread > bound}
    if not out["above"]:
        if simulation is not None:
            raise ValueError(f"{name}: spread {spread:.5f} is within its bound; nothing to read")
        return out | {"file": None, "critical_p": None, "refused_at": [], "refused_why": {}}
    if simulation is None:
        raise ValueError(
            f"{name}: per-run spread {spread:.5f} above its sizing bound {bound:.5f}, with no "
            "simulation at that spread"
        )
    file = str(simulation.get("file", name))
    recorded = simulation.get("test_read") or {}
    checks = (
        (simulation.get("org") == report.get("org"), f"simulates {simulation.get('org')}"),
        (
            simulation.get("metric", "exact_match") == report.get("metric", "exact_match"),
            f"is on {simulation.get('metric', 'exact_match')}",
        ),
        (cell_of(simulation) == cell_of(report), f"simulates {cell_of(simulation)}"),
        (cluster_of(simulation) == cluster_of(report), "was not drawn as the read was"),
        (
            same_calibration(simulation.get("spread_targets"), report["k_from"]["spread_targets"]),
            "was calibrated on another pilot than the read's K",
        ),
        (
            simulation.get("null_trials") == COVERAGE_NULL_TRIALS,
            f"has {simulation.get('null_trials')} null studies, not {COVERAGE_NULL_TRIALS}",
        ),
        (simulation.get("runs") == report.get("runs"), f"is at K = {simulation.get('runs')!r}"),
        (
            simulation.get("planned_changes") == report.get("changes"),
            f"is at {simulation.get('planned_changes')!r} changes, the read at "
            f"{report.get('changes')!r}",
        ),
        (
            is_real(recorded.get("spread")) and math.isclose(recorded["spread"], spread),
            f"was simulated at spread {recorded.get('spread')!r}, the read's is {spread}",
        ),
        (TEST_SPREAD_TARGET in (simulation.get("by_target") or {}), "has no test-spread point"),
    )
    for holds, reason in checks:
        if not holds:
            raise ValueError(f"{name}: the spread simulation {file} {reason}")
    entry = simulation["by_target"][TEST_SPREAD_TARGET]
    target: Any = (entry.get("calibration") or {}).get("target")
    if not (is_real(target) and math.isclose(target, spread)):
        raise ValueError(f"{name}: {file} calibrated its run shift to another spread")
    read, within, critical, measured, refused = null_reading(
        entry,
        report["levels"],
        calibrated=bool(simulation.get("calibrated")),
        file=file,
        at="the test spread",
    )
    return out | {
        "file": file,
        "null_false_positive": read,
        "within_nominal": within,
        "critical_p": critical,
        "null_false_positive_calibrated": measured,
        # The levels where the calibration is refused, with why: read at any of them, the cell
        # is exploratory (`decomposition._mark_exploratory`).
        "refused_at": sorted(refused),
        "refused_why": {str(c): why for c, why in refused.items()},
    }


def partition_run_windows(
    run: Mapping[str, Any], *, position: int, admissible: Sequence[int], train_size: int
) -> set[str]:
    """The windows of the `position`-th partition run (from 1), refused unless it is that run.

    A run must not have halted, must be trained at the list's `train_size` with training seed
    `position`, and must have been built from the `position`-th admissible partition, read from
    each half's corpus root, `corpus-partition-<org>-p<seed>[-<tags>]`.
    """
    if "halted" in run:
        raise ValueError(f"halted at {run['halted']}; the apparatus failed, not read")
    sources = [c["source"] for c in run["corpora"].values()]
    names = {str(source_root(source)) for source in sources}
    # A planted run is check 5's, read through --planted; its rewritten references are not H1's.
    if any(re.search(r"-plant[a-z]*[0-9.]", name.rsplit("/", 1)[-1]) for name in names):
        raise ValueError(f"run {position} is a planted run, which check 5 reads, not H1")
    roots = {re.search(r"/corpus-partition-[^/]*?-p(\d+)(?:-[^/]*)?$", name) for name in names}
    found = {int(root.group(1)) if root else None for root in roots}
    partition = found.pop() if len(found) == 1 else None
    if run.get("train_size") != train_size:
        raise ValueError(f"trained at {run.get('train_size')}, not the list's {train_size}")
    if run["seeds"] != [position]:
        raise ValueError(f"run {position} must use training seed {position}, has {run['seeds']}")
    if partition != admissible[position - 1]:
        raise ValueError(
            f"run {position} must use admissible partition {admissible[position - 1]}, "
            f"built from {', '.join(sources)}"
        )
    # Every half's source, so a run with one half on the test window is a test-window read.
    return {source_windows(source) for source in sources}


def eval_ids(results: Results, condition: str) -> set[str]:
    """Every example a run's arms of `condition` scored: its two halves' windows together."""
    ids = {
        row["id"]
        for arm, rows in results.items()
        if arm.startswith(f"{condition}:")
        for row in rows
    }
    if not ids:
        raise ValueError(f"a run with no {condition} arms")
    return ids


def on_common_examples(
    runs: Sequence[Results], *, condition: str
) -> tuple[list[dict[str, list[Any]]], dict[str, int]]:
    """Every run's arms cut to the examples every run's `condition` arms scored.

    Refuses runs that lose more than `MAX_DROPPED_SHARE` of their examples that way.
    """
    per_run = [eval_ids(results, condition) for results in runs]
    union = set().union(*per_run)
    common = set.intersection(*per_run)
    dropped = len(union) - len(common)
    if union and dropped / len(union) > MAX_DROPPED_SHARE:
        raise ValueError(
            f"{dropped} of {len(union)} examples are missing from some run, above the "
            f"{MAX_DROPPED_SHARE:.0%} the design allows; the runs were not built from one "
            "deduplicated organization"
        )
    cut = [
        {arm: [row for row in rows if row["id"] in common] for arm, rows in results.items()}
        for results in runs
    ]
    return cut, {"examples": len(common), "dropped": dropped}


def common_runs(
    runs: Sequence[tuple[Results, int]],
    *,
    org: str,
    metric: str = "exact_match",
    contrast: Contrast = project_clusters,
) -> tuple[list[list[list[Any]]], dict[str, int]]:
    """Each run's clusters under `contrast` (own against sibling, for H1) on the examples every
    run scored."""
    cut, examples = on_common_examples([results for results, _ in runs], condition="adapter")
    clusters = [
        contrast(results, org=org, seed=seed, metric=metric)
        for results, (_, seed) in zip(cut, runs, strict=True)
    ]
    return clusters, examples


def h1_over_partitions(
    runs: Sequence[tuple[Results, int]],
    *,
    org: str,
    runs_fixed: int,
    levels: Sequence[float],
    bounds: Mapping[float, float] | None,
    bootstrap_seed: int,
    resamples: int = 10_000,
    metric: str = "exact_match",
    sesoi: float = SESOI,
    contrast: Contrast = project_clusters,
    critical: Mapping[float, float] | None = None,
    change_averaged: bool = True,
) -> dict[str, Any]:
    """One organization's H1 cell over its first `runs_fixed` partition runs, in admissible order;
    with `contrast`, another cell read the same way (`h2_contrast`).

    `sesoi` is the metric's own: the readings and the reproducibility margin compare against it.
    `critical`, the critical p its K source calibrated, tightens its verdicts (`read_intervals`).

    Runs computed past K are reported, each on its own examples, and never enter the cell: not
    its estimate, not its interval, not the set of examples it is read on.

    With `change_averaged`, the change-averaged estimate is reported outside the verdict, each
    change counted once inside its resampled cluster, on the cell's own draws (Stage 1 report,
    "Estimand").
    """
    if runs_fixed < 2:
        raise ValueError(f"a cell needs at least two runs, got runs_fixed={runs_fixed}")
    if resamples < 2:
        raise ValueError(f"a cell needs at least two bootstrap draws, got resamples={resamples}")
    if len(runs) < runs_fixed:
        raise ValueError(f"{len(runs)} runs computed, fewer than the {runs_fixed} fixed")
    k = runs_fixed
    clusters, examples = common_runs(runs[:k], org=org, metric=metric, contrast=contrast)
    per_run = [equal_halves(run) for run in clusters]
    past = [common_runs([run], org=org, metric=metric, contrast=contrast)[0][0] for run in runs[k:]]
    # Held to the floor the cell's own runs meet: a near-empty half would halve a run's contrast.
    if any(len(half) < MIN_CLUSTERS for run in past for half in run):
        raise ValueError(f"a run past K has a half with fewer than {MIN_CLUSTERS} changes")
    left_out = [equal_halves(run) for run in past]
    statistics = {"pooled": (clusters, pooled_totals)}
    if change_averaged:
        statistics["change_averaged"] = (clusters, change_totals)
    estimates, every = shared_partitioned_draws(
        statistics, seed=bootstrap_seed, resamples=resamples
    )
    estimate, draws = estimates["pooled"], every["pooled"]
    intervals = {c: percentile_interval(draws, c) for c in levels}
    registered = by_level(bounds) if bounds else {}
    p_above, p_below = one_sided_p(draws), bounded_p(draws, sesoi)
    return {
        "org": org,
        "bootstrap_seed": bootstrap_seed,
        "estimate": estimate,
        "per_run": per_run,
        "runs": k,
        "changes": sum(len(half) for half in clusters[0]),
        "reproducibility": reproducibility(per_run, xi=sesoi),
        "runs_computed": len(runs),
        "runs_left_out": left_out,
        **read_intervals(
            intervals,
            registered,
            sesoi=sesoi,
            p=p_above,
            critical=None if critical is None else by_level(critical),
            p_bounded=p_below,
        ),
        # The inputs of the readings across organizations, beside the pass rule.
        "p_one_sided": p_above,
        # The bounded test's p against the SESOI, which a calibrated critical p also reads.
        "p_bounded": p_below,
        "bootstrap_se": stdev(draws),
        "resamples": resamples,
        # The bounds the verdicts were read under, so a gate can check them against its own.
        "bounds": {c: registered.get(level_key(c)) for c in levels},
        **examples,
        # The examples the cell's contrast reads in its first run: all of them for H1, the C++
        # ones for H2 (`h2_contrast`).
        "cell_examples": sum(len(c.treatment) for half in clusters[0] for c in half),
        # Reported outside the gate, binding nothing.
        "change_averaged": (
            {
                "estimate": estimates["change_averaged"],
                "intervals": {
                    c: dict(
                        zip(
                            ("low", "high"),
                            percentile_interval(every["change_averaged"], c),
                            strict=True,
                        )
                    )
                    for c in levels
                },
                "p_one_sided": one_sided_p(every["change_averaged"]),
            }
            if change_averaged
            else None
        ),
    }


def positive_control_crossed(
    runs: Sequence[tuple[Results, int]],
    *,
    org: str,
    runs_fixed: int,
    bootstrap_seed: int,
    resamples: int,
    metric: str,
) -> Check:
    """Outcome-neutral check 2 as registered: each half's own adapter against the base model on
    that half, over the cell's first `runs_fixed` runs, read on the crossed interval (runs by
    clusters, as the cell is) at `POSITIVE_CONTROL_CONFIDENCE`; it passes when the lower bound
    is above zero. Read before every test read's cell (a development read's where its runs carry
    the score), over that read's runs, on the registered score,
    it withdraws the organization when it fails (`neutral.WITHDRAWING_CHECKS`), so Qt's H2 read
    over its K runs can withdraw Qt on its own; each run's own check 2 is reported beside it."""
    if runs_fixed < 2 or len(runs) < runs_fixed:
        raise ValueError(f"check 2 reads {runs_fixed} runs of the {len(runs)} computed")
    clusters, examples = common_runs(
        runs[:runs_fixed], org=org, metric=metric, contrast=base_clusters
    )
    estimate, draws = partitioned_crossed_draws(clusters, seed=bootstrap_seed, resamples=resamples)
    low, high = percentile_interval(draws, POSITIVE_CONTROL_CONFIDENCE)
    return Check(
        f"positive_control_crossed:{org}",
        low > 0.0,
        {
            "estimate": estimate,
            "low": low,
            "high": high,
            "confidence": POSITIVE_CONTROL_CONFIDENCE,
            "runs": runs_fixed,
            "metric": metric,
            "examples": examples["examples"],
        },
    )


def joint_over_partitions(
    runs: Sequence[tuple[Results, int]],
    *,
    org: str,
    source: str,
    runs_fixed: int,
    bootstrap_seed: int,
    resamples: int,
    metric: str,
) -> dict[str, Any]:
    """H1 and H2 read jointly over H2's first `runs_fixed` runs, on its C++ examples and the same
    draws: the share of draws above zero for each, the share in each sign quadrant, and their
    sum, own adapter against the matched foreign arm, with its 95% interval
    (`decomposition.joint_reading`; Stage 1 report, "Verdicts and Readings"). Binds no verdict."""
    if runs_fixed < 2 or len(runs) < runs_fixed:
        raise ValueError(f"the joint reading reads {runs_fixed} runs of the {len(runs)} computed")
    h1, examples = common_runs(runs[:runs_fixed], org=org, metric=metric, contrast=h1_cpp_contrast)
    h2, _ = common_runs(runs[:runs_fixed], org=org, metric=metric, contrast=h2_contrast(source))
    drawn = shared_partitioned_draws(
        {"H1": (h1, pooled_totals), "H2": (h2, pooled_totals)},
        seed=bootstrap_seed,
        resamples=resamples,
    )
    return {
        **joint_reading(drawn, foreign=source, role="confirmatory", population=H2_POPULATION),
        "runs": runs_fixed,
        "metric": metric,
        "examples": sum(len(c.treatment) for half in h1[0] for c in half),
        "dropped": examples["dropped"],
    }
