"""What makes an H1 cell readable: its level keys, its numbers, its draws, its test-window read.

Shared by the confirmatory gates (`decomposition.py`), the readings beside them (`across.py`) and
`scripts/partition_pilot.py`, so each checks a cell by the same rules. Standard library only.
"""

from __future__ import annotations

import math
import numbers
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sphragis.experiment import length
from sphragis.measure.stats import one_sided_alpha

# Below this the percentile ranks of neighbouring Holm levels can coincide.
MIN_RESAMPLES = 1_000
# A test-window read uses these and no others, so its interval cannot be redrawn until it
# clears zero (registered-decisions.md, "Reading the test window").
TEST_RESAMPLES = 10_000
TEST_BOOTSTRAP_SEED = 7
# The points on a development pilot's per-run spread a partition simulation is calibrated to
# (`partitions.spread_targets`), and the one a test-window read's bound is taken at: the 90% upper
# bound of the pilot's per-run spread ("Stated power", registered-decisions.md).
SPREAD_TARGETS = ("pilot_lower_90", "pilot_estimate", "sizing_bound_90", "pilot_upper_99")
REGISTERED_SPREAD_TARGET = "sizing_bound_90"
# The score H1 and H2 are read on: the reference's mean log-probability per token, a strictly
# proper score that sees a convention learned at a minority rate (research log 2026-10-09).
REGISTERED_METRIC = "logprob_per_token"
#: The registered adapter rank, and the rank the grid is rerun at as a supplementary reading that
#: cannot change a verdict (Stage 1 report, "Rank 256"): a cell inconclusive at 32 and supported
#: at 256 is capacity-limited; one bounded at 32 counts against a learnable house style only if
#: bounded at 256 too (`decomposition.rank_reading`).
REGISTERED_RANK = 32
RERUN_RANK = 256
#: Outcome-neutral check 2's interval (Stage 1 report): its lower bound must be above zero.
POSITIVE_CONTROL_CONFIDENCE = 0.95
#: Outcome-neutral check 5 as registered (2026-11-16, issue #277): one development run with each
#: half's own code-level convention (`planted.PLANT_CONVENTIONS["code"]`) in every refinement it
#: can change, the dose δ's exchange rate was read at (research log, 2026-10-16). On Python rows it
#: is the plant δ's rate was read on, so there the plant that shows the contrast detects a
#: convention is the one that sets δ; on C++, Java and C# rows keyword spacing stands in.
PLANT_CONVENTION = "code"
PLANT_FRACTION = 1.0
#: Each organization's check 5, registered by its ten runs under item 4's rule (research log,
#: 2026-11-16 and 2026-11-17). The code plant met it on OpenStack and Wikimedia and failed it on Qt
#: (9 of 10), whose style already writes half a's C++ spacing; Qt keeps each half's own end-of-line
#: marker in half its refinements, an easy artificial convention, whose runs (2026-10-18) meet the
#: same rule (fixed 2026-09-30, registered 2026-10-01). .NET takes the marker by `PLANT_ORDER`: the
#: code plant failed there (6 of 10, 2026-12-25) and the marker met the rule (10 of 10, 2026-12-26).
#: Apache takes the code plant, which met it at once (10 of 10, 2026-12-26).
#: An organization not read under the rule has no registered plant.
PLANT_BY_ORG: dict[str, tuple[str, float]] = {
    "openstack": (PLANT_CONVENTION, PLANT_FRACTION),
    "wikimedia": (PLANT_CONVENTION, PLANT_FRACTION),
    "qt": ("marker", 0.5),
    "apache": (PLANT_CONVENTION, PLANT_FRACTION),
    "dotnet": ("marker", 0.5),
}

#: The order an organization not yet read takes its check 5 in, fixed before any of its runs
#: (research log, 2026-11-17): δ's plant if its ten runs meet item 4's rule, else the end-of-line
#: marker at 0.5 if its ten runs meet it, else the organization is withdrawn. Qt's decision took
#: this order, after both its plants had been read.
PLANT_ORDER: tuple[tuple[str, float], ...] = ((PLANT_CONVENTION, PLANT_FRACTION), ("marker", 0.5))


def registered_plant(org: str) -> tuple[str, float]:
    """The convention and fraction check 5 is registered at for `org`.

    Item 4 registers a plant for an organization only on its own ten runs, so one whose runs were
    never read has none, and its check 5 is refused rather than read on another's plant.
    """
    if org not in PLANT_BY_ORG:
        raise ValueError(
            f"{org}: no plant is registered as its check 5; read its ten runs under item 4 in "
            f"the order {PLANT_ORDER} (planted_check.py --convention --fraction) and record the "
            "plant that meets it, or withdraw the organization (planted_withdrawal.py)"
        )
    return PLANT_BY_ORG[org]


# The kind a K coverage artifact records (`k_coverage.py`): the only K source a test read takes,
# since the coverage rule, not the pilot's reproducibility K alone, fixes K (research log
# 2026-10-09).
K_COVERAGE = "k_coverage"
#: A registered read's `k_rule` where its K source must be the coverage rule read at the read's own
#: K (`k_coverage.py --registered-runs`, `partitions.registered_coverage`), so its null, and any
#: critical p, were simulated at that K on the cell's own score: H2's cells at `H2_RUNS`, each
#: co-primary cell at its s cell's K. An H1 cell on s takes its K from the coverage rule's grid,
#: and `k_coverage.py` refuses `--registered-runs` for it.
K_RULE_REGISTERED = "registered"

# The chains every chain artifact made before artifacts recorded them was drawn from, by file, as
# `chains.chains_sha256` of the file now committed (#190): the pilots were read before #190's
# last rebuild and the simulations after it, and both versions give these digests. Only an
# artifact generated by `CHAINS_PINNED_UNTIL`, the last such artifact's time, resolves here.
CHAINS_SHA256_BEFORE_RECORDED = {
    "datasets/results/relation-chains-openstack.json": (
        "de4e4adbe6d1ae988d7fdd2b72fffba39c1a7d85a0bcbea38e5e182b28eafbd2"
    ),
    "datasets/results/relation-chains-qt.json": (
        "c70927f47979fe748cc80b1cc35cece7a6c997238e199f529f196a43fa2a9296"
    ),
    "datasets/results/relation-chains-wikimedia.json": (
        "39178eb8ea8d9887cb7af7918430937012e80c9e2464cee870ed6cd94224a5be"
    ),
}
CHAINS_PINNED_UNTIL = datetime.fromisoformat("2026-10-22T21:01:03.855303+00:00")

#: A cell over partitions: its hypothesis, and for H2 the foreign source it is read against.
Cell = tuple[str, str | None]


def cell_of(record: Mapping[str, Any]) -> Cell:
    """The cell a pilot, simulation or K coverage artifact was made for; one written before H2 had
    a cell over partitions names none and is H1's."""
    return record.get("hypothesis", "H1"), record.get("foreign_source")


def recorded_cell(record: Mapping[str, Any]) -> Cell:
    """The cell a report's summary of an artifact names (`partition_pilot.py` records it as
    `cell`), or the artifact's own (`cell_of`)."""
    cell = record.get("cell")
    return cell_of(record) if cell is None else (cell[0], cell[1])


def cluster_unit_of(artifact: Mapping[str, Any]) -> str:
    """The unit an artifact resampled by; one made before chains existed names none: by change."""
    return (artifact.get("cluster_unit") or {}).get("unit", "change")


def cluster_of(artifact: Mapping[str, Any]) -> tuple[str, str | None]:
    """The unit an artifact resampled by and, by chain, the digest of the chains it drew
    (`chains.chains_sha256`).

    A path alone would let a K, a grid and a read drawn from different chains under one file name
    compare equal. An artifact that records no digest takes its file's pinned one only if it was
    generated by `CHAINS_PINNED_UNTIL`; any other chain artifact without a digest is refused.
    """
    unit = cluster_unit_of(artifact)
    if unit != "chain":
        return unit, None
    recorded = artifact["cluster_unit"]
    if "sha256" in recorded:
        digest = recorded["sha256"]
        if not (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError(f"made by chain with the digest {digest!r}, not a sha256")
        return unit, digest
    pinned = CHAINS_SHA256_BEFORE_RECORDED.get(recorded.get("file"))
    generated = (artifact.get("provenance") or {}).get("generated_at")
    try:
        early = generated is not None and datetime.fromisoformat(generated) <= CHAINS_PINNED_UNTIL
    except (TypeError, ValueError):
        early = False
    if pinned is None or not early:
        raise ValueError(f"made by chain from {recorded.get('file')!r}, with no digest of it")
    return unit, pinned


def level_key(confidence: Any) -> float:
    """A confidence level as a dictionary key: float noise rounded off, a JSON string key read."""
    if isinstance(confidence, bool):
        raise ValueError(f"{confidence!r} is not a confidence level")
    try:
        level = float(confidence)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{confidence!r} is not a confidence level") from error
    if not 0.0 < level < 1.0:
        raise ValueError(f"{confidence!r} is not a confidence level")
    return round(level, 9)


def by_level(values: Mapping[Any, Any]) -> dict[float, Any]:
    """A mapping keyed by confidence level, its keys passed through `level_key`.

    Two keys naming one level (0.975 and "0.975") are refused rather than one silently kept.
    """
    if not isinstance(values, Mapping):
        raise ValueError(f"expected a mapping by level, got {type(values).__name__}")
    out: dict[float, Any] = {}
    for c, v in values.items():
        key = level_key(c)
        if key in out:
            raise ValueError(f"two keys name level {key}")
        out[key] = v
    return out


def below_level(p: float, alpha: float) -> bool:
    """Whether a p-value is below a level, rounded so float noise cannot decide a tie.

    (1 - 0.975) / 2 is 0.012500000000000011, which would count a p-value of exactly 0.0125 as below.
    """
    return round(p, 12) < round(alpha, 12)


def is_real(value: Any) -> bool:
    """A finite number (a numpy scalar too), never a bool."""
    if not isinstance(value, numbers.Real) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def is_count(value: Any) -> bool:
    """A whole number above zero (a numpy integer too), never a bool."""
    return isinstance(value, numbers.Integral) and not isinstance(value, bool) and value > 0


def require_resamples(resamples: Any, *, alpha: float, org: str) -> None:
    """Refuse a resample count below `MIN_RESAMPLES` or whose product with `alpha` is not whole.

    Only a whole product (10,000 draws at 0.0125 or 0.025) makes a p-value fall below `alpha`
    exactly when the percentile interval's lower bound lies above zero.
    """
    if not is_count(resamples):
        raise ValueError(f"{org}: resamples must be a positive whole number, got {resamples!r}")
    if resamples < MIN_RESAMPLES:
        raise ValueError(f"{org}: at least {MIN_RESAMPLES} resamples, got {resamples}")
    excluded = resamples * alpha
    if abs(excluded - round(excluded)) > 1e-9 * max(1.0, excluded):
        raise ValueError(
            f"{org}: {resamples} resamples at one-sided {alpha:g} put the interval's "
            "bound between draws, so its p-value and its verdict could disagree"
        )


def require_readable(
    cells: Mapping[str, Mapping[str, Any]], *, confidence: float, fields: Sequence[str] = ()
) -> dict[str, dict[float, Any]]:
    """Refuse any H1 cell (`h1_over_partitions`) that cannot be read at `confidence`.

    Each must be filed under the organization it was computed for and hold `fields`, any
    estimate and bootstrap standard error finite; a resample count `require_resamples` accepts;
    a p-value in [0, 1]; a finite interval at that level, low at most high; and a p-value and
    interval that agree on whether the effect is above zero at the one-sided level, as draws from
    one bootstrap do. Returns each cell's intervals by level.
    """
    alpha = one_sided_alpha(confidence)
    level = level_key(confidence)
    normalized: dict[str, dict[float, Any]] = {}
    for org, cell in cells.items():
        if not isinstance(cell, Mapping):
            raise ValueError(f"{org}: the cell is not a mapping")
        absent = [
            f for f in ("org", *fields, "p_one_sided", "resamples", "intervals") if f not in cell
        ]
        if absent:
            raise ValueError(f"{org}: the cell has no {absent}")
        if cell["org"] != org:
            raise ValueError(f"the cell filed under {org} was computed for {cell['org']!r}")
        for name in ("estimate", "bootstrap_se"):
            if name in cell and not is_real(cell[name]):
                raise ValueError(f"{org}: {name} {cell[name]!r} is not a finite number")
        require_resamples(cell["resamples"], alpha=alpha, org=org)
        p = cell["p_one_sided"]
        if not (is_real(p) and 0.0 <= p <= 1.0):
            raise ValueError(f"{org}: p-value {p!r} is not in [0, 1]")
        try:
            normalized[org] = by_level(cell["intervals"])
        except ValueError as error:
            raise ValueError(f"{org}: intervals: {error}") from error
        interval = normalized[org].get(level)
        if not isinstance(interval, Mapping) or not {"low", "high"} <= set(interval):
            raise ValueError(f"{org}: no interval at {confidence}")
        low, high = interval["low"], interval["high"]
        if not (is_real(low) and is_real(high) and low <= high):
            raise ValueError(f"{org}: interval [{low!r}, {high!r}] at {confidence}")
        if below_level(p, alpha) != (low > 0.0):
            raise ValueError(
                f"{org}: p-value {p} and interval low {low} disagree at one-sided "
                f"{alpha:g}, so they are not from the same draws"
            )
    return normalized


def same_calibration(a: Any, b: Any) -> bool:
    """Whether two spread-target mappings name the same points at the same values.

    Within a relative 1e-9: the chi-squared bounds pass through libm, whose last bits can differ
    between the cluster that ran the simulation and the machine that reads the test window.
    """
    if not (isinstance(a, Mapping) and isinstance(b, Mapping)) or set(a) != set(b):
        return False
    return all(
        is_real(a[k]) and is_real(b[k]) and math.isclose(a[k], b[k], rel_tol=1e-9, abs_tol=0.0)
        for k in a
    )


#: The sensitivities registered beside the pass rule that recompute a cell without a set of
#: examples (registered decisions, 2026-10-02, 2026-10-18 and 2026-10-20): every test read carries
#: each.
REGISTERED_SENSITIVITIES = (
    "ai_assisted",
    "backport_only",
    "layout_only",
    "found_before_checkpoint",
)


def require_sensitivities(report: Mapping[str, Any], *, org: str) -> dict[str, Any]:
    """A test read's registered sensitivities, each read or recorded unreadable with its reason.

    An entry with neither an estimate and intervals nor an `unreadable` reason was not read.
    """
    without = report.get("without", {})
    if not isinstance(without, Mapping):
        raise ValueError(f"{org}: its sensitivities are not a mapping")
    levels = [level_key(c) for c in report.get("levels", [])]
    readings = {}
    for name in REGISTERED_SENSITIVITIES:
        entry = without.get(name)
        noted = isinstance(entry, Mapping) and isinstance(entry.get("unreadable"), str)
        if not (noted or (isinstance(entry, Mapping) and _read_at(entry, levels))):
            raise ValueError(
                f"{org}: the test read lacks its registered sensitivity {name!r}, read at "
                f"every level of the read or recorded unreadable"
            )
        readings[name] = dict(entry)
    return readings


def _read_at(entry: Mapping[str, Any], levels: list[float]) -> bool:
    """Whether a sensitivity has a numeric estimate and a numeric interval at every level."""
    if not _number(entry.get("estimate")):
        return False
    intervals = by_level(entry.get("intervals") or {})
    return bool(levels) and all(
        isinstance(intervals.get(c), Mapping)
        and _number(intervals[c].get("low"))
        and _number(intervals[c].get("high"))
        for c in levels
    )


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def require_both_sizes(org: str, k_from: Mapping[str, Any], simulation: Mapping[str, Any]) -> None:
    """Refuse a replication member's read unless its K and its bound were found at one planned size,
    and K also at the size a refused training rate gives, where one was refused (registered
    decisions, "Added after registration", 2026-12-22). Artifacts that do not say are refused."""
    for name, source in (("K source", k_from), ("simulation", simulation)):
        if "refused_changes" not in source or not is_count(source.get("planned_changes")):
            raise ValueError(f"{org}: its {name} does not record the test sizes simulated")
    if k_from["planned_changes"] != simulation["planned_changes"]:
        raise ValueError(
            f"{org}: K was simulated at {k_from['planned_changes']} planned changes, its bounds at "
            f"{simulation['planned_changes']}"
        )
    if k_from["refused_changes"] != simulation["refused_changes"]:
        raise ValueError(
            f"{org}: K was simulated at the refused size {k_from['refused_changes']}, and its "
            f"projection refused {simulation['refused_changes']}"
        )


def require_test_read(
    report: Mapping[str, Any], *, org: str, expected: Mapping[str, Any]
) -> dict[str, Any]:
    """Refuse a `partition_pilot.py` report unless it is a test-window read registered in advance.

    "Reading the test window" (registered-decisions.md): read on the test window with check 5
    passed and its count of examples left out for length stated; K, a whole number, from the
    organization's own K coverage artifact (`k_from`); bounds from its own simulation, run at that
    same K and calibrated on the development pilot its K source was made from (`sensitivity`);
    at `TEST_RESAMPLES` draws and `TEST_BOOTSTRAP_SEED`; and at the levels, cell count and spread
    target `expected` registers for the organization (`decomposition.registered_read`), so none is
    chosen when the window is read. The pilot
    runs this on its report before writing it, and `replication_gate` and `confirmatory_gate` on
    reading it, so both sides hold one rule. Returns the report's registered sensitivities
    (`require_sensitivities`), which the gates carry.
    """
    required = (
        "window",
        "planted_convention",
        "run_files",
        "outcome_neutral_runs",
        "k_from",
        "sensitivity",
        "runs",
        "resamples",
        "bootstrap_seed",
        "levels",
        "intervals",
    )
    absent = [f for f in required if f not in report]
    if absent:
        raise ValueError(f"{org}: the report has no {absent}")
    if not is_count(report["runs"]):
        raise ValueError(f"{org}: K = {report['runs']!r} is not a whole number of runs")
    batteries, files = report["outcome_neutral_runs"], report["run_files"]
    read = {str(f) for f in files} if isinstance(files, list) else None
    if (
        read is None
        or not isinstance(batteries, list)
        or {str(b.get("file")) for b in batteries if isinstance(b, Mapping)} != read
        or not all(isinstance(b, Mapping) and b.get("holds") is True for b in batteries)
    ):
        raise ValueError(f"{org}: not every run read carries an outcome-neutral battery that held")
    if report["window"] != "test":
        raise ValueError(f"{org}: read on the {report['window']} window, not the test window")
    length.count(report, where=org)
    # The rank its runs were trained at: the registered one, or the rerun's where `expected` is
    # the rerun's read (Stage 1 report, "Rank 256").
    rank = expected.get("lora_rank", REGISTERED_RANK)
    if report.get("lora_rank") != rank:
        raise ValueError(f"{org}: its runs are at rank {report.get('lora_rank')!r}, read at {rank}")
    # The score, its K and its bounds in one metric's units, the registered one (reports that
    # predate the field were read on exact match), and resampled by the registered cluster unit,
    # by chain from one chains file.
    chains = set()
    for name, source in (
        ("the read", report),
        ("k_from", report["k_from"]),
        ("sensitivity", report["sensitivity"]),
    ):
        # A source that is not a record is refused below, with its own reason.
        if not isinstance(source, Mapping):
            continue
        made_on = source.get("metric", "exact_match")
        if made_on != expected["metric"]:
            raise ValueError(f"{org}: {name} is on {made_on}, registered {expected['metric']}")
        try:
            unit, digest = cluster_of(source)
        except ValueError as error:
            raise ValueError(f"{org}: {name} was {error}") from error
        if unit != expected["cluster_unit"]:
            raise ValueError(
                f"{org}: {name} resampled by {unit}, registered by {expected['cluster_unit']}"
            )
        chains.add(digest)
    if len(chains) > 1:
        raise ValueError(f"{org}: the read, its K and its bounds read different chains files")
    if expected["cluster_unit"] == "chain":
        # The test window's own chains, which the read resampled ("Relation chains for test
        # changes", registered-decisions.md).
        digest = report["cluster_unit"].get("test_sha256")
        if not (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError(f"{org}: the read records {digest!r} as its test chains' sha256")
    k_from = report["k_from"]
    if isinstance(k_from, Mapping) and k_from.get("kind") != K_COVERAGE:
        raise ValueError(f"{org}: K is from {k_from.get('file')!r}, not its K coverage artifact")
    # The read, its K and its bounds all of the registered cell: H1's, or H2's against its source.
    cell = tuple(expected.get("cell", ("H1", None)))
    for name, source in (
        ("the read", report),
        ("k_from", report["k_from"]),
        ("sensitivity", report["sensitivity"]),
    ):
        if isinstance(source, Mapping) and recorded_cell(source) != cell:
            raise ValueError(f"{org}: {name} is of the cell {recorded_cell(source)}, not {cell}")
    planted = report["planted_convention"]
    if not (isinstance(planted, Mapping) and planted.get("passed") is True):
        raise ValueError(f"{org}: outcome-neutral check 5 did not pass, so H1 is not read")
    convention, fraction = registered_plant(org)
    if (planted.get("convention"), planted.get("fraction")) != (convention, fraction):
        raise ValueError(
            f"{org}: check 5 planted {planted.get('convention')!r} at {planted.get('fraction')!r}, "
            f"registered {convention!r} at {fraction}"
        )
    length.count(planted, where=f"{org}'s check 5 run")
    for name, what in (("k_from", "K"), ("sensitivity", "bounds")):
        source = report[name]
        if not (isinstance(source, Mapping) and source.get("org") == org):
            raise ValueError(f"{org}: its {what} are not from its own {name}")
        if source.get("runs") != report["runs"]:
            raise ValueError(
                f"{org}: {name} is at K = {source.get('runs')!r}, the read at {report['runs']!r}"
            )
    if "runs" in expected and report["runs"] != expected["runs"]:
        raise ValueError(f"{org}: read at K = {report['runs']!r}, registered at {expected['runs']}")
    registered_k = report["k_from"].get("registered_runs")
    if expected.get("k_rule") == K_RULE_REGISTERED and registered_k != report["runs"]:
        raise ValueError(
            f"{org}: its K source is not the coverage rule read at K = {report['runs']!r} "
            f"(k_coverage.py --registered-runs), so its null was not simulated at its K"
        )
    if expected.get("both_sizes"):
        require_both_sizes(org, report["k_from"], report["sensitivity"])
    if not isinstance(report["levels"], list | tuple):
        raise ValueError(f"{org}: levels {report['levels']!r} is not a list of levels")
    try:
        read_at = [level_key(c) for c in report["levels"]]
        intervals_at = set(by_level(report["intervals"]))
    except ValueError as error:
        raise ValueError(f"{org}: {error}") from error
    if read_at != [level_key(c) for c in expected["levels"]]:
        raise ValueError(
            f"{org}: read at levels {report['levels']}, registered {expected['levels']}"
        )
    if intervals_at != set(read_at):
        raise ValueError(f"{org}: its intervals are not at the levels it records")
    simulation = report["sensitivity"]
    for name in ("spread_target", "cells"):
        if simulation.get(name) != expected[name]:
            raise ValueError(
                f"{org}: bounds at {name} {simulation.get(name)!r}, registered {expected[name]!r}"
            )
    if simulation.get("spread_targets") is None:
        raise ValueError(f"{org}: its simulation records no spread_targets; rerun it")
    if not same_calibration(
        report["k_from"].get("spread_targets"), simulation.get("spread_targets")
    ):
        raise ValueError(f"{org}: its simulation was calibrated on another pilot than K's")
    # A critical p calibrated from the null at a registered K is the K's and its simulation's
    # alike, at every level read (`partitions.registered_coverage`).
    if bool(report["k_from"].get("calibrated")) != bool(simulation.get("calibrated")):
        raise ValueError(f"{org}: its K and its simulation disagree on a calibrated critical p")
    if report["k_from"].get("calibrated"):
        try:
            critical = by_level(report["k_from"].get("critical_p") or {})
        except ValueError as error:
            raise ValueError(f"{org}: critical p: {error}") from error
        if set(critical) != set(read_at):
            raise ValueError(f"{org}: its critical p is not at the levels it reads")
    if (report["resamples"], report["bootstrap_seed"]) != (TEST_RESAMPLES, TEST_BOOTSTRAP_SEED):
        raise ValueError(
            f"{org}: read at {report['resamples']} resamples, seed {report['bootstrap_seed']}; "
            f"registered {TEST_RESAMPLES} at {TEST_BOOTSTRAP_SEED}"
        )
    # Last, once the levels the sensitivities are read at have been checked.
    return require_sensitivities(report, org=org)


def sensitivity_bounds(
    sensitivity: Mapping[str, Any],
    target: str,
    levels: Sequence[float],
    *,
    cells: int,
    cell: Cell = ("H1", None),
) -> dict[float, float]:
    """Each Holm level's registered bound: the detectable effect the simulation found at `target`
    for `cell`, sized for a hypothesis intersecting `cells` cells (H1's up to six, H2's two).

    `target` names a point on the pilot's run spread (`partition_sensitivity.py`'s
    `spread_targets`), so the bound says which spread it assumes; `cells` sets the per-cell power
    that gives the hypothesis its registered power. A simulation of one cell bounds no other's
    read.
    """
    if cell_of(sensitivity) != tuple(cell):
        raise ValueError(f"the simulation is of the cell {cell_of(sensitivity)}, not {tuple(cell)}")
    by_target = sensitivity["by_target"]
    if target not in by_target:
        raise ValueError(f"no spread target {target!r}; the artifact has {sorted(by_target)}")
    bounds = {}
    levels_in = by_level(by_target[target]["by_level"])
    for c in levels:
        if level_key(c) not in levels_in:
            raise ValueError(f"no bound at level {c}; the artifact has {sorted(levels_in)}")
        by_cells = levels_in[level_key(c)]["by_cells"]
        if str(cells) not in by_cells:
            raise ValueError(
                f"no bound for {cells} {cell[0]} cell(s); the artifact has {sorted(by_cells)}"
            )
        bounds[c] = by_cells[str(cells)]["minimum_detectable_effect"]
    return bounds
