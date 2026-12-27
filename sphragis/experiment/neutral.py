"""Outcome-neutral tests: checks on the apparatus, independent of which way RQ1 falls.

Pre-registered in design section 3. They run before the confirmatory comparison. A failure
withdraws the organization it fails on: it is reported as a deviation, an apparatus failure
rather than a result, and the hypotheses are read over the remaining organizations (Stage 1
report, "Outcome-Neutral Tests"; `decomposition.confirmatory_gate`'s `withdrawn`). Each check
returns its evidence beside its pass flag. The withdrawal rule lives in two places:
`apparatus_holds` says whether a run's checks held, and `withdrawing_failures` reads which of an
organization's failed checks withdraw it. Check 2 is read before every test read's cell (a
development read's where its runs carry s) on the crossed interval over that read's runs
(`partitions.positive_control_crossed`); a run's own check 2 is reported and withdraws nothing
(`REPORTED_PER_RUN`, `battery_holds`).

The contamination battery is test 1 and is deliberately absent: its report returns no
verdict, because with no published content cutoff a flat gap is ambiguous and the reading is
pre-committed in the report rather than computed.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import fmean
from typing import Any

from sphragis.corpus.dedup import pair_text, shingles
from sphragis.experiment import cells, length
from sphragis.experiment.cells import PLANT_ORDER, REGISTERED_METRIC, registered_plant
from sphragis.experiment.runner import to_clusters
from sphragis.experiment.runs import made_with
from sphragis.measure.stats import cluster_bootstrap, supports_direction

# Test 4 as registered (registered decisions, "Leakage threshold"): at most 2% of held-out examples
# near-duplicate a training example at Jaccard 0.7 or above. Not dedup's 0.8: dedup removes every
# pair at 0.8 across windows, so a check there cannot fail. 2% clears the measured train-into-dev
# rate at 0.7 (`window-report-openstack-v3.json`).
LEAKAGE_THRESHOLD = 0.7
LEAKAGE_MAX_RATE = 0.02
# The planted-convention check, at `cells.registered_plant(org)` (registered 2026-11-16, Qt's kept
# 2026-11-17, .NET's read 2026-12-26). The end-of-line marker in half its refinements, every
# organization's check 5 before 2026-11-16, Qt's still and .NET's second plant (research log,
# 2026-10-01): at a quarter it passed 2 of 10 OpenStack dev runs, at a half 10 of 10
# (`rq1-partition-openstack-*-plant0.5.json`).
#: The rule a plant is registered under for an organization (research log, 2026-11-16, item 4): this
#: many runs, each of a different partition and read on s, every one passing and every one
#: projected to pass at the floor or above.
REGISTERED_RUNS = 10
PROJECTED_FLOOR = 0.95
#: How `planted_convention` opens the one reason that is the apparatus failing. Its other reasons
#: say the file is not the organization's check 5 run at all.
DEGENERATE_ADAPTERS = "degenerate adapter arms"


@dataclass(frozen=True)
class Check:
    """One outcome-neutral test on one condition: whether it passed, and why."""

    name: str
    passed: bool
    evidence: dict[str, Any] = field(default_factory=dict)


def positive_control(
    adapted: Sequence[Mapping[str, Any]],
    base: Sequence[Mapping[str, Any]],
    *,
    label: str,
    bootstrap_seed: int,
) -> Check:
    """Test 2 on one run: an organization's own adapter beats the base model on its held-out data.

    Reported beside the run and withdrawing nothing: check 2 as registered is read once per
    organization on the crossed interval over its cell's runs
    (`partitions.positive_control_crossed`), which withdraws the organization when it fails.
    """
    interval = cluster_bootstrap(to_clusters(adapted, base), seed=bootstrap_seed)
    return Check(f"positive_control:{label}", supports_direction(interval), {"interval": interval})


def manipulation_check(
    losses: Sequence[float], *, epochs: int, adapter_weight_norm: float, label: str
) -> Check:
    """Test 3: training loss decreases, and the adapter's weights differ from initialization.

    "Decreases" is the final epoch's mean step loss below the first epoch's, not the last step
    against the first: the last step holds only the examples left over after full batches
    (1 of 145 in the pilot), so its loss is noise. With one epoch, the halves are compared.
    """
    if not losses:
        return Check(f"manipulation:{label}", False, {"reason": "no optimizer steps recorded"})
    span = len(losses) // epochs if epochs > 1 else max(1, len(losses) // 2)
    first, final = fmean(losses[:span]), fmean(losses[-span:])
    moved = adapter_weight_norm > 0.0
    return Check(
        f"manipulation:{label}",
        final < first and moved,
        {
            "first_span_mean_loss": first,
            "final_span_mean_loss": final,
            "steps_per_span": span,
            "adapter_weight_norm": adapter_weight_norm,
        },
    )


def closest_training_match(
    train: Sequence[Mapping[str, Any]],
    held_out: Sequence[Mapping[str, Any]],
    *,
    k: int = 5,
    chunk: int = 512,
) -> list[tuple[str, float]]:
    """Each held-out example's id with its similarity to the nearest training example.

    The threshold is applied by the caller, so a sweep over thresholds shingles every example
    once.

    The training side is shingled in chunks, holding a running maximum, because materialising
    every signature at once is what makes this memory-hungry: a 4,327-example training window
    at roughly 500 five-grams each is millions of live strings. Running the whole-corpus
    report beside two collectors on a 10 GB box got a collector killed. Chunking bounds the
    peak without changing a single similarity.
    """
    if not held_out:
        return []
    held_signatures = [(str(r["id"]), shingles(pair_text(r), k)) for r in held_out]
    best = [0.0] * len(held_signatures)
    for start in range(0, len(train), max(chunk, 1)):
        train_signatures = [shingles(pair_text(r), k) for r in train[start : start + chunk]]
        # Only a training example sharing a shingle can be similar at all, so each held-out
        # example is compared with those its own shingles name.
        holders: dict[str, list[int]] = defaultdict(list)
        for position, seen in enumerate(train_signatures):
            for shingle in seen:
                holders[shingle].append(position)
        for index, (_, signature) in enumerate(held_signatures):
            shared: Counter[int] = Counter()
            for shingle in signature:
                shared.update(holders.get(shingle, ()))
            for position, common in shared.items():
                union = len(signature) + len(train_signatures[position]) - common
                best[index] = max(best[index], common / union)
    return [(example_id, best[index]) for index, (example_id, _) in enumerate(held_signatures)]


def near_duplicate_rate(
    train: Sequence[Mapping[str, Any]],
    held_out: Sequence[Mapping[str, Any]],
    *,
    threshold: float = 0.8,
    k: int = 5,
) -> tuple[float, list[str]]:
    """Share of held-out examples near-duplicating any training example, and their ids.

    The same shingling and Jaccard threshold dedup uses within a window, applied across the
    boundary between two windows.
    """
    if not held_out:
        return 0.0, []
    matches = closest_training_match(train, held_out, k=k)
    hits = [example_id for example_id, similarity in matches if similarity >= threshold]
    return len(hits) / len(held_out), hits


def leakage_check(
    train: Sequence[Mapping[str, Any]],
    held_out: Sequence[Mapping[str, Any]],
    *,
    threshold: float,
    max_rate: float,
    label: str,
) -> Check:
    """Test 4: the near-duplicate rate across the train/test boundary is at most `max_rate`.

    Both are fixed in the Stage 1 report (`LEAKAGE_THRESHOLD`, `LEAKAGE_MAX_RATE`); callers pass
    them rather than inheriting a default, so the check that ran is always the one written down.
    """
    rate, hits = near_duplicate_rate(train, held_out, threshold=threshold)
    return Check(
        f"leakage:{label}",
        rate <= max_rate,
        {
            "rate": rate,
            "threshold": threshold,
            "max_rate": max_rate,
            "near_duplicates": len(hits),
            "examples": hits[:10],
        },
    )


def non_degeneracy(results: Mapping[str, Sequence[Mapping[str, Any]]]) -> Check:
    """Test 6: every condition's exact match on every held-out set lies strictly inside (0, 1)."""
    rates = {
        run: fmean(float(r["exact_match"]) for r in rows) if rows else float("nan")
        for run, rows in results.items()
    }
    degenerate = sorted(run for run, rate in rates.items() if not 0.0 < rate < 1.0)
    return Check("non_degeneracy", not degenerate, {"exact_match": rates, "degenerate": degenerate})


_UNDER = " windows under "


def source_windows(source: str) -> str:
    """The windows a corpus source names: `train -> dev` from `train -> dev windows under ...`."""
    return source.split(" windows")[0]


def source_root(source: str) -> Path:
    """The corpus root a source names: `<root>` from `... windows under <root>/<half>/refined`.

    The one reader of the path half of `window_split`'s source note.
    """
    if _UNDER not in source:
        raise ValueError(f"not a window_split source: {source!r}")
    return Path(source.split(_UNDER, 1)[1]).parent.parent


#: The tag a planted corpus's path carries (`cluster-env.sh`'s `tag_result_suffix`): the
#: convention, none for the marker, and the fraction.
_PLANT_TAG = re.compile(r"-plant([a-z]*)([0-9.]+)/")


def planted_convention(
    run: Mapping[str, Any],
    *,
    org: str,
    train_size: int,
    convention: str | None = None,
    fraction: float | None = None,
    made: Mapping[str, Sequence[Any]] | None = None,
) -> Check:
    """Test 5: a run with each half's own convention planted reads `pass` on both halves.

    The run is `org`'s `partition_run` result built with `PLANT=<fraction>` and
    `PLANT_CONVENTION=<convention>` on the development window at `train_size`; its two halves,
    their corpus paths (which carry the convention, the fraction and the organization) and its
    training size are read rather than trusted, and every half must match. `made` lists the values
    every field of `runs.made_with` may take (the model, adapter rank and decoder of the runs it
    vouches for).
    Only the planted run is read: the unplanted runs are H1's own data, so a condition on them
    would not be outcome neutral. Its adapter arms, which the contrast compares, must not be
    degenerate (test 6 on those arms). Its base arms are left out: the plant rewrites the
    references they are scored on and the base model never emits the marker, so on an
    organization with a low base rate they can score zero with the apparatus working.
    """
    if (convention is None) != (fraction is None):
        raise ValueError("a candidate plant names its convention and fraction together")
    if convention is None or fraction is None:
        convention, fraction = registered_plant(org)
    found = made_with(run)
    if made is not None and set(made) != set(found):
        raise ValueError(f"made names {sorted(made)}, not every field of {sorted(found)}")
    corpora = run["corpora"]
    sources = [corpus["source"] for corpus in corpora.values()]
    tags = [m.groups() if (m := _PLANT_TAG.search(s)) else None for s in sources]
    planted = [None if t is None else t[1] for t in tags]
    conventions = [None if t is None else (t[0] or "marker") for t in tags]
    windows = {source_windows(s) for s in sources}
    evidence: dict[str, Any] = {
        "verdict": run["verdict"]["verdict"],
        "binding": run["verdict"]["binding"],
        "convention": convention,
        "fraction": fraction,
        "planted": planted,
        "conventions": conventions,
        "windows": sorted(windows),
        "made_with": found,
    }
    halves = {f"{org}-a", f"{org}-b"}
    own_root = all(f"/corpus-partition-{org}-p" in s for s in sources)
    if set(corpora) != halves or not own_root:
        evidence["reason"] = f"halves {sorted(corpora)} are not {org}'s two halves"
    elif run.get("train_size") != train_size:
        evidence["reason"] = f"trained at {run.get('train_size')}, not {train_size}"
    elif conventions != [convention] * len(sources):
        evidence["reason"] = f"planted {conventions}, not {convention} in every half"
    elif planted != [str(fraction)] * len(sources):
        evidence["reason"] = f"planted at {planted}, not {fraction} in every half"
    elif windows != {"train -> dev"}:
        evidence["reason"] = "not read on the development window"
    elif other := {k: v for k, v in found.items() if made is not None and v not in made[k]}:
        evidence["reason"] = f"made with {other}, not as the runs it is the check of"
    elif unread := _unread_arms(run["results"], org):
        evidence["reason"] = f"adapter arms {unread} hold no rows"
    else:
        adapters = {arm: rows for arm, rows in run["results"].items() if arm.startswith("adapter:")}
        # On exact match whatever the run is scored on: it asks whether the adapters generate at
        # all at the registered decoder, a precondition of reading them by any metric.
        arms = non_degeneracy(adapters)
        evidence["adapter_exact_match"] = arms.evidence["exact_match"]
        if not arms.passed:
            evidence["reason"] = f"{DEGENERATE_ADAPTERS} {arms.evidence['degenerate']}"
    if "reason" in evidence:
        return Check("planted_convention", False, evidence)
    return Check("planted_convention", run["verdict"]["verdict"] == "pass", evidence)


def _unread_arms(results: Mapping[str, Sequence[Any]], org: str) -> list[str]:
    """The adapter arms of `org`'s planted run, each half's adapter on each half, that are absent
    or empty, and any other adapter arm that is empty: a truncated file, not a failed check."""
    unread = {arm for arm, rows in results.items() if arm.startswith("adapter:") and not rows}
    for own in "ab":
        for half in "ab":
            arm = f"adapter:{org}-{own}|{org}-{half}"
            if not any(a.startswith(f"{arm}|") for a in results):
                unread.add(arm)
    return sorted(unread)


def not_check_5(evidence: Mapping[str, Any]) -> str | None:
    """Why `planted_convention` found a run not to be the organization's check 5 run (another
    organization, plant, training size, window, model, rank or decoder, or a truncated file), or
    None when it read one. A wrong file fails the check without the apparatus having failed, so it
    withdraws nothing."""
    reason = evidence.get("reason")
    if reason is None or str(reason).startswith(DEGENERATE_ADAPTERS):
        return None
    return str(reason)


def plant_runs_whole(runs: Sequence[Mapping[str, Any]]) -> bool:
    """Whether these are the runs item 4 reads a plant on: `REGISTERED_RUNS` of them, each of a
    different partition, each read on s."""
    partitions = [run.get("partition") for run in runs]
    return (
        len(runs) == REGISTERED_RUNS
        and None not in partitions
        and len(set(partitions)) == len(runs)
        and all(run.get("metric") == REGISTERED_METRIC for run in runs)
    )


def plant_unread(runs: Sequence[Mapping[str, Any]]) -> str | None:
    """Why `planted_check.py`'s runs are not a reading of a plant, a wrong file among them or not
    item 4's ten runs, or None when the rule applies: a plant not read has neither met it nor
    failed it."""
    wrong = {r.get("file"): why for r in runs if (why := not_check_5(r.get("evidence") or {}))}
    if wrong:
        return f"{len(wrong)} of {len(runs)} are not its runs: {wrong}"
    if not plant_runs_whole(runs):
        return f"not {REGISTERED_RUNS} runs of different partitions on {REGISTERED_METRIC}"
    return None


def plant_rule_met(runs: Sequence[Mapping[str, Any]]) -> bool:
    """Item 4's rule over one plant's runs (`planted_check.py`'s `by_run`)."""
    return plant_runs_whole(runs) and all(
        run["passed"] and run["projected_pass"] >= PROJECTED_FLOOR for run in runs
    )


def _check_5_passed(evidence: Mapping[str, Any]) -> bool | None:
    """Whether the evidence of a check 5 run (`planted_convention`'s) says it passed, None when it
    records no verdict."""
    verdict = evidence.get("verdict")
    if not isinstance(verdict, str):
        return None
    return verdict == "pass" and evidence.get("reason") is None


def _failed_plant(reading: Mapping[str, Any], *, org: str) -> frozenset[int]:
    """The partitions of a `planted_check.py` artifact that shows a plant failing item 4's rule on
    `org`; refused when it is not `org`'s, when any run in it is not a check 5 run or records no
    result, when its runs are not the rule's, or when the plant meets the rule."""
    plant = f"the plant {reading.get('convention')!r} at {reading.get('fraction')!r}"
    if reading.get("kind") != "planted_check" or reading.get("org") != org:
        raise ValueError(f"{org}: {plant} is not read by its own planted_check.py artifact")
    runs = reading.get("by_run")
    if not (isinstance(runs, list) and all(isinstance(run, Mapping) for run in runs)):
        raise ValueError(f"{org}: {plant} records no runs")
    for run in runs:
        evidence = run.get("evidence") or {}
        named = (evidence.get("convention"), evidence.get("fraction"))
        reason = not_check_5(evidence)
        if named != (reading.get("convention"), reading.get("fraction")):
            reason = f"it read the plant {named}"
        if reason is not None:
            raise ValueError(f"{org}: {run.get('file')} is not a run of {plant}: {reason}")
        projected = run.get("projected_pass")
        if not (
            isinstance(run.get("passed"), bool)
            and run["passed"] is _check_5_passed(evidence)
            and isinstance(projected, (int, float))
            and 0 <= projected <= 1
        ):
            raise ValueError(f"{org}: {run.get('file')} records no result for {plant}")
        # Its verdict may count an example too long for the model, so it is not known to fail.
        length.count(run, where=f"{org}: {run.get('file')}", accept=(length.UNSTATED,))
    if not plant_runs_whole(runs):
        raise ValueError(
            f"{org}: {plant} is not read on {REGISTERED_RUNS} runs of different partitions on "
            f"{REGISTERED_METRIC}, so the rule has not been applied to it"
        )
    met = plant_rule_met(runs)
    if reading.get("rule_met") is not met:
        raise ValueError(
            f"{org}: {plant} records rule_met {reading.get('rule_met')!r}, reads {met}"
        )
    if met:
        raise ValueError(f"{org}: {plant} meets the rule, so it is its check 5, not a failure")
    return frozenset(run["partition"] for run in runs)


def _require_check_5_failed(checks: Sequence[Mapping[str, Any]], *, org: str) -> None:
    """Refuse failed check 5 records that do not withdraw `org`. An organization with a registered
    plant is withdrawn by that plant's failure alone; one with none only when every plant of
    `cells.PLANT_ORDER` failed item 4's rule on the same partitions (research log, 2026-11-17)."""
    plants = []
    for check in checks:
        evidence = check.get("evidence")
        if not isinstance(evidence, Mapping) or "convention" not in evidence:
            raise ValueError(f"{org}: its failed check 5 names no plant")
        reason = not_check_5(evidence)
        if reason is not None:
            raise ValueError(f"{org}: its check 5 read another run, so it did not fail: {reason}")
        plants.append((evidence["convention"], evidence.get("fraction")))
    registered = cells.PLANT_BY_ORG.get(org)
    if registered is not None:
        if plants != [registered]:
            raise ValueError(
                f"{org}: check 5 failed on {plants}, its registered plant {registered}"
            )
        if _check_5_passed(checks[0]["evidence"]) is not False:
            raise ValueError(f"{org}: its failed check 5 records no failing verdict")
        return
    if len(plants) != len(PLANT_ORDER) or set(plants) != set(PLANT_ORDER):
        raise ValueError(
            f"{org}: check 5 failed on {plants}; an organization with no registered plant is "
            f"withdrawn only when every plant of {PLANT_ORDER} failed"
        )
    read_on = {_failed_plant(check["evidence"], org=org) for check in checks}
    if len(read_on) != 1:
        raise ValueError(f"{org}: its plants were read on different partitions")


#: The checks whose failure withdraws an organization, by the name each `Check` carries before its
#: label: 2 to 6. Check 1, the contamination battery, is a reported measurement and withdraws
#: nothing (Stage 1 report, "Outcome-Neutral Tests"). Check 2 is the crossed read over the cell's
#: runs ("the lower bound of its crossed 95% interval"), not each run's own.
WITHDRAWING_CHECKS = (
    "positive_control_crossed",
    "manipulation",
    "leakage",
    "planted_convention",
    "non_degeneracy",
)
#: Checks a run records that withdraw nothing: each run's own check 2 (`positive_control`).
REPORTED_PER_RUN = ("positive_control",)


def check_kind(check: Mapping[str, Any]) -> str:
    """A recorded check's kind, its name before the label."""
    return str(check.get("name")).partition(":")[0]


def foreign_check(name: str) -> bool:
    """Whether a check is a foreign arm's (`foreign-<source>-for-<half>`): its failure leaves H2
    exploratory and the organization in H1, as `rq1_pilot.py` reads it. The Stage 1 report says so
    of its pool over check 4; a foreign adapter failing check 3 is the foreign source's failure
    too, so it is read the same way ("Without Qt or Chromium, H2 is exploratory")."""
    return "foreign-" in name


def labelled_halves(label: str) -> set[str]:
    """The organizations whose halves (`<org>-a`, `<org>-b`) a check's label names."""
    return set(re.findall(r"([a-z0-9]+)-[ab](?![a-z0-9])", label))


def withdrawing_failures(battery: Any, *, org: str) -> list[str]:
    """The failed checks of `org`'s recorded battery (`{"apparatus_holds", "checks": [{"name",
    "passed"}, ...]}`) that withdraw it, sorted: checks 2 to 6 (`WITHDRAWING_CHECKS`), not a
    foreign arm's (`foreign_check`), each labelled with `org`'s halves, or `org` itself, where it
    is labelled (`labelled_halves`).

    Refused when `battery` records no checks, a check's `passed` is not a bool, the battery or a
    labelled check names another organization, the battery says it held while a check failed, or a
    failed check 5 does not withdraw `org` (`_require_check_5_failed`).
    """
    checks = battery.get("checks") if isinstance(battery, Mapping) else None
    if not isinstance(checks, list) or not checks:
        raise ValueError(f"not a recorded battery: {battery!r}")
    if battery.get("org", org) != org:
        raise ValueError(f"{org}: the battery is another organization's, {battery['org']!r}")
    failed = []
    for c in checks:
        if not (isinstance(c, Mapping) and isinstance(c.get("passed"), bool)):
            raise ValueError(f"{org}: a check records no pass flag: {c!r}")
        name = str(c.get("name"))
        kind, _, label = name.partition(":")
        named = labelled_halves(label.split("|", 1)[0])
        if label and not (named == {org} or (not named and label.split("|", 1)[0] == org)):
            raise ValueError(f"{org}: the battery's check {name!r} is another organization's")
        if not c["passed"]:
            failed.append((kind, name))
    if failed and battery.get("apparatus_holds") is True:
        raise ValueError(f"{org}: the battery says it held, and {[n for _, n in failed]} failed")
    check_5 = [c for c in checks if check_kind(c) == "planted_convention" and not c["passed"]]
    if check_5:
        if battery.get("org") != org:
            raise ValueError(f"{org}: the battery of its failed check 5 names no organization")
        _require_check_5_failed(check_5, org=org)
    return sorted(
        name for kind, name in failed if kind in WITHDRAWING_CHECKS and not foreign_check(name)
    )


def apparatus_holds(checks: Sequence[Check]) -> bool:
    """True only if every outcome-neutral check on one organization passed. False withdraws that
    organization: none of its cells is read, and the hypotheses are read over the rest."""
    return bool(checks) and all(check.passed for check in checks)


#: The fields a likelihood rescoring copies from the generation run it scores
#: (`scripts/likelihood_score.py`), which identify one as the other.
SCORED_IDENTITY = (
    "model_id",
    "seeds",
    "split_seed",
    "equalize_train",
    "train_size",
    "lora_rank",
    "bootstrap_seed",
    "corpora",
)


def recorded_battery(run: Mapping[str, Any], path: Path) -> Mapping[str, Any] | None:
    """The outcome-neutral battery a stored run recorded, or None when it recorded none.

    A likelihood rescoring (`scripts/likelihood_score.py`) reuses a generation run's adapters
    and names that run in `scored_from`; the battery is the generation run's, read from beside
    this file, since the recorded path is the cluster's, and only when that file is the run it
    scored (`SCORED_IDENTITY`), so a rerun written over the name lends it nothing.
    """
    if "outcome_neutral" in run:
        return run["outcome_neutral"]
    source = run.get("scored_from")
    if not isinstance(source, str):
        return None
    origin = path.parent / Path(source).name
    if not origin.is_file():
        return None
    try:
        scored = json.loads(origin.read_text())
    except json.JSONDecodeError:
        return None
    if not isinstance(scored, Mapping) or any(
        key not in scored or key not in run or scored[key] != run[key] for key in SCORED_IDENTITY
    ):
        return None
    return scored.get("outcome_neutral")


def battery_holds(battery: Any) -> bool:
    """Whether a recorded battery held: every recorded check passed but those that withdraw
    nothing (`REPORTED_PER_RUN`), and its `apparatus_holds` flag says whether every check passed,
    as the run computed it; a battery whose flag disagrees with its checks is not read."""
    if not isinstance(battery, Mapping):
        return False
    checks = battery.get("checks")
    if not (
        isinstance(checks, list)
        and checks
        and all(isinstance(c, Mapping) and isinstance(c.get("passed"), bool) for c in checks)
    ):
        return False
    if battery.get("apparatus_holds") is not all(c["passed"] for c in checks):
        return False
    return all(c["passed"] for c in checks if check_kind(c) not in REPORTED_PER_RUN)
