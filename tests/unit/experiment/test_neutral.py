"""Outcome-neutral tests, each exercised passing and failing, with no model."""

from __future__ import annotations

import random
from typing import Any

import pytest

from sphragis.corpus.dedup import jaccard, pair_text, shingles
from sphragis.experiment.neutral import (
    LEAKAGE_MAX_RATE,
    LEAKAGE_THRESHOLD,
    Check,
    apparatus_holds,
    closest_training_match,
    leakage_check,
    manipulation_check,
    near_duplicate_rate,
    non_degeneracy,
    not_check_5,
    planted_convention,
    positive_control,
)
from sphragis.experiment.runs import REGISTERED_MADE_WITH


def _rows(n_changes: int, value: float, per_change: int = 2) -> list[dict[str, Any]]:
    return [
        {"id": f"I{c}:{e}", "change_id": f"I{c}", "exact_match": value}
        for c in range(n_changes)
        for e in range(per_change)
    ]


def test_positive_control_passes_when_the_adapter_clearly_beats_base() -> None:
    check = positive_control(_rows(20, 1.0), _rows(20, 0.0), label="alpha", bootstrap_seed=0)
    assert check.passed and check.name == "positive_control:alpha"
    assert check.evidence["interval"]["low"] > 0


def test_positive_control_fails_when_adaptation_does_nothing() -> None:
    check = positive_control(_rows(20, 0.5), _rows(20, 0.5), label="alpha", bootstrap_seed=0)
    assert not check.passed


def test_manipulation_passes_when_loss_falls_and_the_adapter_moved() -> None:
    losses = [1.0, 0.9, 0.8, 0.7, 0.5, 0.4, 0.3, 0.2]
    assert manipulation_check(losses, epochs=2, adapter_weight_norm=3.2, label="a").passed


def test_manipulation_reads_epoch_means_not_the_noisy_last_step() -> None:
    """A last step holding one example can land anywhere; the final epoch's mean decides."""
    losses = [1.0, 0.9, 0.8, 1.5, 0.3, 0.2, 0.1, 2.0]
    check = manipulation_check(losses, epochs=2, adapter_weight_norm=1.0, label="a")
    assert check.passed
    assert check.evidence["final_span_mean_loss"] < check.evidence["first_span_mean_loss"]


@pytest.mark.parametrize(
    ("losses", "norm"),
    [([0.5, 0.5, 0.5, 0.5], 1.0), ([1.0, 0.5, 0.4, 0.3], 0.0), ([], 1.0)],
)
def test_manipulation_fails_on_flat_loss_an_unmoved_adapter_or_no_steps(
    losses: list[float], norm: float
) -> None:
    assert not manipulation_check(losses, epochs=2, adapter_weight_norm=norm, label="a").passed


def _pair(example_id: str, before: str, after: str) -> dict[str, Any]:
    return {"id": example_id, "before": before, "after": after}


def test_near_duplicate_rate_counts_held_out_examples_that_repeat_training() -> None:
    train = [_pair("t1", "value = compute(a, b)", "value = compute(a, b, c)")]
    held_out = [
        _pair("h1", "value = compute(a, b)", "value = compute(a, b, c)"),
        _pair("h2", "totally different code here", "and a different fix entirely"),
    ]
    rate, hits = near_duplicate_rate(train, held_out)
    assert rate == 0.5 and hits == ["h1"]


def test_leakage_check_compares_against_the_threshold_it_was_given() -> None:
    train = [_pair("t1", "value = compute(a, b)", "value = compute(a, b, c)")]
    held_out = [_pair("h1", "value = compute(a, b)", "value = compute(a, b, c)")] + [
        _pair(f"h{i}", f"unrelated {i} before text", f"unrelated {i} after text")
        for i in range(2, 11)
    ]
    assert not leakage_check(train, held_out, threshold=0.8, max_rate=0.05, label="alpha").passed
    passing = leakage_check(train, held_out, threshold=0.8, max_rate=0.2, label="alpha")
    assert passing.passed and passing.evidence["rate"] == pytest.approx(0.1)
    at_ceiling = leakage_check(train, held_out, threshold=0.8, max_rate=0.1, label="alpha")
    assert at_ceiling.passed, "the registered ceiling is 'at most', so a rate at it passes"


def test_leakage_check_counts_at_the_threshold_it_was_given_not_dedups() -> None:
    """At dedup's 0.8 the check cannot fail after dedup; the registered 0.7 has to be what runs."""
    train = [_pair("t1", "a b c d e f g h i j", "a b c d e f g h i j k")]
    held_out = [_pair("h1", "a b c d e f g h i j", "a b c d e f g h i j x y z w")]
    similarity = closest_training_match(train, held_out)[0][1]
    assert LEAKAGE_THRESHOLD <= similarity < 0.8
    assert leakage_check(
        train, held_out, threshold=0.8, max_rate=LEAKAGE_MAX_RATE, label="alpha"
    ).passed
    check = leakage_check(
        train, held_out, threshold=LEAKAGE_THRESHOLD, max_rate=LEAKAGE_MAX_RATE, label="alpha"
    )
    assert not check.passed and check.evidence["threshold"] == LEAKAGE_THRESHOLD


def test_leakage_check_has_no_default_threshold() -> None:
    without_threshold: dict[str, Any] = {"max_rate": LEAKAGE_MAX_RATE, "label": "alpha"}
    with pytest.raises(TypeError):
        leakage_check([], [], **without_threshold)


def test_non_degeneracy_fails_on_a_condition_stuck_at_zero_or_one() -> None:
    ok = {"base|a": _rows(3, 0.0) + _rows(1, 1.0), "adapter:a|a|s1": _rows(3, 1.0) + _rows(1, 0.0)}
    assert non_degeneracy(ok).passed
    stuck = {**ok, "base|b": _rows(4, 0.0)}
    check = non_degeneracy(stuck)
    assert not check.passed and check.evidence["degenerate"] == ["base|b"]


def test_apparatus_holds_only_when_every_check_passed() -> None:
    assert apparatus_holds([Check("a", True), Check("b", True)])
    assert not apparatus_holds([Check("a", True), Check("b", False)])
    assert not apparatus_holds([]), "no checks run is not an apparatus that holds"


def test_closest_training_match_reports_similarity_per_held_out_example() -> None:
    """The threshold sweep reads these, so the similarity itself has to be right."""
    train = [_pair("t1", "value = compute(a, b)", "value = compute(a, b, c)")]
    held_out = [
        _pair("h1", "value = compute(a, b)", "value = compute(a, b, c)"),
        _pair("h2", "totally different code here", "and a different fix entirely"),
    ]
    matches = dict(closest_training_match(train, held_out))
    assert matches["h1"] == pytest.approx(1.0)
    assert matches["h2"] < 0.2


def test_the_closest_match_is_the_one_comparing_every_pair_finds() -> None:
    rng = random.Random(0)

    def rows(name: str, n: int) -> list[dict]:
        texts = [["".join(rng.choices("ab(", k=rng.randint(0, 9))) for _ in "xy"] for _ in range(n)]
        return [_pair(f"{name}{i}", *text) for i, text in enumerate(texts)]

    train = [*rows("t", 60), _pair("empty", "", ""), _pair("same", "ab(ab(", "ba(ba(")]
    held_out = [*rows("h", 60), _pair("e", "", ""), _pair("copy", "ab(ab(", "ba(ba(")]
    signature = {r["id"]: shingles(pair_text(r)) for r in (*train, *held_out)}
    every_pair = [
        (h["id"], max(jaccard(signature[h["id"]], signature[t["id"]]) for t in train))
        for h in held_out
    ]
    assert closest_training_match(train, held_out, chunk=7) == every_pair
    values = {similarity for _, similarity in every_pair}
    assert 1.0 in values and 0.0 in values and len(values) > 5


def test_closest_training_match_and_the_rate_agree() -> None:
    train = [_pair(f"t{i}", f"before {i}", f"after {i}") for i in range(5)]
    held_out = [_pair("h1", "before 2", "after 2"), _pair("h2", "unrelated", "entirely")]
    matches = closest_training_match(train, held_out)
    for threshold in (0.9, 0.7, 0.5, 0.3):
        expected = sum(1 for _, s in matches if s >= threshold) / len(held_out)
        assert near_duplicate_rate(train, held_out, threshold=threshold)[0] == pytest.approx(
            expected
        )


def test_an_empty_training_window_leaves_every_similarity_at_zero() -> None:
    assert [s for _, s in closest_training_match([], [_pair("h1", "a", "b")])] == [0.0]


@pytest.mark.parametrize("chunk", [1, 2, 3, 7, 1000])
def test_chunking_the_training_side_changes_no_similarity(chunk: int) -> None:
    """Memory bound only: every chunk size must give the same answer as one pass."""
    train = [
        _pair(f"t{i}", f"value = compute({i}, b)", f"value = compute({i}, b, c)") for i in range(7)
    ]
    held_out = [
        _pair("h1", "value = compute(3, b)", "value = compute(3, b, c)"),
        _pair("h2", "value = compute(9, z)", "value = compute(9, z, c)"),
        _pair("h3", "nothing alike at all", "nor this either"),
    ]
    reference = closest_training_match(train, held_out, chunk=1000)
    assert closest_training_match(train, held_out, chunk=chunk) == reference
    assert dict(reference)["h1"] == pytest.approx(1.0)


def _planted_run(
    verdict: str, *, tag: str = "-plantcode1.0", window: str = "dev", org: str = "openstack"
) -> dict[str, Any]:
    root = f"/data/corpus-partition-{org}-p2-n1850{tag}"
    return {
        "corpora": {
            half: {"source": f"train -> {window} windows under {root}/{half}/refined"}
            for half in (f"{org}-a", f"{org}-b")
        },
        "train_size": 1850,
        "verdict": {"verdict": verdict, "binding": {}},
        "results": {
            f"adapter:{org}-{own}|{org}-{half}|s1": _rows(3, 1.0) + _rows(1, 0.0)
            for own in "ab"
            for half in "ab"
        }
        | {f"base|{org}-a": _rows(4, 0.0)},
    }


def _check(run: dict[str, Any], org: str = "openstack"):
    return planted_convention(run, org=org, train_size=1850)


def test_planted_convention_passes_only_on_a_pass_at_the_registered_fraction() -> None:
    assert _check(_planted_run("pass")).passed
    assert not _check(_planted_run("mixed")).passed
    assert not _check(_planted_run("fail")).passed


@pytest.mark.parametrize(
    ("tag", "window"),
    [
        ("-plantcode0.5", "dev"),
        ("", "dev"),
        ("-plantcode1.0", "test"),
        ("-plant1.0", "dev"),
        ("-plantquotes1.0", "dev"),
        ("-plant0.5", "dev"),
    ],
    ids=[
        "weaker plant",
        "unplanted",
        "test window",
        "the marker at the dose",
        "the Python-only quote plant",
        "the marker, OpenStack's check 5 before 2026-11-16",
    ],
)
def test_planted_convention_refuses_a_run_that_is_not_the_registered_check(
    tag: str, window: str
) -> None:
    check = _check(_planted_run("pass", tag=tag, window=window))
    assert not check.passed and "reason" in check.evidence


def test_planted_convention_records_the_convention_and_dose_it_read() -> None:
    from sphragis.experiment.cells import PLANT_CONVENTION, PLANT_FRACTION

    evidence = _check(_planted_run("pass")).evidence
    assert (evidence["convention"], evidence["fraction"]) == (PLANT_CONVENTION, PLANT_FRACTION)
    assert evidence["conventions"] == ["code", "code"] and evidence["planted"] == ["1.0", "1.0"]


def test_qt_is_read_on_its_registered_marker_plant() -> None:
    """Qt's check 5 keeps the end-of-line marker at half its refinements (research log, 11-17)."""
    marker = _check(_planted_run("pass", tag="-plant0.5", org="qt"), org="qt")
    assert marker.passed
    assert (marker.evidence["convention"], marker.evidence["fraction"]) == ("marker", 0.5)
    code = _check(_planted_run("pass", org="qt"), org="qt")
    assert not code.passed and "not marker in every half" in code.evidence["reason"]
    assert not _check(_planted_run("pass", tag="-plant0.5")).passed


def test_an_organization_whose_ten_runs_were_never_read_has_no_check_5() -> None:
    """Item 4 registers a plant only on the organization's own ten runs (research log, 2026-11-16):
    one never read is refused, not read on another's plant; a named candidate is still read."""
    from sphragis.experiment.cells import PLANT_BY_ORG, PLANT_ORDER, registered_plant

    with pytest.raises(ValueError, match="llvm: no plant is registered as its check 5"):
        registered_plant("llvm")
    # The order fixed before any member's runs: δ's plant, then the marker. Qt's and .NET's are the
    # second, Apache's the first.
    assert PLANT_ORDER == (("code", 1.0), ("marker", 0.5))
    assert PLANT_BY_ORG["qt"] == PLANT_ORDER[1] and PLANT_BY_ORG["openstack"] == PLANT_ORDER[0]
    assert PLANT_BY_ORG["dotnet"] == PLANT_ORDER[1] and PLANT_BY_ORG["apache"] == PLANT_ORDER[0]
    with pytest.raises(ValueError, match="no plant is registered"):
        _check(_planted_run("pass", org="llvm"), org="llvm")
    candidate = planted_convention(
        _planted_run("pass", org="llvm"),
        org="llvm",
        train_size=1850,
        convention="code",
        fraction=1.0,
    )
    assert candidate.passed


@pytest.mark.parametrize("half", [{"convention": "code"}, {"fraction": 1.0}])
def test_a_candidate_plant_names_its_convention_and_fraction_together(half: dict) -> None:
    with pytest.raises(ValueError, match="together"):
        planted_convention(
            _planted_run("pass", org="apache"), org="apache", train_size=1850, **half
        )


def test_planted_convention_refuses_another_organizations_run() -> None:
    check = _check(_planted_run("pass", org="openstack"), org="wikimedia")
    assert not check.passed and "halves" in check.evidence["reason"]


def test_planted_convention_refuses_a_run_at_another_training_size() -> None:
    run = {**_planted_run("pass"), "train_size": 1900}
    assert not _check(run).passed


def test_planted_convention_needs_every_half_planted() -> None:
    run = _planted_run("pass")
    half = run["corpora"]["openstack-b"]
    half["source"] = half["source"].replace("-plantcode1.0", "")
    assert not _check(run).passed
    one_half = {**run, "corpora": {"openstack-a": run["corpora"]["openstack-a"]}}
    assert not _check(one_half).passed


def test_planted_convention_reads_adapter_arms_not_base_arms() -> None:
    """A base arm at zero is expected under the plant; a degenerate adapter arm is not."""
    run = _planted_run("pass")
    assert _check(run).passed, "base|openstack-a at zero must not fail the check"
    run["results"]["adapter:openstack-a|openstack-a|s1"] = _rows(4, 0.0)
    check = _check(run)
    assert not check.passed and "degenerate" in check.evidence["reason"]


def test_a_battery_holds_only_when_it_says_so_and_every_check_passed() -> None:
    from sphragis.experiment.neutral import battery_holds

    passed = {"name": "a", "passed": True}
    assert battery_holds({"apparatus_holds": True, "checks": [passed]})
    for battery in (
        None,
        {},
        {"apparatus_holds": True, "checks": []},
        {"apparatus_holds": False, "checks": [passed]},
        {"apparatus_holds": True, "checks": [passed, {"name": "b", "passed": False}]},
        {"apparatus_holds": "true", "checks": [passed]},
    ):
        assert not battery_holds(battery)


def test_a_rescored_run_reads_the_battery_beside_it(tmp_path) -> None:
    import json

    from sphragis.experiment.neutral import SCORED_IDENTITY, recorded_battery

    battery = {"apparatus_holds": True, "checks": []}
    identity = {key: [key] for key in SCORED_IDENTITY}
    (tmp_path / "rq1.json").write_text(json.dumps({**identity, "outcome_neutral": battery}))
    run = tmp_path / "likelihood.json"
    rescored = {**identity, "scored_from": "/elsewhere/rq1.json"}
    assert recorded_battery(rescored, run) == battery
    assert recorded_battery({**rescored, "seeds": [99]}, run) is None
    # A field absent from both is not a match.
    absent = {k: v for k, v in rescored.items() if k != "lora_rank"}
    (tmp_path / "rq1-absent.json").write_text(
        json.dumps(
            {k: v for k, v in identity.items() if k != "lora_rank"} | {"outcome_neutral": battery}
        )
    )
    assert recorded_battery({**absent, "scored_from": "/x/rq1-absent.json"}, run) is None
    assert recorded_battery({"scored_from": "/elsewhere/absent.json"}, run) is None
    assert recorded_battery({}, run) is None
    assert recorded_battery({"outcome_neutral": battery, "scored_from": "x"}, run) == battery
    (tmp_path / "broken.json").write_text("{not json")
    assert recorded_battery({**identity, "scored_from": "/x/broken.json"}, run) is None
    (tmp_path / "list.json").write_text("[]")
    assert recorded_battery({**identity, "scored_from": "/x/list.json"}, run) is None


def test_one_runs_check_2_withdraws_nothing_and_the_crossed_check_2_withdraws() -> None:
    """Check 2 is registered on the crossed interval over the cell's runs; each run's own is
    reported beside it (Stage 1 report, "Outcome-Neutral Tests")."""
    from sphragis.experiment.neutral import battery_holds, withdrawing_failures

    per_run = {"name": "positive_control:openstack-a|s1", "passed": False}
    passed = {"name": "manipulation:openstack-a|s1", "passed": True}
    battery = {"apparatus_holds": False, "checks": [per_run, passed]}
    assert battery_holds(battery)
    assert withdrawing_failures(battery, org="openstack") == []
    crossed = {"name": "positive_control_crossed:openstack", "passed": False}
    withdrawn = {"apparatus_holds": False, "checks": [crossed]}
    assert not battery_holds(withdrawn)
    assert withdrawing_failures(withdrawn, org="openstack") == [crossed["name"]]
    # A flag that disagrees with the checks it summarises is not read, either way round.
    assert not battery_holds({"apparatus_holds": True, "checks": [per_run, passed]})
    assert not battery_holds({"apparatus_holds": False, "checks": [passed]})
    # Every other check still holds the battery to its result.
    failed = {"name": "manipulation:openstack-a|s1", "passed": False}
    assert not battery_holds({"apparatus_holds": False, "checks": [per_run, failed]})


def test_a_planted_run_is_held_to_every_field_it_was_made_with() -> None:
    """A field left out of `made` would go unread, so leaving one out is an error."""
    run = {**_planted_run("pass"), **REGISTERED_MADE_WITH}
    made = {field: [value] for field, value in REGISTERED_MADE_WITH.items()}
    for field in made:
        some = {k: v for k, v in made.items() if k != field}
        with pytest.raises(ValueError, match="not every field"):
            planted_convention(run, org="openstack", train_size=1850, made=some)
        other = {**made, field: ["another"]}
        check = planted_convention(run, org="openstack", train_size=1850, made=other)
        assert not check.passed and not_check_5(check.evidence)
    assert planted_convention(run, org="openstack", train_size=1850, made=made).passed
