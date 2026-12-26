"""The granularity decomposition: the half-split contrast and the organization beyond it."""

from __future__ import annotations

import copy
import json
import random
from collections.abc import Callable
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Any

import pytest

from sphragis.corpus.github import GITHUB_ORGS
from sphragis.experiment import cells, decomposition, length
from sphragis.experiment.cells import (
    REGISTERED_METRIC,
    REGISTERED_SENSITIVITIES,
    require_sensitivities,
    require_test_read,
    same_calibration,
)
from sphragis.experiment.decomposition import (
    COPRIMARY_METRIC,
    FOREIGN_SOURCES,
    H2_ORGANIZATION,
    H2_PAIR,
    H2_POPULATION,
    MIN_RESAMPLES,
    ORGANIZATIONS,
    REPLICATION_CONFIDENCE,
    REPLICATION_FAMILY,
    SUMMED_CONFIDENCE,
    below_sesoi,
    cell_verdict,
    confirmatory_gate,
    decomposition_gate,
    design,
    detectable_effects,
    file_type_supplement,
    foreign_arm,
    halves,
    holm_levels,
    holm_steps,
    holm_verdicts,
    is_cpp,
    is_mixed,
    matched_clusters,
    matched_suffix,
    metric_sesoi,
    organization_clusters,
    project_clusters,
    read_intervals,
    reading,
    registered_read,
    replication,
    replication_gate,
    row_path,
    small_window,
    whole_hunk_supplement,
)
from sphragis.experiment.grid import EvalRun, run_id

SEEDS = (1, 2, 3)
N_CHANGES = 12
ORGS = ("openstack", "qt", "chromium")

# The sets the freeze commits registered, read before `_unfrozen` clears them for each test.
FROZEN_ADMITTED = decomposition.ADMITTED_ORGANIZATIONS
FROZEN_MEMBERS = decomposition.REPLICATION_MEMBERS


@pytest.fixture(autouse=True)
def _unfrozen(monkeypatch: pytest.MonkeyPatch) -> None:
    """The gates' logic is tested over fixture designs; a test that needs a frozen set sets it."""
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", None)
    monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", None)


# (trained half, evaluated half, seed, change index) -> exact match of both examples
Score = Callable[[str, str, int, int], float]


def _results(
    score: Score, orgs: tuple[str, ...] = ORGS, n_changes: int = N_CHANGES
) -> dict[str, list[dict[str, Any]]]:
    """Every adapter half scored on every half, two examples a change, all from C++ files; and
    every matched foreign arm (`foreign_arm`) scored on the window its sibling is matched for."""
    all_halves = [h for org in orgs for h in halves(org)]
    sources = sorted(set(FOREIGN_SOURCES) | set(orgs))
    arms = [(trained, window) for trained in all_halves for window in all_halves] + [
        (foreign_arm(source, sibling), window)
        for org in orgs
        for window, sibling in (halves(org), halves(org)[::-1])
        for source in sources
        if source != org
    ]
    return {
        run_id(EvalRun(f"adapter:{trained}", window, seed)): [
            {
                "id": f"{window}:{c}:{e}",
                "change_id": f"{window}-I{c}",
                "path": f"src/f{c}.cc",
                "exact_match": score(trained, window, seed, c),
            }
            for c in range(n_changes)
            for e in range(2)
        ]
        for trained, window in arms
        for seed in SEEDS
    }


def _org(half: str) -> str:
    """The organization an arm was trained on; a matched foreign arm's is its source."""
    if half.startswith("foreign-"):
        return half.split("-")[1]
    return half.rsplit("-", 1)[0]


def _by_relation(own: float, sibling: float, foreign: float) -> Score:
    """Each change right or wrong by a share: the first `share * N_CHANGES` changes are right."""

    def score(trained: str, window: str, seed: int, change: int) -> float:
        if trained == window:
            share = own
        elif _org(trained) == _org(window):
            share = sibling
        else:
            share = foreign
        return 1.0 if change < round(N_CHANGES * share) else 0.0

    return score


# A registered bound for every cell of every organization, at both Holm levels.
BOUND = 0.05
DETECTABLE = {
    name: {org: {0.975: BOUND, 0.95: BOUND} for org in ORGANIZATIONS} for name in ("H1", "H2")
}


def _gate(score: Score, admitted: tuple[str, ...] = ORGS, **kwargs: Any) -> dict[str, Any]:
    kwargs.setdefault("detectable", DETECTABLE)
    return decomposition_gate(
        _results(score, orgs=admitted),
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=MIN_RESAMPLES,
        admitted=admitted,
        **kwargs,
    )


# The contrasts themselves


def test_halves_are_the_placebo_split_names() -> None:
    assert halves("qt") == ("qt-a", "qt-b")


def test_project_clusters_keep_the_halves_apart_with_own_as_treatment() -> None:
    per_half = project_clusters(_results(_by_relation(0.75, 0.25, 0.25)), org="qt", seed=1)
    assert [{c.change_id.split("-I")[0] for c in h} for h in per_half] == [{"qt-a"}, {"qt-b"}]
    treatment = [v for h in per_half for c in h for v in c.treatment]
    control = [v for h in per_half for c in h for v in c.control]
    assert sum(treatment) / len(treatment) == pytest.approx(0.75)
    assert sum(control) / len(control) == pytest.approx(0.25)


def test_organization_clusters_average_the_foreign_halves_per_example() -> None:
    def score(trained: str, window: str, seed: int, change: int) -> float:
        return {"chromium-a": 1.0, "chromium-b": 0.0}.get(trained, 0.5)

    per_half = organization_clusters(_results(score), org="qt", foreign="chromium", seed=1)
    clusters = [c for h in per_half for c in h]
    assert len(clusters) == 2 * N_CHANGES, "each change once, not once per foreign half"
    assert all(v == 0.5 for c in clusters for v in c.control)


def test_a_change_in_both_halves_is_refused() -> None:
    results = _results(_by_relation(0.75, 0.25, 0.25))
    for seed in SEEDS:
        for trained in halves("qt"):
            key = run_id(EvalRun(f"adapter:{trained}", "qt-b", seed))
            results[key] = [
                {**r, "change_id": r["change_id"].replace("qt-b", "qt-a")} for r in results[key]
            ]
    with pytest.raises(ValueError, match="both halves"):
        project_clusters(results, org="qt", seed=1)


def test_a_duplicated_id_in_the_second_foreign_half_is_refused() -> None:
    results = _results(_by_relation(0.5, 0.5, 0.5))
    key = run_id(EvalRun("adapter:chromium-b", "qt-a", 1))
    results[key] = [*results[key], {**results[key][0], "exact_match": 0.0}]
    with pytest.raises(ValueError, match="foreign arm 1"):
        organization_clusters(results, org="qt", foreign="chromium", seed=1)


def test_foreign_halves_disagreeing_on_a_change_id_are_refused() -> None:
    results = _results(_by_relation(0.5, 0.5, 0.5))
    key = run_id(EvalRun("adapter:chromium-b", "qt-a", 1))
    results[key] = [{**r, "change_id": "BOGUS"} for r in results[key]]
    with pytest.raises(ValueError, match="different changes"):
        organization_clusters(results, org="qt", foreign="chromium", seed=1)


def test_a_missing_cell_names_the_adapter_and_window() -> None:
    results = _results(_by_relation(0.5, 0.5, 0.5))
    del results[run_id(EvalRun("adapter:chromium-b", "qt-a", 1))]
    with pytest.raises(ValueError, match="chromium-b adapter was not scored on qt-a"):
        organization_clusters(results, org="qt", foreign="chromium", seed=1)


# The registered cells


def test_admitting_all_three_tests_every_confirmatory_cell_and_nothing_else() -> None:
    outcome = _gate(_by_relation(0.75, 0.25, 0.25))
    h1 = outcome["per_org"]["H1"]
    h2 = outcome["per_org"]["H2"]
    assert {o for o, c in h1.items() if c["role"] == "confirmatory"} == set(ORGS)
    assert {(o, c["foreign"]) for o, c in h2.items() if c["role"] == "confirmatory"} == {
        ("qt", "chromium"),
        ("chromium", "qt"),
    }
    assert h2["openstack"]["role"] == "exploratory"


def test_an_exploratory_cell_never_decides_a_verdict() -> None:
    def score(trained: str, window: str, seed: int, change: int) -> float:
        # H2 holds for Qt and Chromium; OpenStack's sibling half loses to Qt.
        if _org(window) == "openstack" and _org(trained) == "openstack" and trained != window:
            return 0.0
        return _by_relation(0.75, 0.5, 0.25)(trained, window, seed, change)

    outcome = _gate(score)
    assert outcome["per_org"]["H2"]["openstack"]["verdicts"][0.975] != "supported"
    assert outcome["verdicts"]["H2"] == "pass"


def test_admitting_openstack_and_qt_without_a_foreign_source_tests_h1_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _registered_source(monkeypatch, None)  # no source registered: H2 has no confirmatory cell
    admitted = ("openstack", "qt")
    results = _results(_by_relation(0.75, 0.25, 0.25), orgs=admitted)
    outcome = decomposition_gate(
        results,
        admitted=admitted,
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=1_000,
        detectable=DETECTABLE,
    )
    assert outcome["holm_levels"] == [0.95]
    assert set(outcome["verdicts"]) == {"H1"}
    assert outcome["reading"] == "within-half"
    assert all(c["role"] == "exploratory" for c in outcome["per_org"]["H2"].values())


def test_the_gate_refuses_an_unregistered_seed_count() -> None:
    with pytest.raises(ValueError, match="odd number"):
        decomposition_gate(
            _results(_by_relation(0.75, 0.25, 0.25)),
            admitted=ORGS,
            seeds=(1, 2),
            bootstrap_seed=0,
            resamples=MIN_RESAMPLES,
            detectable=DETECTABLE,
        )


def test_the_gate_refuses_too_few_resamples() -> None:
    with pytest.raises(ValueError, match="resamples"):
        decomposition_gate(
            _results(_by_relation(0.75, 0.25, 0.25)),
            admitted=ORGS,
            seeds=SEEDS,
            bootstrap_seed=0,
            resamples=40,
            detectable=DETECTABLE,
        )


# The registered rule over admitted organizations


def test_the_registration_order_and_h2_pair_are_what_the_spec_says() -> None:
    assert ORGANIZATIONS == ("openstack", "wikimedia", "qt", "chromium")
    assert H2_PAIR == ("qt", "chromium")


_OPTIONAL = ("wikimedia", "qt", "chromium")

# Every admitted subset containing openstack, keyed by which of the other three are admitted.
_TRUTH_TABLE: dict[frozenset[str], dict[str, tuple[Any, ...]]] = {
    frozenset(): {
        "H1": ("openstack",),
        "H2": (),
        "exploratory_h2": (),
    },
    frozenset({"wikimedia"}): {
        "H1": ("openstack", "wikimedia"),
        "H2": (),
        "exploratory_h2": (("openstack", "wikimedia"), ("wikimedia", "openstack")),
    },
    frozenset({"qt"}): {
        "H1": ("openstack", "qt"),
        "H2": (),
        "exploratory_h2": (("openstack", "qt"), ("qt", "openstack")),
    },
    frozenset({"chromium"}): {
        "H1": ("openstack", "chromium"),
        "H2": (),
        "exploratory_h2": (("openstack", "chromium"), ("chromium", "openstack")),
    },
    frozenset({"wikimedia", "qt"}): {
        "H1": ("openstack", "wikimedia", "qt"),
        "H2": (),
        "exploratory_h2": (
            ("openstack", "wikimedia"),
            ("wikimedia", "openstack"),
            ("qt", "openstack"),
        ),
    },
    frozenset({"wikimedia", "chromium"}): {
        "H1": ("openstack", "wikimedia", "chromium"),
        "H2": (),
        "exploratory_h2": (
            ("openstack", "wikimedia"),
            ("wikimedia", "openstack"),
            ("chromium", "openstack"),
        ),
    },
    frozenset({"qt", "chromium"}): {
        "H1": ("openstack", "qt", "chromium"),
        "H2": (("qt", "chromium"), ("chromium", "qt")),
        "exploratory_h2": (("openstack", "qt"),),
    },
    frozenset({"wikimedia", "qt", "chromium"}): {
        "H1": ("openstack", "wikimedia", "qt", "chromium"),
        "H2": (("qt", "chromium"), ("chromium", "qt")),
        "exploratory_h2": (("openstack", "wikimedia"), ("wikimedia", "openstack")),
    },
}


@pytest.mark.parametrize(
    "optional",
    [frozenset(c) for n in range(len(_OPTIONAL) + 1) for c in combinations(_OPTIONAL, n)],
    ids=lambda s: "+".join(sorted(s)) or "openstack-only",
)
def test_design_matches_the_registered_rule_for_every_admitted_subset(
    optional: frozenset[str],
) -> None:
    expected = _TRUTH_TABLE[optional]
    outcome = design({"openstack", *optional})
    assert outcome["H1"] == expected["H1"]
    assert outcome["H2"] == expected["H2"]
    assert outcome["exploratory_h2"] == expected["exploratory_h2"]
    assert outcome["admitted"] == expected["H1"]


def test_design_refuses_an_unknown_organization() -> None:
    with pytest.raises(ValueError, match="unknown organization"):
        design(["openstack", "gitlab"])


def test_design_refuses_a_duplicate() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        design(["openstack", "qt", "qt"])


def test_design_refuses_an_admitted_set_without_openstack() -> None:
    with pytest.raises(ValueError, match="openstack"):
        design(["qt", "chromium"])


def test_design_orders_by_registration_order_never_input_order() -> None:
    expected = ("openstack", "qt", "chromium")
    assert design(["chromium", "qt", "openstack"])["H1"] == expected
    assert design(("qt", "openstack", "chromium"))["H1"] == expected
    assert design({"chromium", "qt", "openstack"})["H1"] == expected
    assert design(frozenset({"chromium", "openstack"}))["H1"] == ("openstack", "chromium")


def test_design_refuses_a_replication_member() -> None:
    with pytest.raises(ValueError, match="unknown organization"):
        design(["openstack", "apache"])


def test_the_foreign_sources_are_registered_in_order() -> None:
    assert H2_ORGANIZATION == "qt"
    assert FOREIGN_SOURCES == ("chromium", "fuchsia", "aosp")


@pytest.mark.parametrize("source", FOREIGN_SOURCES)
def test_without_the_pair_qt_is_read_against_its_foreign_source(source: str) -> None:
    outcome = design(("openstack", "wikimedia", "qt"), source)
    assert outcome["H2"] == (("qt", source),)
    assert outcome["foreign_source"] == source
    assert outcome["h2_population"] == "cpp"
    assert outcome["exploratory_h2"] == (("openstack", "wikimedia"), ("wikimedia", "openstack"))


def test_the_pair_reads_both_ways_with_no_single_source() -> None:
    admitted = ("openstack", "qt", "chromium")
    assert design(admitted) == design(admitted, "chromium")
    # Each cell's foreign side is the other organization, so the design names no one source.
    assert design(admitted)["foreign_source"] is None
    assert design(admitted)["H2"] == (("qt", "chromium"), ("chromium", "qt"))
    with pytest.raises(ValueError, match="H2 is that pair"):
        design(admitted, "aosp")


def test_no_h2_cell_has_no_source_or_population() -> None:
    outcome = design(("openstack", "qt"))
    assert outcome["H2"] == ()
    assert outcome["foreign_source"] is None
    assert outcome["h2_population"] is None


@pytest.mark.parametrize(
    ("admitted", "source", "match"),
    [
        (("openstack", "qt"), "lineageos", "unknown foreign source"),
        (("openstack", "qt"), "qt", "unknown foreign source"),
        (("openstack", "wikimedia"), "fuchsia", "needs qt admitted"),
    ],
)
def test_design_refuses_a_foreign_source_it_cannot_read(
    admitted: tuple[str, ...], source: str, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        design(admitted, source)


def test_a_matched_foreign_arm_is_named_by_its_source_and_sibling() -> None:
    assert foreign_arm("aosp", "qt-b") == "foreign-aosp-for-qt-b"
    with pytest.raises(ValueError, match="hyphen"):
        foreign_arm("x-y", "qt-b")


def test_matched_clusters_take_each_halfs_own_matched_arm() -> None:
    def score(trained: str, window: str, seed: int, change: int) -> float:
        if trained == foreign_arm("fuchsia", "qt-b"):
            return 0.0
        if trained == foreign_arm("fuchsia", "qt-a"):
            return 0.5
        return 1.0

    results = _results(score, orgs=("openstack", "qt"))
    first, second = matched_clusters(results, org="qt", source="fuchsia", seed=1)
    assert {sum(c.control) for c in first} == {0.0}
    assert {sum(c.control) for c in second} == {1.0}
    with pytest.raises(ValueError, match="foreign"):
        matched_clusters(results, org="qt", source="qt", seed=1)


def test_h2_withdrawn_leaves_no_confirmatory_cell() -> None:
    for admitted, source in (
        (("openstack", "qt"), "aosp"),
        (("openstack", "qt", "chromium"), None),
    ):
        outcome = design(admitted, source, h2_withdrawn=True)
        assert outcome["H2"] == ()
        assert outcome["foreign_source"] is None
        assert ("qt", "openstack") in outcome["exploratory_h2"]


def test_matched_clusters_refuse_a_missing_arm_a_shared_change_and_a_duplicate_id() -> None:
    results = _results(_by_relation(0.75, 0.5, 0.25), orgs=("openstack", "qt"))
    arm = run_id(EvalRun(f"adapter:{foreign_arm('fuchsia', 'qt-b')}", "qt-a", 1))
    missing = {k: v for k, v in results.items() if k != arm}
    with pytest.raises(ValueError, match="matched foreign arm"):
        matched_clusters(missing, org="qt", source="fuchsia", seed=1)
    shared = {k: [dict(r) for r in v] for k, v in results.items()}
    for key, rows in shared.items():
        if "|qt-b|" in key:
            rows[0]["change_id"] = "qt-a-I0"
    with pytest.raises(ValueError, match="both halves"):
        matched_clusters(shared, org="qt", source="fuchsia", seed=1)
    duplicated = dict(results)
    duplicated[arm] = [*results[arm], results[arm][0]]
    with pytest.raises(ValueError, match="repeats example ids"):
        matched_clusters(duplicated, org="qt", source="fuchsia", seed=1)


def _registered_source(monkeypatch: pytest.MonkeyPatch, source: str | None) -> None:
    monkeypatch.setattr(decomposition, "FOREIGN_SOURCE", source)


def test_qt_without_chromium_is_tested_on_both_hypotheses_against_its_registered_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _registered_source(monkeypatch, "fuchsia")
    admitted = ("openstack", "qt")
    outcome = _gate(_by_relation(0.75, 0.5, 0.25), admitted=admitted)
    assert outcome["holm_levels"] == [0.975, 0.95]
    assert outcome["verdicts"] == {"H1": "pass", "H2": "pass"}
    assert outcome["per_org"]["H2"]["qt"]["foreign"] == "fuchsia"
    assert outcome["per_org"]["H2"]["openstack"]["role"] == "exploratory"


def test_the_registered_source_applies_only_with_qt_admitted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _registered_source(monkeypatch, "aosp")
    outcome = _gate(_by_relation(0.75, 0.5, 0.25), admitted=("openstack", "wikimedia"))
    assert set(outcome["verdicts"]) == {"H1"}


def test_a_registered_source_other_than_chromium_is_refused_with_the_pair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _registered_source(monkeypatch, "fuchsia")
    with pytest.raises(ValueError, match="H2 is that pair"):
        _gate(_by_relation(0.75, 0.5, 0.25))
    _registered_source(monkeypatch, "chromium")
    assert _gate(_by_relation(0.75, 0.5, 0.25))["design"] == design(ORGS)


def test_a_withdrawn_h2_is_read_as_h1_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    _registered_source(monkeypatch, "aosp")
    monkeypatch.setattr(decomposition, "H2_WITHDRAWN", "foreign pool over check 4")
    outcome = _gate(_by_relation(0.75, 0.5, 0.25), admitted=("openstack", "qt"))
    assert set(outcome["verdicts"]) == {"H1"}
    assert outcome["holm_levels"] == [0.95]


def test_rows_of_organizations_h2_does_not_read_need_no_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _registered_source(monkeypatch, "fuchsia")
    admitted = ("openstack", "qt")
    results = _results(_by_relation(0.75, 0.5, 0.25), orgs=admitted)
    for key, rows in results.items():
        if "|openstack-" in key:
            for row in rows:
                del row["path"]
    outcome = decomposition_gate(
        results,
        admitted=admitted,
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=MIN_RESAMPLES,
        detectable=DETECTABLE,
    )
    assert outcome["verdicts"] == {"H1": "pass", "H2": "pass"}


def test_a_mistyped_registered_source_is_refused_even_without_qt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _registered_source(monkeypatch, "Fuchsia")
    with pytest.raises(ValueError, match="registered FOREIGN_SOURCE"):
        _gate(_by_relation(0.75, 0.5, 0.25), admitted=("openstack", "wikimedia"))


def test_the_confirmatory_gate_needs_qts_reads_while_its_source_makes_h2_confirmatory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", ("openstack", "qt"))
    _registered_source(monkeypatch, "fuchsia")
    with pytest.raises(ValueError, match=r"no reports for \['openstack', 'qt'\]"):
        confirmatory_gate({}, simulations={}, coprimary={}, coprimary_simulations={})


def test_a_whole_hunk_cell_keeps_its_estimate_when_its_cpp_share_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _registered_source(monkeypatch, "fuchsia")
    admitted = ("openstack", "qt")
    results = _results(_by_relation(0.75, 0.5, 0.25), orgs=admitted)
    for key, rows in results.items():
        if "|qt-a|" in key:
            for row in rows:
                del row["path"]
    outcome = whole_hunk_supplement(
        results, admitted=admitted, seeds=SEEDS, bootstrap_seed=0, resamples=MIN_RESAMPLES
    )
    qt = outcome["cells"]["qt"]
    assert "estimate" in qt and "cpp_share" not in qt
    assert "carries no path" in qt["cpp_share_error"]


def test_the_frozen_source_sets_the_holm_levels_qt_is_read_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", ("openstack", "qt"))
    _registered_source(monkeypatch, None)
    assert registered_read("qt")["levels"] == [0.95]
    _registered_source(monkeypatch, "aosp")
    assert registered_read("qt")["levels"] == [0.975, 0.95]


def test_replication_orders_members_and_reports_the_rest_as_not_collected() -> None:
    family = replication(["grafana", "apache"])
    assert family["members"] == ("apache", "grafana")
    assert family["not_collected"] == ("llvm", "dotnet")
    assert replication([])["not_collected"] == REPLICATION_FAMILY


@pytest.mark.parametrize(
    ("members", "match"),
    [
        (["apache", "openstack"], "unknown organization"),
        (["apache", "openjdk"], "unknown organization"),
        (["llvm", "llvm"], "duplicate"),
    ],
)
def test_replication_refuses_a_gerrit_late_or_repeated_member(members: list, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        replication(members)


# A development pilot's spread targets, as both its report and its simulation record them.
_CALIBRATION = {
    "pilot_lower_90": 0.010,
    "pilot_estimate": 0.012,
    "sizing_bound_90": 0.015,
    "pilot_upper_99": 0.020,
}


#: The GitHub family's fixtures stand for members whose check 5 is registered by their own ten runs.
#: The tests register the code plant for each, whatever `cells` registers: .NET's is the marker, and
#: LLVM and the made-up `o` have none.
_FIXTURE_PLANTS = {
    org: (cells.PLANT_CONVENTION, cells.PLANT_FRACTION) for org in ("apache", "llvm", "dotnet", "o")
}


def _plant(org: str) -> tuple[str, float]:
    return {**cells.PLANT_BY_ORG, **_FIXTURE_PLANTS}[org]


@pytest.fixture(autouse=True)
def _fixture_members_registered(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cells, "PLANT_BY_ORG", {**cells.PLANT_BY_ORG, **_FIXTURE_PLANTS})


#: What a test read's report states when every example fits the model.
_NONE_LEFT_OUT = length.stated(length.LeftOut((), length.RECORDED))[length.KEY]


def _replication_cell(
    low: float,
    high: float,
    p: float,
    *,
    bound: float | None = 0.03,
    resamples: int = 10_000,
    org: str = "apache",
    changes: int = 2_000,
) -> dict:
    """A member's test-window report as `partition_pilot.py --replication` writes it."""
    return {
        "org": org,
        "changes": changes,
        "estimate": (low + high) / 2,
        "levels": [REPLICATION_CONFIDENCE],
        "intervals": {REPLICATION_CONFIDENCE: {"low": low, "high": high}},
        "p_one_sided": p,
        # Two runs 0.001 apart: a per-run spread well inside the sizing bound, 0.015.
        "per_run": [(low + high) / 2 - 0.0005, (low + high) / 2 + 0.0005],
        "resamples": resamples,
        "bounds": {REPLICATION_CONFIDENCE: bound},
        "window": "test",
        "lora_rank": 32,
        "planted_convention": {
            "passed": True,
            **dict(zip(("convention", "fraction"), _plant(org), strict=True)),
            length.KEY: _NONE_LEFT_OUT,
        },
        "run_files": ["run-1.json"],
        "outcome_neutral_runs": [{"file": "run-1.json", "recorded": True, "holds": True}],
        length.KEY: _NONE_LEFT_OUT,
        "metric": "logprob_per_token",
        # Every registered sensitivity, read as partition_pilot.py --without writes them.
        # Read at every level any test read uses here, so a fixture serves either gate.
        "without": {
            name: {
                "listed": 0,
                "removed": 0,
                "estimate": (low + high) / 2,
                "intervals": {
                    c: {"low": low, "high": high} for c in (REPLICATION_CONFIDENCE, 0.95, 0.975)
                },
            }
            for name in REGISTERED_SENSITIVITIES
        },
        "runs": 24,
        # Outcome-neutral check 2, crossed over the read's runs, as partition_pilot.py writes it.
        "positive_control": {
            "name": f"positive_control_crossed:{org}",
            "passed": True,
            "evidence": {
                "runs": 24,
                "metric": "logprob_per_token",
                "confidence": 0.95,
                "low": 0.1,
            },
        },
        "k_from": {
            "kind": "k_coverage",
            "metric": "logprob_per_token",
            "file": f"k-coverage-{org}-likelihood.json",
            "org": org,
            "runs": 24,
            "spread_targets": _CALIBRATION,
            "planned_changes": 2_000,
            "refused_changes": None,
        },
        "sensitivity": {
            "metric": "logprob_per_token",
            "org": org,
            "refused_changes": None,
            "cells": 1,
            "runs": 24,
            "spread_target": "sizing_bound_90",
            "spread_targets": _CALIBRATION,
            "planned_changes": 2_000,
        },
        "bootstrap_seed": 7,
    }


def _sim(
    bound: Any, org: str = "apache", *, runs: int = 24, by_level: Any = None, planned: int = 2_000
) -> dict:
    """A member's partition-simulation artifact, its bound at the registered target and one cell."""
    levels = by_level or {"0.975": {"by_cells": {"1": {"minimum_detectable_effect": bound}}}}
    return {
        "org": org,
        "runs": runs,
        "planned_changes": planned,
        "spread_targets": _CALIBRATION,
        "by_target": {"sizing_bound_90": {"by_level": levels}},
    }


@pytest.fixture
def frozen(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    def freeze(*members: str) -> None:
        monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", members)

    return freeze


def test_replication_gate_reads_each_member_and_the_partial_conjunction(frozen) -> None:
    frozen("dotnet", "llvm", "apache")
    cells = {
        "apache": _replication_cell(0.02, 0.05, 0.0001),
        "llvm": _replication_cell(-0.004, 0.006, 0.3, bound=0.008, org="llvm"),
        "dotnet": _replication_cell(0.005, 0.03, 0.002, org="dotnet"),
    }
    simulations = {
        "apache": _sim(0.03),
        "llvm": _sim(0.008, "llvm"),
        "dotnet": _sim(0.03, "dotnet"),
    }
    out = replication_gate(cells, simulations=simulations)
    assert out["members"] == ("apache", "llvm", "dotnet")
    assert out["not_collected"] == ("grafana",)
    assert {o: c["verdict"] for o, c in out["cells"].items()} == {
        "apache": "supported",
        "llvm": "bounded",
        "dotnet": "supported",
    }
    assert out["cells"]["llvm"]["bound"] == 0.008
    assert out["cells"]["apache"]["meaningful"] and not out["cells"]["dotnet"]["meaningful"]
    # The four outcomes, reported for every cell (Lakens 2017).
    assert {o: c["four_way"] for o, c in out["cells"].items()} == {
        "apache": "supported",
        "llvm": "bounded",
        "dotnet": "supported",
    }
    # Adjusted: 3 * 0.0001, then 2 * 0.002, then 0.3: r = 2 at 0.0125.
    assert out["partial_conjunction"]["alpha"] == pytest.approx(0.0125)
    assert out["partial_conjunction"]["at_least"] == 2


def test_the_replication_gate_reads_bounded_against_the_sesoi_not_the_simulated_bound(
    frozen,
) -> None:
    frozen("llvm")
    # Above the simulated bound, below the SESOI (0.0161 on the registered metric).
    cells = {"llvm": _replication_cell(-0.004, 0.012, 0.3, bound=0.008, org="llvm")}
    out = replication_gate(cells, simulations={"llvm": _sim(0.008, "llvm")})
    assert out["cells"]["llvm"]["verdict"] == "bounded"


def test_a_replication_cell_below_the_sesoi_says_so_and_a_calibrated_k_is_refused(
    frozen,
) -> None:
    frozen("apache")
    cells = {"apache": _replication_cell(0.002, 0.012, 0.0001, bound=0.008)}
    out = replication_gate(cells, simulations={"apache": _sim(0.008)})
    assert out["cells"]["apache"]["four_way"] == "supported, below SESOI"
    cells["apache"]["k_from"] |= {"calibrated": True, "critical_p": {"0.975": 0.01}}
    cells["apache"]["sensitivity"]["calibrated"] = True
    with pytest.raises(ValueError, match="never calibrated"):
        replication_gate(cells, simulations={"apache": _sim(0.008)})


def test_the_frozen_members_are_the_registered_plans() -> None:
    # The registered Stage 1 plan (OSF jhnva, Table II): Apache and .NET qualify, LLVM and
    # Grafana do not.
    assert FROZEN_MEMBERS == ("apache", "dotnet")
    assert replication(FROZEN_MEMBERS)["not_collected"] == ("llvm", "grafana")


def test_the_frozen_admitted_organizations_are_the_registered_plans() -> None:
    # The registered Stage 1 plan: H1 on OpenStack, Wikimedia and Qt, H2 on Qt against Chromium,
    # which is a foreign pool and not admitted.
    assert FROZEN_ADMITTED == ("openstack", "wikimedia", "qt")
    spec = decomposition.registered_design(FROZEN_ADMITTED)
    assert spec["H1"] == ("openstack", "wikimedia", "qt")
    assert [tuple(cell) for cell in spec["H2"]] == [("qt", "chromium")]


def test_the_frozen_sets_fix_every_registered_read(monkeypatch: pytest.MonkeyPatch) -> None:
    # Under the real sets: six H1 tests (three organizations, two co-primary scores) at Holm's
    # two levels, H2's two on Qt against Chromium at K = 40, each member one cell at 97.5%.
    assert FROZEN_ADMITTED is not None and FROZEN_MEMBERS is not None
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", FROZEN_ADMITTED)
    monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", FROZEN_MEMBERS)
    for org in FROZEN_ADMITTED:
        read = registered_read(org)
        assert (read["levels"], read["cells"], read["cluster_unit"]) == ([0.975, 0.95], 6, "chain")
    h2 = registered_read("qt", hypothesis="H2")
    assert (h2["levels"], h2["cells"], h2["cell"], h2["runs"]) == (
        [0.975, 0.95],
        2,
        ["H2", "chromium"],
        40,
    )
    for org in FROZEN_MEMBERS:
        read = registered_read(org)
        assert (read["levels"], read["cells"], read["cluster_unit"]) == ([0.975], 1, "change")
    for outside in ("chromium", "llvm", "grafana"):
        with pytest.raises(ValueError, match="frozen"):
            registered_read(outside)


def test_replication_gate_refuses_to_read_before_the_members_are_frozen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", None)
    with pytest.raises(ValueError, match="not frozen"):
        replication_gate({}, simulations={})


def test_replication_gate_reads_a_report_and_simulation_back_from_json(frozen) -> None:
    frozen("llvm")
    cell = _replication_cell(-0.004, 0.006, 0.3, bound=0.008, org="llvm")
    loaded = json.loads(
        json.dumps({"cells": {"llvm": cell}, "sims": {"llvm": _sim(0.008, "llvm")}})
    )
    out = replication_gate(loaded["cells"], simulations=loaded["sims"])
    assert out["cells"]["llvm"]["verdict"] == "bounded"


def test_an_empty_family_has_no_partial_conjunction(frozen) -> None:
    frozen()
    out = replication_gate({}, simulations={})
    assert out["cells"] == {} and out["partial_conjunction"] is None
    assert out["not_collected"] == REPLICATION_FAMILY


def test_a_frozen_member_outside_the_family_is_refused(frozen) -> None:
    frozen("apache", "openjdk")
    with pytest.raises(ValueError, match="unknown organization"):
        replication_gate({}, simulations={})


_GOOD = _replication_cell(0.01, 0.02, 0.001)
_CHECK_5 = {k: v for k, v in _GOOD["planted_convention"].items() if k != length.KEY}
_SIM = {"apache": _sim(0.03)}


@pytest.mark.parametrize(
    ("cells", "simulations", "match"),
    [
        ({"apache": _GOOD, "llvm": _GOOD}, _SIM, "cells for organization"),
        ({"apache": _GOOD, "openstack": _GOOD}, _SIM, "cells for organization"),
        ({"apache": _GOOD}, {**_SIM, "grafana": _sim(0.03, "grafana")}, "simulations for organ"),
        ({}, _SIM, "no cells for"),
        ({"apache": _GOOD}, {}, "no simulations for"),
        ({"apache": _GOOD}, {"apache": 0.03}, "not the one its cell was read under"),
        ({"apache": _GOOD}, {"apache": _sim(0.03, "openstack")}, "not the one its cell"),
        ({"apache": _GOOD}, {"apache": _sim(0.03, runs=40)}, "not the one its cell"),
        ({"apache": _GOOD}, {"apache": _sim(0.03, planned=1_999)}, "not the one its cell"),
        (
            {"apache": _GOOD},
            {"apache": _sim(0.03, by_level={"0.95": {"by_cells": {}}})},
            "apache: simulation: no bound at level",
        ),
        (
            {"apache": _GOOD},
            {"apache": _sim(0.03, by_level={"0.975": {"by_cells": {"3": {}}}})},
            "apache: simulation: no bound for 1",
        ),
        (
            {"apache": _GOOD},
            {"apache": _sim(0.03, by_level={"0.975": {}, 0.975: {}})},
            "apache: simulation: two keys name level",
        ),
        ({"apache": _GOOD}, {"apache": _sim(float("nan"))}, "no registered detectable effect"),
        ({"apache": _GOOD}, {"apache": _sim(None)}, "no registered detectable effect"),
        ({"apache": _GOOD}, {"apache": _sim(True)}, "no registered detectable effect"),
        ({"apache": _GOOD}, {"apache": _sim(0.0)}, "no registered detectable effect"),
        ({"apache": _GOOD}, {"apache": _sim(-0.3)}, "no registered detectable effect"),
        (
            {"apache": _replication_cell(0.01, 0.02, 0.001, bound=None)},
            _SIM,
            "computed under bound None",
        ),
        (
            {"apache": _replication_cell(0.01, 0.02, 0.001, bound=0.05)},
            _SIM,
            "computed under bound 0.05",
        ),
        (
            {"apache": _replication_cell(0.01, 0.02, 0.001, resamples=80)},
            _SIM,
            "at least 1000 resamples",
        ),
        (
            {"apache": _replication_cell(0.01, 0.02, 0.001, resamples=1_010)},
            _SIM,
            "between draws",
        ),
        (
            {"apache": _GOOD | {"intervals": {0.95: {"low": 0.0, "high": 1.0}}}},
            _SIM,
            "no interval at 0.975",
        ),
        ({"apache": _replication_cell(0.01, 0.02, 0.5)}, _SIM, "disagree"),
        ({"apache": _replication_cell(-0.01, 0.02, 0.001)}, _SIM, "disagree"),
        (
            {"apache": {k: v for k, v in _GOOD.items() if k != "resamples"}},
            _SIM,
            r"apache: the cell has no \['resamples'\]",
        ),
        ({"apache": _replication_cell(0.01, 0.02, 0.001, org="llvm")}, _SIM, "computed for 'llvm'"),
        ({"apache": _GOOD | {"bounds": []}}, _SIM, "apache: bounds:"),
        ({"apache": _GOOD | {"window": "development"}}, _SIM, "development window"),
        ({"apache": _GOOD | {"planted_convention": {"passed": False}}}, _SIM, "check 5"),
        # Check 5 is the code-level plant at f = 1.0 (registered 2026-11-16), not the marker,
        # outside Qt (`test_qt_check_5_is_the_marker_plant`).
        (
            {
                "apache": _GOOD
                | {"planted_convention": {"passed": True, "convention": "marker", "fraction": 0.5}}
            },
            _SIM,
            "check 5 planted 'marker' at 0.5, registered 'code' at 1.0",
        ),
        (
            {
                "apache": _GOOD
                | {"planted_convention": {"passed": True, "convention": "code", "fraction": 0.5}}
            },
            _SIM,
            "check 5 planted 'code' at 0.5",
        ),
        ({"apache": _GOOD | {"planted_convention": None}}, _SIM, "check 5 did not pass"),
        (
            {"apache": _GOOD | {"outcome_neutral_runs": [{"file": "run-1.json", "holds": False}]}},
            _SIM,
            "outcome-neutral battery",
        ),
        ({"apache": _GOOD | {"outcome_neutral_runs": []}}, _SIM, "outcome-neutral battery"),
        # The count of examples too long for the model: absent, unknown, or not what it lists.
        (
            {"apache": {k: v for k, v in _GOOD.items() if k != length.KEY}},
            _SIM,
            "apache: no count of the examples left out",
        ),
        ({"apache": _GOOD | {length.KEY: None}}, _SIM, "apache: no count of the examples left out"),
        (
            {"apache": _GOOD | length.stated(None)},
            _SIM,
            "apache: the count of the examples left out for length is unknown",
        ),
        (
            {"apache": _GOOD | {"planted_convention": _CHECK_5 | length.stated(None)}},
            _SIM,
            "apache's check 5 run: the count of the examples left out for length is unknown",
        ),
        (
            {"apache": _GOOD | {"planted_convention": _CHECK_5}},
            _SIM,
            "apache's check 5 run: no count of the examples left out",
        ),
        (
            {"apache": _GOOD | {length.KEY: _NONE_LEFT_OUT | {"count": 2}}},
            _SIM,
            "apache: left out for length: counts 2 of 0",
        ),
        ({"apache": _GOOD | {"run_files": {"run-1.json": 1}}}, _SIM, "outcome-neutral battery"),
        (
            {"apache": _GOOD | {"run_files": ["run-1.json", "run-2.json"]}},
            _SIM,
            "outcome-neutral battery",
        ),
        (
            {
                "apache": _GOOD
                | {"intervals": {**_GOOD["intervals"], 0.95: {"low": 0.0, "high": 0.01}}}
            },
            _SIM,
            "intervals are not at the levels it records",
        ),
        ({"apache": _GOOD | {"levels": [0.975, 0.95]}}, _SIM, "read at levels"),
        ({"apache": _GOOD | {"estimate": float("nan")}}, _SIM, "estimate"),
        ({"apache": _GOOD | {"k_from": None}}, _SIM, "K are not from"),
        # K from the pilot's own sizing, not from the coverage rule.
        (
            {"apache": _GOOD | {"k_from": {**_GOOD["k_from"], "kind": "pilot"}}},
            _SIM,
            "not its K coverage artifact",
        ),
        # A score, a K or a bound made on another metric than the registered one.
        ({"apache": {k: v for k, v in _GOOD.items() if k != "metric"}}, _SIM, "read is on exact"),
        (
            {"apache": _GOOD | {"k_from": {**_GOOD["k_from"], "metric": "exact_match"}}},
            _SIM,
            "k_from is on exact_match",
        ),
        (
            {"apache": _GOOD | {"sensitivity": {**_GOOD["sensitivity"], "metric": "logprob"}}},
            _SIM,
            "sensitivity is on logprob, registered logprob_per_token",
        ),
        (
            {"apache": _GOOD | {"k_from": {**_GOOD["k_from"], "org": "openstack"}}},
            _SIM,
            "K are not from its own k_from",
        ),
        (
            {"apache": _GOOD | {"k_from": {**_GOOD["k_from"], "runs": 16}}},
            _SIM,
            "k_from is at K = 16",
        ),
        (
            {"apache": _GOOD | {"sensitivity": {**_GOOD["sensitivity"], "org": "openstack"}}},
            _SIM,
            "bounds are not from its own sensitivity",
        ),
        (
            {"apache": _GOOD | {"sensitivity": {**_GOOD["sensitivity"], "runs": 40}}},
            _SIM,
            "sensitivity is at K = 40",
        ),
        (
            {"apache": _GOOD | {"sensitivity": {**_GOOD["sensitivity"], "cells": 3}}},
            _SIM,
            "bounds at cells 3, registered 1",
        ),
        (
            {"apache": _GOOD | {"sensitivity": {**_GOOD["sensitivity"], "spread_target": "x"}}},
            _SIM,
            "bounds at spread_target 'x'",
        ),
        ({"apache": _GOOD | {"bootstrap_seed": 8}}, _SIM, "registered 10000"),
        (
            {"apache": _replication_cell(0.01, 0.02, 0.001, resamples=1_040)},
            _SIM,
            "registered 10000",
        ),
        (
            {"apache": _GOOD},
            {"apache": _sim(0.03) | {"spread_targets": {**_CALIBRATION, "pilot_estimate": 0.5}}},
            "not the one its cell",
        ),
        (
            {
                "apache": _GOOD
                | {"k_from": {**_GOOD["k_from"], "spread_targets": {"pilot_estimate": 0.012}}}
            },
            _SIM,
            "calibrated on another pilot than K's",
        ),
        ({"apache": _GOOD | {"levels": None}}, _SIM, "not a list of levels"),
        ({"apache": _GOOD | {"levels": ["x"]}}, _SIM, "apache: 'x' is not a confidence level"),
        ({"apache": _GOOD | {"intervals": []}}, _SIM, "apache:"),
        (
            {"apache": _GOOD | {"sensitivity": {**_GOOD["sensitivity"], "spread_targets": None}}},
            _SIM,
            "records no spread_targets",
        ),
        (
            {"apache": _GOOD},
            {"apache": _sim(0.03) | {"by_target": {"sizing_bound_90": []}}},
            "apache: simulation:",
        ),
        ({"apache": _GOOD}, None, "simulations must map"),
        (
            {
                "apache": _GOOD
                | {
                    "runs": None,
                    "k_from": {**_GOOD["k_from"], "runs": None},
                    "sensitivity": {k: v for k, v in _GOOD["sensitivity"].items() if k != "runs"},
                }
            },
            {"apache": {k: v for k, v in _sim(0.03).items() if k != "runs"}},
            "not a whole number of runs",
        ),
        ({"apache": _GOOD | {"changes": 0}}, _SIM, "apache: changes 0"),
        (
            {
                "apache": _GOOD
                | {
                    "sensitivity": {
                        k: v for k, v in _GOOD["sensitivity"].items() if k != "planned_changes"
                    }
                }
            },
            {"apache": {k: v for k, v in _sim(0.03).items() if k != "planned_changes"}},
            "apache: its simulation does not record the test sizes",
        ),
        ([], _SIM, "cells must map"),
        ({"apache": _GOOD | {"intervals": {"by_cells": {}}}}, _SIM, "apache: intervals"),
    ],
)
def test_replication_gate_refuses(frozen, cells: Any, simulations: Any, match: str) -> None:
    frozen("apache")
    with pytest.raises(ValueError, match=match):
        replication_gate(cells, simulations=simulations)


def test_a_read_is_refused_an_unknown_count_before_it_is_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`partition_pilot.py` calls this on its report first, so it cannot rest on what a gate
    refuses when it carries the count on."""
    monkeypatch.setattr(decomposition, "REPLICATION_MEMBERS", ("apache",))
    registered = decomposition.registered_read("apache")
    cells.require_test_read(_GOOD, org="apache", expected=registered)
    with pytest.raises(ValueError, match="^apache: .*left out for length is unknown"):
        cells.require_test_read(_GOOD | length.stated(None), org="apache", expected=registered)


@pytest.mark.parametrize(
    ("admitted", "org", "levels", "cells"),
    [
        # Every H1 organization is read on two co-primary scores.
        (("openstack", "wikimedia"), "openstack", [0.95], 4),
        (("openstack",), "openstack", [0.95], 2),
        (("openstack", "qt", "chromium"), "qt", [0.975, 0.95], 6),
    ],
)
def test_a_gerrit_read_is_registered_by_the_frozen_design(
    monkeypatch: pytest.MonkeyPatch, admitted: tuple, org: str, levels: list, cells: int
) -> None:
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", admitted)
    read = registered_read(org)
    assert read["levels"] == pytest.approx(levels)
    assert (read["cells"], read["spread_target"]) == (cells, "sizing_bound_90")


def test_a_read_waits_for_its_organizations_to_be_frozen(
    monkeypatch: pytest.MonkeyPatch, frozen
) -> None:
    for org in ("openstack", "apache"):
        with pytest.raises(ValueError, match="frozen"):
            registered_read(org)
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", ("openstack",))
    frozen("apache")
    with pytest.raises(ValueError, match="frozen admitted"):
        registered_read("wikimedia")
    with pytest.raises(ValueError, match="frozen replication member"):
        registered_read("llvm")
    assert registered_read("apache") == {
        "lora_rank": 32,
        "levels": [REPLICATION_CONFIDENCE],
        "cells": 1,
        "spread_target": "sizing_bound_90",
        "metric": REGISTERED_METRIC,
        "cluster_unit": "change",
        "both_sizes": True,
    }
    assert registered_read("openstack")["cluster_unit"] == "chain"
    assert "both_sizes" not in registered_read("openstack")


@pytest.mark.parametrize("bad", [0.0, -0.01, True, float("nan")])
def test_the_gerrit_gate_refuses_a_bound_that_is_not_a_detectable_effect(bad: Any) -> None:
    detectable = {"H1": {"openstack": {0.95: bad}}}
    with pytest.raises(ValueError, match="H1:openstack"):
        _gate(_by_relation(0.75, 0.25, 0.25), admitted=("openstack",), detectable=detectable)


def test_the_replication_family_is_registered_on_the_github_route() -> None:
    assert set(REPLICATION_FAMILY) <= set(GITHUB_ORGS)
    assert not set(REPLICATION_FAMILY) & set(ORGANIZATIONS)


def test_the_gate_refuses_a_confirmatory_wikimedia_cell_with_no_registered_bound() -> None:
    admitted = ("openstack", "wikimedia")
    results = _results(_by_relation(0.75, 0.25, 0.25), orgs=admitted)
    partial = {"H1": {"openstack": DETECTABLE["H1"]["openstack"]}}
    with pytest.raises(ValueError, match="H1:wikimedia"):
        decomposition_gate(
            results,
            admitted=admitted,
            seeds=SEEDS,
            bootstrap_seed=0,
            resamples=MIN_RESAMPLES,
            detectable=partial,
        )


# Verdicts and readings


def test_a_half_split_effect_alone_reads_as_within_half() -> None:
    outcome = _gate(_by_relation(0.75, 0.25, 0.25))
    assert outcome["verdicts"] == {"H1": "pass", "H2": "bounded"}
    assert outcome["reading"] == "within-half"


def test_an_organization_effect_alone_reads_as_the_organization() -> None:
    outcome = _gate(_by_relation(0.5, 0.5, 0.0))
    assert outcome["verdicts"] == {"H1": "bounded", "H2": "pass"}
    assert outcome["reading"] == "organization"


def test_one_organization_without_the_effect_leaves_the_hypothesis_unpassed() -> None:
    def score(trained: str, window: str, seed: int, change: int) -> float:
        if _org(window) == "openstack" and _org(trained) == "openstack":
            return 1.0 if change < 6 else 0.0
        return _by_relation(0.75, 0.25, 0.25)(trained, window, seed, change)

    outcome = _gate(score)
    assert outcome["verdicts"]["H1"] == "inconclusive"
    assert outcome["per_org"]["H1"]["qt"]["verdicts"][0.975] == "supported"
    assert outcome["per_org"]["H1"]["openstack"]["verdicts"][0.975] == "bounded"


def test_a_reversed_effect_is_bounded_not_passed() -> None:
    # H1 predicts own above sibling; a clear reversal rules out a transfer as large as detectable.
    assert _gate(_by_relation(0.25, 0.75, 0.75))["verdicts"]["H1"] == "bounded"


def test_a_cell_without_a_registered_bound_is_refused() -> None:
    partial = {
        "H1": {o: b for o, b in DETECTABLE["H1"].items() if o != "chromium"},
        "H2": DETECTABLE["H2"],
    }
    with pytest.raises(ValueError, match="H1:chromium"):
        _gate(_by_relation(0.75, 0.25, 0.25), detectable=partial)


def test_a_bound_missing_at_the_laxer_holm_level_is_refused() -> None:
    lax_missing = {n: {o: {0.975: BOUND} for o in c} for n, c in DETECTABLE.items()}
    with pytest.raises(ValueError, match="no registered detectable effect"):
        _gate(_by_relation(0.75, 0.25, 0.25), detectable=lax_missing)


def test_a_design_with_no_confirmatory_h2_reads_the_bound_registered_at_its_one_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _registered_source(monkeypatch, None)  # no source registered: H2 has no confirmatory cell
    admitted = ("openstack", "qt")
    results = _results(_by_relation(0.25, 0.75, 0.75), orgs=admitted)
    only_lax = {"H1": {o: {0.95: BOUND} for o in admitted}}
    outcome = decomposition_gate(
        results,
        admitted=admitted,
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=1_000,
        detectable=only_lax,
    )
    assert outcome["verdicts"] == {"H1": "bounded"}
    assert outcome["reading"] == "no within-half transfer"


def test_within_sesoi_is_reported_beside_the_verdict() -> None:
    cell = _gate(_by_relation(0.75, 0.25, 0.25))["per_org"]["H2"]["qt"]
    assert set(cell["within_sesoi"]) == {0.975, 0.95}


@pytest.mark.parametrize(
    ("low", "high", "margin", "expected"),
    [
        (0.001, 0.05, 0.01, "supported"),
        (0.002, 0.008, 0.01, "supported"),
        (-0.009, 0.009, 0.01, "bounded"),
        (0.0, 0.0, 0.01, "bounded"),
        (0.0, 0.05, 0.01, "inconclusive"),
        (-0.01, 0.0, 0.01, "bounded"),
        (-0.005, 0.01, 0.01, "inconclusive"),
        (-0.011, 0.005, 0.01, "bounded"),
        (-0.05, -0.02, 0.01, "bounded"),
        (-0.02, 0.026, 0.0273, "bounded"),
        (-0.02, 0.0273, 0.0273, "inconclusive"),
        (-0.02, 0.005, None, "inconclusive"),
        (0.001, 0.05, None, "supported"),
    ],
)
def test_cell_verdicts(low: float, high: float, margin: float | None, expected: str) -> None:
    assert cell_verdict(low, high, margin=margin) == expected


@pytest.mark.parametrize(
    ("h1", "h2", "expected"),
    [
        ("pass", "bounded", "within-half"),
        ("pass", "inconclusive", "within-half, organization unresolved"),
        ("bounded", "pass", "organization"),
        ("inconclusive", "pass", "organization"),
        ("pass", "pass", "nested"),
        ("bounded", "bounded", "neither"),
        ("inconclusive", "bounded", "unresolved"),
        ("inconclusive", "inconclusive", "unresolved"),
    ],
)
def test_every_combination_has_a_pre_committed_reading(h1: str, h2: str, expected: str) -> None:
    assert reading(h1, h2) == expected


# Holm


def test_holm_levels_for_two_hypotheses_and_for_one() -> None:
    assert holm_levels(2) == pytest.approx([0.975, 0.95])
    assert holm_levels(1) == pytest.approx([0.95])


def _cells(*verdicts: tuple[str, str]) -> dict[str, Any]:
    """Cells with a verdict at the strict and the lax Holm level."""
    return {
        f"org{i}": {"verdicts": {0.975: strict, 0.95: lax}}
        for i, (strict, lax) in enumerate(verdicts)
    }


def test_holm_reads_the_second_hypothesis_at_the_laxer_level_once_one_passes() -> None:
    per = {"H1": _cells(("supported", "supported")), "H2": _cells(("inconclusive", "supported"))}
    assert holm_verdicts(per) == {"H1": "pass", "H2": "pass"}


def test_holm_does_not_relax_when_nothing_passes_at_the_strict_level() -> None:
    per = {
        "H1": _cells(("inconclusive", "supported")),
        "H2": _cells(("inconclusive", "supported")),
    }
    assert holm_verdicts(per) == {"H1": "inconclusive", "H2": "inconclusive"}


def test_holm_never_reads_absence_at_the_laxer_level() -> None:
    per = {"H1": _cells(("supported", "supported")), "H2": _cells(("inconclusive", "bounded"))}
    assert holm_verdicts(per)["H2"] == "inconclusive"


def test_holm_refuses_a_hypothesis_with_no_cells() -> None:
    with pytest.raises(ValueError, match="no confirmatory cells"):
        holm_verdicts({"H1": {}, "H2": {}})


def test_the_strict_interval_is_wider_than_the_lax_one() -> None:
    def score(trained: str, window: str, seed: int, change: int) -> float:
        base = _by_relation(0.5, 0.5, 0.5)(trained, window, seed, change)
        return 1.0 if trained == window and change % 3 == 0 else base

    cell = _gate(score)["per_org"]["H1"]["qt"]["intervals"]
    assert cell[0.975]["low"] < cell[0.95]["low"]
    assert cell[0.975]["high"] > cell[0.95]["high"]


def test_a_passing_cell_clear_of_the_sesoi_is_not_flagged() -> None:
    assert _gate(_by_relation(0.75, 0.25, 0.25))["below_sesoi"] == []


def _interval_cells(**by_level: tuple[float, float]) -> dict[str, Any]:
    """One cell with an interval at each Holm level, keyed '975' and '95'."""
    intervals = {0.975: by_level["strict"], 0.95: by_level["lax"]}
    return {
        "org0": {
            "intervals": {c: {"low": lo, "high": hi} for c, (lo, hi) in intervals.items()},
            "verdicts": {
                c: cell_verdict(lo, hi, margin=BOUND) for c, (lo, hi) in intervals.items()
            },
        }
    }


def test_below_sesoi_is_read_at_the_level_the_hypothesis_passed_at() -> None:
    per = {
        "H1": _interval_cells(strict=(0.02, 0.09), lax=(0.03, 0.08)),
        "H2": _interval_cells(strict=(-0.001, 0.008), lax=(0.001, 0.007)),
    }
    verdicts, passed_at = holm_steps(per)
    assert verdicts == {"H1": "pass", "H2": "pass"}
    assert passed_at == {"H1": 0.975, "H2": 0.95}
    assert below_sesoi(per, passed_at) == ["H2:org0"]


def test_below_sesoi_ignores_hypotheses_that_did_not_pass() -> None:
    per = {
        "H1": _interval_cells(strict=(-0.02, 0.005), lax=(-0.01, 0.004)),
        "H2": _interval_cells(strict=(0.02, 0.09), lax=(0.03, 0.08)),
    }
    _, passed_at = holm_steps(per)
    assert passed_at["H1"] is None
    assert below_sesoi(per, passed_at) == []


def test_the_fallback_readings_are_the_registered_ones() -> None:
    assert reading("pass", None) == "within-half"
    assert reading("bounded", None) == "no within-half transfer"
    assert reading("inconclusive", None) == "unresolved"


def test_a_broken_exploratory_cell_does_not_withhold_the_verdicts() -> None:
    results = _results(_by_relation(0.75, 0.25, 0.25))
    del results[run_id(EvalRun("adapter:qt-b", "openstack-a", 1))]
    outcome = decomposition_gate(
        results,
        admitted=ORGS,
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=MIN_RESAMPLES,
        detectable=DETECTABLE,
    )
    assert outcome["verdicts"] == {"H1": "pass", "H2": "bounded"}
    assert "not scored" in outcome["per_org"]["H2"]["openstack"]["error"]


def test_a_broken_confirmatory_cell_is_still_refused() -> None:
    results = _results(_by_relation(0.75, 0.25, 0.25))
    del results[run_id(EvalRun(f"adapter:{foreign_arm('chromium', 'qt-b')}", "qt-a", 1))]
    with pytest.raises(ValueError, match="not scored"):
        decomposition_gate(
            results,
            admitted=ORGS,
            seeds=SEEDS,
            bootstrap_seed=0,
            resamples=MIN_RESAMPLES,
            detectable=DETECTABLE,
        )


# The bootstrap behind the verdicts


def _seed_shift_on_sibling(trained: str, window: str, seed: int, change: int) -> float:
    """Own and foreign fixed; the sibling adapter's accuracy moves with the seed only."""
    if trained == window or _org(trained) != _org(window):
        return 1.0 if change < 6 else 0.0
    return 1.0 if change < {1: 3, 2: 6, 3: 9}[seed] else 0.0


def test_seed_variance_reaches_the_interval() -> None:
    cell = _gate(_seed_shift_on_sibling)["per_org"]["H1"]["qt"]
    assert cell["estimate"] == pytest.approx(0.0)
    assert cell["intervals"][0.95]["low"] < -0.1 < 0.1 < cell["intervals"][0.95]["high"]


def test_the_two_contrasts_are_read_on_the_same_draws() -> None:
    # d_org = -d_proj on every draw when only the sibling moves, so both can never be positive.
    joint = _gate(_seed_shift_on_sibling)["joint"]["qt"]
    assert joint["shares"]["H1>0,H2>0"] == 0.0
    assert joint["shares"]["H1>0,H2<=0"] > 0.2
    assert joint["summed"]["low"] == pytest.approx(0.0)
    assert joint["summed"]["high"] == pytest.approx(0.0)


def test_joint_readings_exist_only_where_an_organization_carries_both_contrasts() -> None:
    joint = _gate(_by_relation(0.75, 0.5, 0.25))["joint"]
    assert set(joint) == {"openstack", "qt", "chromium"}
    assert sum(joint["qt"]["shares"].values()) == pytest.approx(1.0)
    assert joint["qt"]["summed"]["estimate"] == pytest.approx(0.5)


def test_the_summed_interval_is_read_at_its_registered_level() -> None:
    # Sibling and foreign agree on every example, so the organization contrast is zero on
    # every draw and the sum's interval must be the half-split's interval at the same level.
    def score(trained: str, window: str, seed: int, change: int) -> float:
        if trained == window:
            return 1.0 if change % 3 == 0 else 0.0
        return 1.0 if change < 3 else 0.0

    outcome = _gate(score)
    summed = outcome["joint"]["qt"]["summed"]
    h1 = outcome["per_org"]["H1"]["qt"]["intervals"][0.95]
    assert SUMMED_CONFIDENCE == 0.95
    assert (summed["low"], summed["high"]) == (h1["low"], h1["high"])
    assert summed["high"] > summed["low"]


def test_cells_report_their_clusters_and_seeds() -> None:
    cell = _gate(_by_relation(0.75, 0.25, 0.25))["per_org"]["H2"]["qt"]
    assert cell["clusters_per_half"] == [N_CHANGES, N_CHANGES]
    assert cell["seeds"] == len(SEEDS)


# The C++-restricted supplement


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ({"id": "qt:I1:src/corelib/qstring.cpp:3:120"}, "src/corelib/qstring.cpp"),
        ({"id": "chromium:I2:base/a:b.cc:1:4"}, "base/a:b.cc"),
        ({"id": "x:I3:ignored:1:1", "path": "real/path.h"}, "real/path.h"),
    ],
)
def test_row_path_reads_the_path_out_of_the_id(row: dict[str, str], expected: str) -> None:
    assert row_path(row) == expected


def test_row_path_refuses_an_id_with_no_path() -> None:
    with pytest.raises(ValueError, match="carries no path"):
        row_path({"id": "qt:I1"})


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("a/b.cpp", True),
        ("a/b.cc", True),
        ("a/b.H", True),
        ("a/b.py", False),
        ("a.cc/Makefile", False),
        ("a/b", False),
    ],
)
def test_is_cpp_by_suffix(path: str, expected: bool) -> None:
    assert is_cpp({"id": "x", "path": path}) is expected


def _with_paths(score: Score) -> dict[str, list[dict[str, Any]]]:
    """Even changes are C++ and carry the organization effect; odd changes are Python and do not."""
    results = _results(score, n_changes=2 * N_CHANGES)
    for rows in results.values():
        for row in rows:
            change = int(row["change_id"].rsplit("I", 1)[1])
            row["path"] = f"src/f{change}.{'cc' if change % 2 == 0 else 'py'}"
    return results


def _cpp_effect(trained: str, window: str, seed: int, change: int) -> float:
    """Even changes (C++ in `_with_paths`) carry an organization effect; odd ones (Python) do not,
    and score the same in every arm."""
    if change % 2 == 1:
        return 0.5 * (change % 4 == 1)
    return 1.0 if _org(trained) == _org(window) else 0.0


def test_the_whole_hunk_supplement_reads_every_example_against_the_matched_arm() -> None:
    outcome = whole_hunk_supplement(
        _with_paths(_cpp_effect),
        admitted=ORGS,
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=MIN_RESAMPLES,
    )
    assert outcome["role"] == "supplementary"
    qt = outcome["cells"]["qt"]
    assert qt["foreign"] == "chromium"
    # Half the changes carry a full effect, half none: the whole-hunk contrast halves it.
    assert qt["estimate"] == pytest.approx(0.5)
    assert qt["clusters_per_half"] == [2 * N_CHANGES, 2 * N_CHANGES]
    assert qt["cpp_share"] == {"qt-a": 0.5, "qt-b": 0.5}


def test_a_confirmatory_h2_cell_reads_only_cpp_examples_and_h1_reads_every_one() -> None:
    outcome = decomposition_gate(
        _with_paths(_cpp_effect),
        admitted=ORGS,
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=MIN_RESAMPLES,
        detectable=DETECTABLE,
    )
    qt_h2 = outcome["per_org"]["H2"]["qt"]
    assert qt_h2["population"] == H2_POPULATION == "cpp"
    assert qt_h2["estimate"] == pytest.approx(1.0)
    assert qt_h2["clusters_per_half"] == [N_CHANGES, N_CHANGES]
    qt_h1 = outcome["per_org"]["H1"]["qt"]
    assert qt_h1["population"] == "all"
    assert qt_h1["clusters_per_half"] == [2 * N_CHANGES, 2 * N_CHANGES]
    # The joint reading shares one example set: Qt's C++ examples, with H1 restricted there.
    joint = outcome["joint"]["qt"]
    assert joint["population"] == "cpp"
    assert joint["h1_on_cpp"]["estimate"] == pytest.approx(0.0)
    assert joint["summed"]["estimate"] == pytest.approx(1.0)
    # An exploratory cell stays on every example.
    assert outcome["per_org"]["H2"]["openstack"]["population"] == "all"
    assert outcome["joint"]["openstack"]["population"] == "all"


def test_the_gate_reports_the_design_it_read_and_refuses_a_set_without_openstack() -> None:
    admitted = ("openstack", "wikimedia", "qt", "chromium")
    outcome = _gate(_by_relation(0.75, 0.25, 0.25), admitted=admitted)
    assert outcome["design"] == design(admitted)
    assert set(outcome["per_org"]["H1"]) == set(admitted)
    assert {o: c["role"] for o, c in outcome["per_org"]["H2"].items()} == {
        "openstack": "exploratory",
        "wikimedia": "exploratory",
        "qt": "confirmatory",
        "chromium": "confirmatory",
    }
    assert outcome["joint"]["openstack"]["h2"] == {"foreign": "wikimedia", "role": "exploratory"}
    assert outcome["joint"]["qt"]["h2"] == {"foreign": "chromium", "role": "confirmatory"}
    with pytest.raises(ValueError, match="openstack must always be admitted"):
        _gate(_by_relation(0.75, 0.25, 0.25), admitted=("qt", "chromium"))


@pytest.mark.parametrize(
    ("admitted", "source", "cells"),
    [
        (("openstack", "wikimedia", "qt"), None, set()),
        (("openstack", "chromium"), None, set()),
        (("openstack", "wikimedia", "qt"), "aosp", {"qt"}),
        (("openstack", "wikimedia", "qt", "chromium"), None, {"qt", "chromium"}),
    ],
)
def test_the_whole_hunk_supplement_reads_only_confirmatory_h2_cells(
    admitted: tuple[str, ...], source: str | None, cells: set[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _registered_source(monkeypatch, source)

    def score(trained: str, window: str, seed: int, change: int) -> float:
        return 1.0 if _org(trained) == _org(window) else 0.0

    results = _results(score, orgs=admitted, n_changes=2 * N_CHANGES)
    outcome = whole_hunk_supplement(
        results,
        admitted=admitted,
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=MIN_RESAMPLES,
    )
    assert outcome["design"] == design(admitted, source)
    assert set(outcome["cells"]) == cells
    assert ("note" in outcome) is (not cells)


def test_a_confirmatory_h2_cell_with_too_few_cpp_changes_is_refused() -> None:
    results = _results(_by_relation(0.5, 0.5, 0.25))
    for rows in results.values():
        for row in rows:
            row["path"] = "src/f.py"
    with pytest.raises(ValueError, match="clusters"):
        decomposition_gate(
            results,
            admitted=ORGS,
            seeds=SEEDS,
            bootstrap_seed=0,
            resamples=MIN_RESAMPLES,
            detectable=DETECTABLE,
        )


def test_detectable_effects_are_read_from_the_sensitivity_artifact() -> None:
    path = Path(__file__).resolve().parents[3] / "datasets/results/decomposition-sensitivity.json"
    artifact = json.loads(path.read_text())
    bounds = detectable_effects(artifact)
    for org, cell in artifact["cells"].items():
        for level, entry in cell["by_level"].items():
            assert bounds["H1"][org][float(level)] == entry["minimum_detectable_effect"]


def test_a_confirmatory_h2_cell_without_a_bound_is_refused() -> None:
    with pytest.raises(ValueError, match="H2:"):
        _gate(_by_relation(0.75, 0.25, 0.25), detectable={"H1": DETECTABLE["H1"]})


def test_an_exploratory_cell_never_reads_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    _registered_source(monkeypatch, None)  # no source registered: H2 has no confirmatory cell
    admitted = ("openstack", "qt")
    results = _results(_by_relation(0.75, 0.25, 0.25), orgs=admitted)
    outcome = decomposition_gate(
        results,
        admitted=admitted,
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=1_000,
        detectable=DETECTABLE,
    )
    for cell in outcome["per_org"]["H2"].values():
        assert cell["role"] == "exploratory"
        assert "bounded" not in cell["verdicts"].values()


def _artifact(a: dict[str, int], b: dict[str, int]) -> dict[str, Any]:
    return {"halves": [{"suffixes": a}, {"suffixes": b}]}


def test_matched_suffix_is_the_one_the_smaller_half_holds_most_of() -> None:
    # Pooled, .rst (100 + 1) would win; the smaller half holds .py far more.
    assert matched_suffix(_artifact({".rst": 100, ".py": 20}, {".rst": 1, ".py": 30})) == ".py"
    assert matched_suffix(_artifact({".b": 3, ".a": 3}, {".a": 3, ".b": 3})) == ".a"
    with pytest.raises(ValueError, match="share no file suffix"):
        matched_suffix(_artifact({".py": 1}, {".rst": 1}))


OPENSTACK_PY = _artifact({".py": 10, ".rst": 30}, {".py": 20, ".rst": 5})
WIKIMEDIA_RST = _artifact({".py": 1, ".rst": 30}, {".py": 2, ".rst": 30})


def _typed(score: Score, orgs: tuple[str, ...], py_changes: dict[str, int]) -> dict[str, Any]:
    """Changes below `py_changes[window]` are Python in that window, the rest reStructuredText."""
    results = _results(score, orgs=orgs, n_changes=2 * N_CHANGES)
    for key, rows in results.items():
        window = key.split("|")[1]
        for row in rows:
            change = int(row["change_id"].rsplit("I", 1)[1])
            row["path"] = f"src/f{change}.{'py' if change < py_changes[window] else 'rst'}"
    return results


def _supplement(results: dict[str, Any], admitted: tuple[str, ...], **artifacts: Any) -> dict:
    return file_type_supplement(
        results,
        admitted=admitted,
        split_criteria=artifacts,
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=MIN_RESAMPLES,
    )


def test_the_file_type_supplement_reads_each_organization_on_its_own_matched_suffix() -> None:
    admitted = ("openstack", "wikimedia")
    # Asymmetric shares: openstack-a holds four more Python changes than openstack-b.
    py = {
        "openstack-a": N_CHANGES + 4,
        "openstack-b": N_CHANGES,
        "wikimedia-a": 5,
        "wikimedia-b": 5,
    }

    def score(trained: str, window: str, seed: int, change: int) -> float:
        rst = change >= py[window]
        # OpenStack's effect lives in its docs, Wikimedia's in its Python.
        if (_org(window) == "openstack") == rst:
            return 1.0 if trained == window else 0.0
        return 0.5 * (change % 4 == 0)

    outcome = _supplement(
        _typed(score, admitted, py), admitted, openstack=OPENSTACK_PY, wikimedia=WIKIMEDIA_RST
    )
    cells = outcome["cells"]
    assert cells["openstack"]["suffix"] == ".py"
    assert cells["wikimedia"]["suffix"] == ".rst"
    assert cells["openstack"]["share"] == {
        "openstack-a": (N_CHANGES + 4) / (2 * N_CHANGES),
        "openstack-b": 0.5,
    }
    assert cells["wikimedia"]["estimate"] == pytest.approx(0.0)
    assert cells["openstack"]["estimate"] == pytest.approx(0.0)


def test_a_half_without_the_matched_suffix_is_an_error_cell_with_no_share() -> None:
    admitted = ("openstack",)
    py = {"openstack-a": N_CHANGES, "openstack-b": 0}
    outcome = _supplement(
        _typed(_by_relation(0.75, 0.25, 0.25), admitted, py), admitted, openstack=OPENSTACK_PY
    )
    cell = outcome["cells"]["openstack"]
    assert "error" in cell and "share" not in cell and cell["suffix"] == ".py"


def test_the_file_type_supplement_refuses_a_missing_artifact_few_resamples_and_seeds() -> None:
    admitted = ("openstack", "wikimedia")
    results = _typed(
        _by_relation(0.75, 0.25, 0.25),
        admitted,
        dict.fromkeys(("openstack-a", "openstack-b", "wikimedia-a", "wikimedia-b"), N_CHANGES),
    )
    with pytest.raises(ValueError, match="no split-criteria artifact"):
        _supplement(results, admitted, openstack=OPENSTACK_PY)
    with pytest.raises(ValueError, match="resamples"):
        file_type_supplement(
            results,
            admitted=("openstack",),
            split_criteria={"openstack": OPENSTACK_PY},
            seeds=SEEDS,
            bootstrap_seed=0,
            resamples=MIN_RESAMPLES - 1,
        )
    with pytest.raises(ValueError):
        file_type_supplement(
            results,
            admitted=("openstack",),
            split_criteria={"openstack": OPENSTACK_PY},
            seeds=SEEDS[:2],
            bootstrap_seed=0,
            resamples=MIN_RESAMPLES,
        )


def test_a_missing_results_cell_is_an_error_cell_in_the_whole_hunk_supplement() -> None:
    admitted = ("openstack", "qt", "chromium")
    results = _with_paths(_by_relation(0.75, 0.25, 0.25))
    del results[run_id(EvalRun(f"adapter:{foreign_arm('chromium', 'qt-b')}", "qt-a", 1))]
    outcome = whole_hunk_supplement(
        results, admitted=admitted, seeds=SEEDS, bootstrap_seed=0, resamples=MIN_RESAMPLES
    )
    assert "no results" in outcome["cells"]["qt"]["error"]
    assert "cpp_share" not in outcome["cells"]["qt"]


def test_replication_gate_accepts_any_real_number_type(frozen) -> None:
    """A numpy scalar is a `numbers.Real` and not a float; Fraction stands in for it here."""
    frozen("apache")
    cell = _GOOD | {"p_one_sided": Fraction(1, 1000), "bounds": {0.975: Fraction(3, 100)}}
    out = replication_gate({"apache": cell}, simulations={"apache": _sim(Fraction(3, 100))})
    assert out["cells"]["apache"]["verdict"] == "supported"


def test_once_frozen_the_gate_reads_only_the_frozen_admitted_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", ("openstack", "wikimedia"))
    with pytest.raises(ValueError, match="not the frozen set"):
        _gate(_by_relation(0.75, 0.25, 0.25), admitted=("openstack",))


def test_same_calibration_allows_libm_noise_and_nothing_more() -> None:
    noisy = {k: v * (1 + 1e-12) for k, v in _CALIBRATION.items()}
    assert same_calibration(_CALIBRATION, noisy)
    assert not same_calibration(_CALIBRATION, {**_CALIBRATION, "pilot_estimate": 0.0121})
    assert not same_calibration(_CALIBRATION, {"pilot_estimate": 0.012})
    assert not same_calibration(_CALIBRATION, None)


def test_the_frozen_set_check_reads_a_generator_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", ("openstack",))
    outcome = decomposition_gate(
        _results(_by_relation(0.75, 0.25, 0.25), orgs=("openstack",)),
        admitted=(o for o in ["openstack"]),
        seeds=SEEDS,
        bootstrap_seed=0,
        resamples=MIN_RESAMPLES,
        detectable=DETECTABLE,
    )
    assert outcome["design"]["H1"] == ("openstack",)


_LOGPROB_SESOI = float(metric_sesoi("logprob_per_token") or 0.0)


def _gerrit_report(
    org: str,
    low: float,
    high: float,
    p: float,
    *,
    bound: float = 0.03,
    cells: int = 4,
    se: float = 0.005,
    changes: int = 2_000,
) -> dict:
    """An admitted organization's test-window report, read at H1-alone's 95%; two admitted
    organizations on two co-primary scores make four cells."""
    report = _replication_cell(low, high, p, bound=bound, org=org, changes=changes)
    # A Gerrit read, its K and its bounds resample relation chains from one chains file.
    unit = {"cluster_unit": {"unit": "chain", "file": f"chains-{org}.json", "sha256": "a" * 64}}
    return (
        report
        | {"cluster_unit": unit["cluster_unit"] | {"test_sha256": "c" * 64}}
        | {
            "levels": [0.95],
            "intervals": {0.95: {"low": low, "high": high}},
            "bounds": {0.95: bound},
            "k_from": report["k_from"] | unit,
            "sensitivity": {**report["sensitivity"], "cells": cells} | unit,
            "bootstrap_se": se,
            # The bounded test's p, from the same draws: below alpha exactly where high is below δ.
            "p_bounded": 0.001 if high < _LOGPROB_SESOI else 0.4,
            # Two runs 0.001 apart: a per-run spread well inside the sizing bound, 0.015.
            "per_run": [(low + high) / 2 - 0.0005, (low + high) / 2 + 0.0005],
        }
    )


def _gerrit_sim(org: str, bound: float = 0.03, *, cells: int = 4) -> dict:
    by_level = {"0.95": {"by_cells": {str(cells): {"minimum_detectable_effect": bound}}}}
    unit = {"unit": "chain", "file": f"chains-{org}.json", "sha256": "a" * 64}
    return _sim(bound, org, by_level=by_level) | {"cluster_unit": unit}


def _on_other(record: dict) -> dict:
    """`record`, a report or simulation, as the co-primary score's: the same runs and numbers, its K
    source, bounds and calibration its own pilot's, whose spread differs from the whole score's."""
    other = copy.deepcopy(record)
    # Its K source is the coverage rule read at the whole score's K (`k_coverage.py
    # --registered-runs`).
    if isinstance(other.get("k_from"), dict):
        other["k_from"]["registered_runs"] = other["k_from"].get("runs")
    for source in (other, other.get("k_from"), other.get("sensitivity")):
        if isinstance(source, dict) and "metric" in source:
            source["metric"] = COPRIMARY_METRIC
        if isinstance(source, dict) and isinstance(source.get("spread_targets"), dict):
            source["spread_targets"] = {k: v / 2 for k, v in source["spread_targets"].items()}
    return other


def _h1(
    reports: dict,
    sims: dict,
    *,
    powers: Any = None,
    coprimary: dict | None = None,
    coprimary_sims: dict | None = None,
) -> dict:
    """The H1 gate with each organization's co-primary read the whole score's twin, unless given."""
    return confirmatory_gate(
        reports,
        simulations=sims,
        coprimary={o: _on_other(r) for o, r in reports.items()} if coprimary is None else coprimary,
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()}
        if coprimary_sims is None
        else coprimary_sims,
        powers=powers,
        coprimary_powers=powers,
    )


@pytest.fixture
def admitted(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    def freeze(*orgs: str) -> None:
        monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", orgs)

    return freeze


def test_an_upper_bound_above_the_simulated_bound_and_below_the_sesoi_reads_bounded(
    admitted,
) -> None:
    # Wikimedia's 97.5% development case: above its detectable effect (0.0071), below δ (0.0161).
    admitted("openstack", "wikimedia")
    reports = {
        o: _gerrit_report(o, -0.0004, 0.0125, 0.06, bound=0.0071)
        for o in ("openstack", "wikimedia")
    }
    sims = {o: _gerrit_sim(o, bound=0.0071) for o in reports}
    assert _h1(reports, sims)["verdicts"] == {"H1": "bounded"}


@pytest.mark.parametrize(
    ("openstack", "wikimedia", "verdict", "reading_"),
    [
        ((0.01, 0.05, 0.001), (0.02, 0.06, 0.0001), "pass", "within-half"),
        ((-0.01, 0.015, 0.2), (-0.01, 0.01, 0.3), "bounded", "no within-half transfer"),
        # Below the simulated bound but not the SESOI: the margin is the SESOI.
        ((-0.01, 0.02, 0.2), (-0.01, 0.01, 0.3), "inconclusive", "unresolved"),
        ((0.01, 0.05, 0.001), (-0.01, 0.05, 0.3), "inconclusive", "unresolved"),
    ],
)
def test_the_confirmatory_gate_reads_the_admitted_cells_at_the_registered_level(
    admitted, openstack: tuple, wikimedia: tuple, verdict: str, reading_: str
) -> None:
    admitted("openstack", "wikimedia")
    reports = {
        "openstack": _gerrit_report("openstack", *openstack),
        "wikimedia": _gerrit_report("wikimedia", *wikimedia),
    }
    sims = {o: _gerrit_sim(o) for o in reports}
    out = _h1(reports, sims)
    assert out["holm_levels"] == pytest.approx([0.95])
    assert out["verdicts"] == {"H1": verdict}
    assert out["reading"] == reading_
    assert out["passed_at"]["H1"] == (pytest.approx(0.95) if verdict == "pass" else None)
    assert set(out["across"]) == {"partial_conjunction", "random_effects"}


def test_h1_does_not_pass_on_the_whole_score_when_the_non_identifier_score_does_not(
    admitted,
) -> None:
    """The co-primaries are an intersection-union: vocabulary alone cannot pass H1."""
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    sims = {o: _gerrit_sim(o) for o in reports}
    other = {o: _on_other(r) for o, r in reports.items()}
    other["wikimedia"] |= {"intervals": {0.95: {"low": -0.002, "high": 0.05}}, "p_one_sided": 0.2}
    out = _h1(reports, sims, coprimary=other)
    assert out["verdicts"] == {"H1": "inconclusive"}
    assert out["scores"] == {REGISTERED_METRIC: "pass", COPRIMARY_METRIC: "inconclusive"}
    assert out["reading"] == "within-half on the whole score alone"
    assert out["coprimary_cells"]["wikimedia"]["verdicts"] == {0.95: "inconclusive"}


def test_a_coprimary_read_is_calibrated_on_its_own_pilot(admitted) -> None:
    """Its K source and simulation share its own pilot's spread, not the whole score's."""
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    other = {o: _on_other(r) for o, r in reports.items()}
    whole = reports["openstack"]["k_from"]["spread_targets"]
    assert other["openstack"]["k_from"]["spread_targets"] != whole
    assert _h1(reports, {o: _gerrit_sim(o) for o in reports}, coprimary=other)["verdicts"] == {
        "H1": "pass"
    }


def test_a_calibrated_critical_p_overrules_a_supported_interval(admitted) -> None:
    """Calibration only tightens: above zero by its interval, not below its critical p."""
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    sims = {o: _gerrit_sim(o) for o in reports}
    other = {o: _on_other(r) for o, r in reports.items()}
    other_sims = {o: _on_other(sim) for o, sim in sims.items()}
    other["openstack"]["k_from"] |= {"calibrated": True, "critical_p": {"0.95": 0.0005}}
    other["openstack"]["p_bounded"] = 0.4
    other["openstack"]["sensitivity"]["calibrated"] = True
    other_sims["openstack"]["calibrated"] = True
    at_target = other_sims["openstack"]["by_target"]["sizing_bound_90"]
    at_target["critical_p"] = {"0.95": 0.0005}
    out = _h1(reports, sims, coprimary=other, coprimary_sims=other_sims)
    assert out["coprimary_cells"]["openstack"]["verdicts"] == {0.95: "inconclusive"}
    assert out["coprimary_cells"]["openstack"]["calibrated"] is True
    assert out["verdicts"] == {"H1": "inconclusive"}
    # The partial conjunction counts the cell as its own reading does: p 0.001 against 0.0005.
    assert out["coprimary_across"]["partial_conjunction"]["at_least"] == 1
    assert out["across"]["partial_conjunction"]["at_least"] == 2
    # Bounds powered at another critical p than the one the read applies are refused.
    at_target["critical_p"] = {"0.95": 0.002}
    with pytest.raises(ValueError, match="its bounds were powered at"):
        _h1(reports, sims, coprimary=other, coprimary_sims=other_sims)
    other["openstack"]["k_from"]["critical_p"] = {"0.95": 0.002}
    out = _h1(reports, sims, coprimary=other, coprimary_sims=other_sims)
    assert out["verdicts"] == {"H1": "pass"}
    assert out["coprimary_across"]["partial_conjunction"]["at_least"] == 2
    # A level whose null held has its quantile above alpha; the across reading caps it there.
    other["openstack"]["k_from"]["critical_p"] = at_target["critical_p"] = {"0.95": 0.03}
    out = _h1(reports, sims, coprimary=other, coprimary_sims=other_sims)
    assert out["coprimary_across"]["partial_conjunction"]["at_least"] == 2
    del other_sims["openstack"]["calibrated"]
    with pytest.raises(ValueError, match="disagree on a calibrated p"):
        _h1(reports, sims, coprimary=other, coprimary_sims=other_sims)
    del other["openstack"]["sensitivity"]["calibrated"]
    with pytest.raises(ValueError, match="disagree on a calibrated critical p"):
        _h1(reports, sims, coprimary=other, coprimary_sims=other_sims)


def test_a_pass_with_every_cell_below_the_sesoi_says_so(admitted) -> None:
    """Lakens's trivial effect: above zero on both scores, below δ in every cell."""
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.001, 0.01, 0.001) for o in ("openstack", "wikimedia")}
    out = _h1(reports, {o: _gerrit_sim(o) for o in reports})
    assert out["verdicts"] == {"H1": "pass"}
    assert out["reading"] == "within-half, below the SESOI in every cell"
    assert out["cells"]["openstack"]["four_way"] == {0.95: "supported, below SESOI"}
    assert out["coprimary_across"]["partial_conjunction"]["k"] == 2


@pytest.mark.parametrize("field", ["runs", "changes", "run_files", length.KEY])
def test_the_coprimary_read_must_score_the_same_runs(admitted, field: str) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    other = {o: _on_other(r) for o, r in reports.items()}
    long = {"id": "x1", "prompt_tokens": 17_710, "target_tokens": 17_652}
    another = {
        "run_files": ["run-2.json"],
        **length.stated(length.LeftOut((long,), length.RECORDED)),
    }
    other["openstack"][field] = another.get(field, 7)
    with pytest.raises(ValueError, match=f"openstack: the co-primary read has {field}"):
        _h1(reports, {o: _gerrit_sim(o) for o in reports}, coprimary=other)


def test_the_confirmatory_gate_reads_back_from_json(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    loaded = json.loads(json.dumps({"r": reports, "s": {o: _gerrit_sim(o) for o in reports}}))
    assert _h1(loaded["r"], loaded["s"])["verdicts"] == {"H1": "pass"}


def test_the_confirmatory_gate_waits_for_the_freeze_and_for_every_cells_read(
    admitted, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decomposition, "ADMITTED_ORGANIZATIONS", None)
    with pytest.raises(ValueError, match="not frozen"):
        confirmatory_gate({}, simulations={}, coprimary={}, coprimary_simulations={})
    admitted("openstack", "qt", "chromium")
    with pytest.raises(ValueError, match="no reports for"):
        confirmatory_gate({}, simulations={}, coprimary={}, coprimary_simulations={})


@pytest.mark.parametrize(
    ("reports", "sims", "match"),
    [
        ({"openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001)}, None, "reports for"),
        (
            {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia", "qt")},
            None,
            "reports for",
        ),
        (
            {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")},
            {"openstack": _gerrit_sim("openstack")},
            "simulations for",
        ),
        (
            {
                "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001)
                | {"levels": [0.975, 0.95]},
                "wikimedia": _gerrit_report("wikimedia", 0.01, 0.05, 0.001),
            },
            None,
            "read at levels",
        ),
        (
            {
                "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001, bound=0.05),
                "wikimedia": _gerrit_report("wikimedia", 0.01, 0.05, 0.001),
            },
            None,
            "computed under bound 0.05",
        ),
    ],
)
def test_the_confirmatory_gate_refuses(admitted, reports: dict, sims: Any, match: str) -> None:
    admitted("openstack", "wikimedia")
    sims = sims if sims is not None else {o: _gerrit_sim(o) for o in ("openstack", "wikimedia")}
    with pytest.raises(ValueError, match=match):
        _h1(reports, sims)


def _without_unit(record: dict) -> dict:
    return {key: value for key, value in record.items() if key != "cluster_unit"}


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (_without_unit, "the read resampled by change, registered by chain"),
        (lambda r: r | {"k_from": _without_unit(r["k_from"])}, "k_from resampled by change"),
        (
            lambda r: r | {"sensitivity": r["sensitivity"] | {"cluster_unit": _CHAINS_B}},
            "read different chains files",
        ),
        (
            lambda r: r | {"k_from": r["k_from"] | {"cluster_unit": {"unit": "chain"}}},
            "k_from was made by chain from None, with no digest of it",
        ),
    ],
)
def test_a_gerrit_test_read_resamples_its_registered_unit_from_one_chains_file(
    admitted, change: Callable[[dict], dict], match: str
) -> None:
    admitted("openstack", "wikimedia")
    report = change(_gerrit_report("openstack", 0.01, 0.05, 0.001))
    with pytest.raises(ValueError, match=match):
        require_test_read(report, org="openstack", expected=registered_read("openstack"))


@pytest.mark.parametrize("digest", [None, "nope", "C" * 64])
def test_a_gerrit_test_read_records_its_test_chains_digest(admitted, digest: str | None) -> None:
    admitted("openstack", "wikimedia")
    report, expected = _gerrit_report("openstack", 0.01, 0.05, 0.001), registered_read("openstack")
    require_test_read(report, org="openstack", expected=expected)
    report["cluster_unit"]["test_sha256"] = digest
    with pytest.raises(ValueError, match="as its test chains' sha256"):
        require_test_read(report, org="openstack", expected=expected)


def test_the_confirmatory_gate_refuses_scores_read_on_different_test_chains(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    sims = {o: _gerrit_sim(o) for o in reports}
    other = {o: _on_other(r) for o, r in reports.items()}
    given: dict[str, Any] = {"simulations": sims, "coprimary": other}
    given["coprimary_simulations"] = {o: _on_other(s) for o, s in sims.items()}
    confirmatory_gate(reports, **given)
    other["wikimedia"]["cluster_unit"]["test_sha256"] = "d" * 64
    with pytest.raises(ValueError, match="wikimedia: its test reads drew different test chain"):
        confirmatory_gate(reports, **given)


def test_the_confirmatory_gate_refuses_a_simulation_drawn_from_other_chains(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    sims = {o: _gerrit_sim(o) for o in reports}
    sims["wikimedia"]["cluster_unit"] = _CHAINS_B
    with pytest.raises(ValueError, match="wikimedia: the simulation given is not the one"):
        _h1(reports, sims)


def test_a_replication_read_resamples_by_change(frozen) -> None:
    frozen("apache")
    report = _replication_cell(0.02, 0.05, 0.0001)
    expected = registered_read("apache")
    require_test_read(report, org="apache", expected=expected)
    with pytest.raises(ValueError, match="the read resampled by chain, registered by change"):
        require_test_read(report | {"cluster_unit": _CHAINS_B}, org="apache", expected=expected)


_CHAINS_B = {"unit": "chain", "file": "chains.json", "sha256": "b" * 64}


@pytest.mark.parametrize(
    ("orgs", "se", "reason"),
    [
        (("openstack",), 0.005, "at least two, got 1"),
        (("openstack", "wikimedia"), 0.0, "standard error 0.0"),
    ],
)
def test_an_across_reading_that_cannot_be_computed_withholds_no_verdict(
    admitted, orgs: tuple, se: float, reason: str
) -> None:
    """OpenStack alone is a valid frozen set; a zero bootstrap SE is a valid cell."""
    admitted(*orgs)
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001, cells=2 * len(orgs), se=se) for o in orgs}
    sims = {o: _gerrit_sim(o, cells=2 * len(orgs)) for o in orgs}
    out = _h1(reports, sims)
    assert out["verdicts"] == {"H1": "pass"}
    assert reason in out["across"]["random_effects"]["unavailable"]
    assert out["across"]["random_effects"]["estimate"] is None
    assert out["across"]["partial_conjunction"]["k"] == len(orgs)


_SE_93 = (0.93 * 0.07 / 1_000) ** 0.5


def _power(
    org: str,
    *,
    changes: int = 1_999,
    cells: int = 4,
    bound: float = 0.03,
    detectable: float = 0.012,
) -> dict:
    """A `power_at_size.py` artifact at the registered bound, read at H1-alone's 95%."""
    return {
        "org": org,
        "changes": changes,
        "planned_changes": 2_000,
        "spread_target": "sizing_bound_90",
        "cells": cells,
        "trials": 1_000,
        "by_level": {
            "0.95": {
                "lift": 0.05,
                "bound": bound,
                "power": 0.93,
                "mc_se": _SE_93,
                "detectable": detectable,
            }
        },
    }


def test_the_confirmatory_gate_reports_its_registered_companions(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {
        "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001, changes=1_999),
        "wikimedia": _gerrit_report("wikimedia", 0.01, 0.05, 0.001, changes=2_000),
    }
    out = _h1(
        reports,
        {o: _gerrit_sim(o, 0.03) for o in reports},
        powers=json.loads(json.dumps({"openstack": _power("openstack")})),
    )
    assert out["design"] == design(("openstack", "wikimedia"))
    # Read on the registered metric, against its own SESOI rather than exact match's.
    assert out["metric"] == REGISTERED_METRIC
    assert out["sesoi"] == decomposition.metric_sesoi(REGISTERED_METRIC) != decomposition.SESOI
    assert out["detectable"] == {
        "H1": {o: {0.95: 0.03} for o in reports},
        f"H1:{COPRIMARY_METRIC}": {o: {0.95: 0.03} for o in reports},
        "H2": {},
        f"H2:{COPRIMARY_METRIC}": {},
    }
    assert out["coprimary_metric"] == COPRIMARY_METRIC
    assert out["coprimary_below_projection"] == ["openstack"]
    assert out["cells"]["openstack"]["size"] == {
        "projected": 2_000,
        "realised": 1_999,
        "power": {
            0.95: {"power": 0.93, "mc_se": _SE_93, "detectable": 0.012, "detectable_above": None}
        },
    }
    assert "power" not in out["cells"]["wikimedia"]["size"]
    assert out["below_projection"] == ["openstack"]
    assert set(out["cells"]["openstack"]) >= {"verdicts", "within_sesoi", "meaningful"}


@pytest.mark.parametrize(
    ("powers", "match"),
    [
        (None, "openstack: below its projection, with no power-at-size artifact"),
        (
            {"openstack": _power("openstack"), "wikimedia": _power("wikimedia")},
            "\\['wikimedia'\\], not below their projection",
        ),
        (
            {
                "openstack": _power("openstack")
                | {
                    "by_level": {
                        "0.95": {"bound": 0.03, "power": 0.93, "mc_se": 0.0, "detectable": 0.012}
                    }
                }
            },
            "Monte Carlo SE 0.0",
        ),
        ({"openstack": _power("openstack") | {"trials": 0}}, "trials 0"),
        ({"openstack": _power("openstack", changes=1_998)}, "changes 1998, not 1999"),
        ({"openstack": _power("openstack", cells=1)}, "cells 1, not 4"),
        ({"openstack": _power("openstack", bound=0.04)}, "not at the registered bound"),
        ({"openstack": _power("openstack") | {"by_level": {}}}, "power at levels"),
        (
            {
                "openstack": _power("openstack")
                | {
                    "by_level": {
                        "0.95": {"bound": 0.03, "power": 1.2, "mc_se": 0.0, "detectable": 0.012}
                    }
                }
            },
            "power 1.2",
        ),
        ({"openstack": []}, "not a mapping"),
    ],
)
def test_a_window_below_its_projection_needs_its_power_at_the_realised_size(
    admitted, powers: Any, match: str
) -> None:
    admitted("openstack", "wikimedia")
    reports = {
        "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001, changes=1_999),
        "wikimedia": _gerrit_report("wikimedia", 0.01, 0.05, 0.001),
    }
    with pytest.raises(ValueError, match=match):
        _h1(reports, {o: _gerrit_sim(o) for o in reports}, powers=powers)


def test_a_replication_member_below_its_projection_carries_its_power(frozen) -> None:
    frozen("apache")
    cells = {"apache": _replication_cell(0.01, 0.02, 0.001, changes=1_999)}
    se = (0.9 * 0.1 / 1_000) ** 0.5
    power = _power("apache", cells=1) | {
        "by_level": {
            "0.975": {"lift": 0.05, "bound": 0.03, "power": 0.9, "mc_se": se, "detectable": 0.012}
        }
    }
    out = replication_gate(cells, simulations=_SIM, powers={"apache": power})
    assert out["below_projection"] == ["apache"]
    assert out["cells"]["apache"]["size"]["power"] == {
        0.975: {"power": 0.9, "mc_se": se, "detectable": 0.012, "detectable_above": None}
    }
    with pytest.raises(ValueError, match="no power-at-size artifact"):
        replication_gate(cells, simulations=_SIM)


def test_own_against_base_refuses_a_change_in_both_halves() -> None:
    from sphragis.experiment.decomposition import base_clusters

    def rows(ids: list[str]) -> list[dict]:
        return [{"id": i, "change_id": "shared", "exact_match": 1.0} for i in ids]

    results = {
        "retrieval-k1:o-a|o-a": rows(["1"]),
        "retrieval-k1:o-b|o-b": rows(["2"]),
        "base|o-a": rows(["1"]),
        "base|o-b": rows(["2"]),
    }
    with pytest.raises(ValueError, match="appear in both halves"):
        base_clusters(results, org="o", seed=None, condition="retrieval-k1")
    del results["base|o-b"]
    with pytest.raises(ValueError, match="base model was not scored on o-b"):
        base_clusters(results, org="o", seed=None, condition="retrieval-k1")


def test_a_test_read_without_its_registered_sensitivities_is_refused() -> None:
    report = _replication_cell(0.01, 0.02, 0.001)
    assert set(require_sensitivities(report, org="apache")) == set(REGISTERED_SENSITIVITIES)
    lacking = {**report, "without": {"ai_assisted": report["without"]["ai_assisted"]}}
    with pytest.raises(ValueError, match="lacks its registered sensitivity 'backport_only'"):
        require_sensitivities(lacking, org="apache")
    # An entry that was neither read nor recorded unreadable was not read.
    empty = {**report, "without": {**report["without"], "backport_only": {"listed": 2}}}
    with pytest.raises(ValueError, match="'backport_only'"):
        require_sensitivities(empty, org="apache")
    # Read, but at no interval for the read's level.
    hollow = {"estimate": 0.0, "intervals": {}}
    with pytest.raises(ValueError, match="'backport_only'"):
        require_sensitivities(
            {**report, "without": {**report["without"], "backport_only": hollow}}, org="apache"
        )
    noted = {**report, "without": {**report["without"], "backport_only": {"unreadable": "x"}}}
    assert require_sensitivities(noted, org="apache")["backport_only"] == {"unreadable": "x"}


def test_the_replication_gate_reads_meaningful_against_the_registered_metrics_sesoi(
    frozen,
) -> None:
    """A lower bound between exact match's SESOI and the registered metric's is not meaningful."""
    frozen("apache")
    registered = decomposition.metric_sesoi(REGISTERED_METRIC)
    assert registered is not None and registered > decomposition.SESOI
    low = (decomposition.SESOI + registered) / 2
    out = replication_gate(
        {"apache": _replication_cell(low, 0.05, 0.0001)}, simulations={"apache": _sim(0.03)}
    )
    assert out["cells"]["apache"]["verdict"] == "supported"
    assert not out["cells"]["apache"]["meaningful"]


def test_the_development_gate_reads_each_metric_against_its_own_sesoi() -> None:
    admitted = ("openstack", "qt")
    results = _results(_by_relation(0.75, 0.25, 0.25), orgs=admitted)
    for rows in results.values():
        for row in rows:
            row["logprob_per_token"] = row["exact_match"] - 1.0

    def gate(metric: str) -> dict[str, Any]:
        return decomposition_gate(
            results,
            admitted=admitted,
            seeds=SEEDS,
            metric=metric,
            bootstrap_seed=0,
            resamples=1_000,
            detectable=DETECTABLE,
        )

    assert gate("exact_match")["sesoi"] == decomposition.SESOI
    on_likelihood = gate(REGISTERED_METRIC)
    assert on_likelihood["metric"] == REGISTERED_METRIC
    assert on_likelihood["sesoi"] == decomposition.metric_sesoi(REGISTERED_METRIC)
    with pytest.raises(ValueError, match="logprob has no registered SESOI"):
        gate("logprob")


def test_a_missing_likelihood_sesoi_is_named_rather_than_read_as_unregistered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decomposition, "LIKELIHOOD_SESOI", tmp_path / "absent.json")
    with pytest.raises(FileNotFoundError, match="absent.json registers logprob_per_token"):
        decomposition.metric_sesoi("logprob_per_token")
    assert decomposition.metric_sesoi("logprob") is None


def _drawn(prefix: str, cpp: int, other: int) -> list[dict[str, Any]]:
    return [{"id": f"{prefix}:{i}", "path": "a.cpp"} for i in range(cpp)] + [
        {"id": f"{prefix}:o{i}", "path": "a.py"} for i in range(other)
    ]


def test_each_half_gets_an_arm_matched_to_its_sibling_and_is_scored_on_itself() -> None:
    train = {"qt-a": _drawn("a", cpp=7, other=3), "qt-b": _drawn("b", cpp=4, other=6)}
    pool = _drawn("aosp", cpp=20, other=20)
    rows, scored_on = decomposition.matched_foreign_arms(
        train, pool, org="qt", source="aosp", seed=5
    )
    assert scored_on == {"foreign-aosp-for-qt-b": "qt-a", "foreign-aosp-for-qt-a": "qt-b"}
    for arm, sibling in (("foreign-aosp-for-qt-b", "qt-b"), ("foreign-aosp-for-qt-a", "qt-a")):
        assert len(rows[arm]) == len(train[sibling])
        assert sum(map(decomposition.is_cpp, rows[arm])) == sum(
            map(decomposition.is_cpp, train[sibling])
        )
    again, _ = decomposition.matched_foreign_arms(train, pool, org="qt", source="aosp", seed=5)
    assert again == rows


def test_foreign_arms_need_the_organizations_two_halves() -> None:
    with pytest.raises(ValueError, match="qt's halves"):
        decomposition.matched_foreign_arms(
            {"qt-a": [], "openstack-b": []}, [], org="qt", source="aosp", seed=1
        )


def test_each_foreign_sources_span_is_the_one_its_pool_was_registered_over() -> None:
    from sphragis.corpus.cli import REST_PERMITTED
    from sphragis.corpus.windows import WINDOWS

    assert set(decomposition.FOREIGN_SPANS) == set(decomposition.FOREIGN_SOURCES)
    chromium = REST_PERMITTED["chromium-review.googlesource.com"].scope
    assert chromium is not None
    assert decomposition.FOREIGN_SPANS["chromium"] == (
        chromium.created_from,
        chromium.created_before,
    )
    assert decomposition.FOREIGN_SPANS["fuchsia"] == WINDOWS["train"]
    aosp = REST_PERMITTED["android-review.googlesource.com"].scope
    assert aosp is not None
    assert decomposition.FOREIGN_SPANS["aosp"] == (aosp.created_from, aosp.created_before)


def test_chromium_is_the_registered_foreign_source() -> None:
    """Research log, 2026-10-27: Chromium's pool covers every matched draw, first in the order."""
    assert decomposition.FOREIGN_SOURCE == "chromium"
    design = decomposition.registered_design(("openstack", "qt"))
    assert design["H2"] == (("qt", "chromium"),)
    assert design["foreign_source"] == "chromium"
    assert decomposition.registered_design(("openstack", "wikimedia"))["foreign_source"] is None


@pytest.mark.parametrize(
    ("registered", "source", "message"),
    [
        (None, "chromium", "no foreign source is registered"),
        ("chromium", "fuchsia", "registered foreign source is chromium, not fuchsia"),
    ],
)
def test_an_h2_step_against_an_unregistered_source_is_refused(
    monkeypatch: pytest.MonkeyPatch, registered: str | None, source: str, message: str
) -> None:
    _registered_source(monkeypatch, registered)
    with pytest.raises(ValueError, match=message):
        decomposition.require_registered_source(source)


def test_an_h2_step_against_the_registered_source_runs() -> None:
    decomposition.require_registered_source("chromium")


def test_the_exploratory_arm_runs_against_fuchsia_alone() -> None:
    """Fuchsia is H2's exploratory second source; it never stands in for the registered one."""
    decomposition.require_registered_source("fuchsia", exploratory=True)
    with pytest.raises(ValueError, match="exploratory foreign source is fuchsia, not aosp"):
        decomposition.require_registered_source("aosp", exploratory=True)
    with pytest.raises(ValueError, match="exploratory foreign source is fuchsia, not chromium"):
        decomposition.require_registered_source("chromium", exploratory=True)
    with pytest.raises(ValueError, match="registered foreign source is chromium, not fuchsia"):
        decomposition.require_registered_source("fuchsia")


@pytest.mark.parametrize(
    ("low", "high", "margin", "outcome"),
    [
        (0.002, 0.03, 0.0161, "supported"),
        (0.002, 0.012, 0.0161, "supported, below SESOI"),
        (-0.001, 0.012, 0.0161, "bounded"),
        (-0.001, 0.03, 0.0161, "inconclusive"),
        # Without a registered sensitivity analysis nothing reads below δ.
        (0.002, 0.012, None, "supported"),
        (-0.001, 0.012, None, "inconclusive"),
    ],
)
def test_four_way_reads_zero_and_the_sesoi_together(
    low: float, high: float, margin: float | None, outcome: str
) -> None:
    from sphragis.experiment.decomposition import four_way

    assert four_way(low, high, margin=margin) == outcome


def test_a_cell_carries_its_four_way_outcome_beside_an_unchanged_verdict() -> None:
    read = decomposition.read_intervals({0.95: (0.002, 0.012)}, {0.95: 0.01}, sesoi=0.0161)
    assert read["verdicts"] == {0.95: "supported"}
    assert read["four_way"] == {0.95: "supported, below SESOI"}


def test_the_registered_pool_is_the_one_the_stop_rule_covered() -> None:
    """The digest is the coverage artifact's, never typed apart from it."""
    coverage = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "datasets/results/foreign-pool-coverage-chromium.json"
        ).read_text()
    )
    assert coverage["stop_rule"]["covers_every_draw"]
    assert coverage["stop_rule"]["digest"] == decomposition.FOREIGN_POOL_SHA256


def test_the_exploratory_pool_is_the_one_its_stop_rule_covered() -> None:
    source = decomposition.EXPLORATORY_FOREIGN_SOURCE
    coverage = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / f"datasets/results/foreign-pool-coverage-{source}.json"
        ).read_text()
    )
    assert coverage["source"] == source and coverage["stop_rule"]["against"] == "qt"
    assert coverage["stop_rule"]["covers_every_draw"]
    assert coverage["stop_rule"]["digest"] == decomposition.EXPLORATORY_POOL_SHA256


def test_each_source_trains_on_its_own_registered_pool() -> None:
    assert decomposition.registered_pool("chromium") == decomposition.FOREIGN_POOL_SHA256
    assert decomposition.registered_pool("fuchsia", exploratory=True) == (
        decomposition.EXPLORATORY_POOL_SHA256
    )
    for source, exploratory in (("fuchsia", False), ("chromium", True), ("aosp", True)):
        with pytest.raises(ValueError, match="foreign source is"):
            decomposition.registered_pool(source, exploratory=exploratory)


# --- Stage 1 report rules (sphragis#253): the calibrated bounded side, withdrawal, the small
# window, the mixed row and the "below δ" legend.

_DELTA = 0.0161


def test_the_bounded_test_p_mirrors_the_upper_bound_at_whole_alpha_counts() -> None:
    """Share of draws at or above δ below alpha exactly when the percentile high is below δ."""
    from sphragis.experiment.across import bounded_p
    from sphragis.measure.stats import one_sided_alpha, percentile_interval

    rng = random.Random(5)
    for trial in range(200):
        centre = rng.uniform(-0.01, 0.03)
        draws = [rng.gauss(centre, 0.004) for _ in range(10_000)]
        for level in (0.975, 0.95):
            _, high = percentile_interval(draws, level)
            assert (bounded_p(draws, _DELTA) < one_sided_alpha(level)) == (high < _DELTA), trial
    # "At or above": a draw exactly at δ counts against bounded, as a draw at zero counts
    # against supported in `one_sided_p`.
    assert bounded_p([_DELTA, 0.0], _DELTA) == 0.5
    with pytest.raises(ValueError, match="no bootstrap draws"):
        bounded_p([], _DELTA)


@pytest.mark.parametrize(
    ("p_bounded", "verdict", "four"),
    [
        # Upper bound below δ, bounded-test p below the calibrated critical p: bounded.
        (0.001, "bounded", "bounded"),
        # Upper bound below δ, its p above the critical p (though below alpha): not bounded.
        (0.004, "inconclusive", "inconclusive"),
    ],
)
def test_a_calibrated_cell_reads_bounded_only_below_its_critical_p(
    p_bounded: float, verdict: str, four: str
) -> None:
    out = read_intervals(
        {0.975: (-0.004, 0.012)},
        {0.975: 0.008},
        sesoi=_DELTA,
        p=0.3,
        critical={0.975: 0.003},
        p_bounded=p_bounded,
    )
    assert out["verdicts"] == {0.975: verdict}
    assert out["four_way"] == {0.975: four}
    assert out["below"] == {0.975: verdict == "bounded"}


def test_a_calibrated_cell_supported_reads_below_delta_only_below_its_critical_p() -> None:
    def read(p_bounded: float) -> dict:
        return read_intervals(
            {0.975: (0.002, 0.012)},
            {0.975: 0.008},
            sesoi=_DELTA,
            p=0.0001,
            critical={0.975: 0.003},
            p_bounded=p_bounded,
        )

    assert read(0.001)["four_way"] == {0.975: "supported, below SESOI"}
    assert read(0.004)["four_way"] == {0.975: "supported"}
    assert read(0.004)["verdicts"] == {0.975: "supported"}


def test_an_uncalibrated_cell_reads_bounded_on_its_upper_bound_alone() -> None:
    out = read_intervals({0.975: (-0.004, 0.012)}, {0.975: 0.008}, sesoi=_DELTA)
    assert out["verdicts"] == {0.975: "bounded"} and out["below"] == {0.975: True}
    # With no registered bound a level is never below δ.
    assert read_intervals({0.975: (-0.004, 0.012)}, {}, sesoi=_DELTA)["below"] == {0.975: False}


def test_a_calibrated_read_needs_both_one_sided_ps() -> None:
    for kwargs in ({"p": 0.3}, {"p_bounded": 0.001}):
        with pytest.raises(ValueError, match="one-sided p and bounded-test p"):
            read_intervals(
                {0.975: (-0.004, 0.012)},
                {0.975: 0.008},
                sesoi=_DELTA,
                critical={0.975: 0.003},
                **kwargs,
            )


def _calibrated_coprimary(reports: dict, sims: dict, *, critical: float) -> tuple[dict, dict]:
    other = {o: _on_other(r) for o, r in reports.items()}
    other_sims = {o: _on_other(sim) for o, sim in sims.items()}
    other["openstack"]["k_from"] |= {"calibrated": True, "critical_p": {"0.95": critical}}
    other["openstack"]["sensitivity"]["calibrated"] = True
    other_sims["openstack"]["calibrated"] = True
    other_sims["openstack"]["by_target"]["sizing_bound_90"]["critical_p"] = {"0.95": critical}
    return other, other_sims


@pytest.mark.parametrize(("p_bounded", "verdict"), [(0.001, "bounded"), (0.004, "inconclusive")])
def test_the_confirmatory_gate_reads_a_calibrated_cell_bounded_below_its_critical_p(
    admitted, p_bounded: float, verdict: str
) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, -0.004, 0.012, 0.3) for o in ("openstack", "wikimedia")}
    sims = {o: _gerrit_sim(o) for o in reports}
    other, other_sims = _calibrated_coprimary(reports, sims, critical=0.003)
    other["openstack"]["p_bounded"] = p_bounded
    out = _h1(reports, sims, coprimary=other, coprimary_sims=other_sims)
    assert out["coprimary_cells"]["openstack"]["verdicts"] == {0.95: verdict}
    assert out["coprimary_cells"]["openstack"]["p_bounded"] == p_bounded
    assert out["verdicts"] == {"H1": verdict}


def test_the_confirmatory_gate_refuses_a_calibrated_cell_without_its_bounded_test_p(
    admitted,
) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, -0.004, 0.012, 0.3) for o in ("openstack", "wikimedia")}
    sims = {o: _gerrit_sim(o) for o in reports}
    other, other_sims = _calibrated_coprimary(reports, sims, critical=0.003)
    del other["openstack"]["p_bounded"]
    with pytest.raises(ValueError, match="carries no bounded-test p"):
        _h1(reports, sims, coprimary=other, coprimary_sims=other_sims)
    # An uncalibrated cell is read on its interval, which its p would only repeat.
    del reports["wikimedia"]["p_bounded"]
    other, other_sims = _calibrated_coprimary(reports, sims, critical=0.003)
    other["openstack"]["p_bounded"] = 0.001
    assert _h1(reports, sims, coprimary=other, coprimary_sims=other_sims)["verdicts"] == {
        "H1": "bounded"
    }


@pytest.mark.parametrize(
    ("p_bounded", "match"),
    [
        (0.4, "disagree at 0.95"),  # high 0.012 is below δ, so its p must be below 0.025
        (1.5, r"not in \[0, 1\]"),
        (True, r"not in \[0, 1\]"),
    ],
)
def test_the_confirmatory_gate_refuses_a_bounded_test_p_from_other_draws(
    admitted, p_bounded: Any, match: str
) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, -0.004, 0.012, 0.3) for o in ("openstack", "wikimedia")}
    reports["openstack"]["p_bounded"] = p_bounded
    with pytest.raises(ValueError, match=match):
        _h1(reports, {o: _gerrit_sim(o) for o in reports})


def _failed_battery(*failed: str) -> dict:
    """A recorded battery (`rq1_pilot.py`'s `outcome_neutral`) whose named checks failed."""
    names = ["non_degeneracy"]
    checks = [{"name": n, "passed": True} for n in names if n not in failed]
    return {
        "lora_rank": 32,
        "apparatus_holds": not failed,
        "checks": checks + [{"name": n, "passed": False} for n in failed],
    }


def _failed_check_5(convention: str, fraction: float, **evidence: Any) -> dict:
    """The battery `partition_pilot.py --planted` writes when a test read's check 5 fails."""
    org = evidence.pop("org", None)
    battery = _failed_battery("planted_convention") | ({} if org is None else {"org": org})
    battery["checks"][-1]["evidence"] = {
        "convention": convention,
        "fraction": fraction,
        "verdict": "mixed",
        **evidence,
    }
    return battery


def _two_levels(org: str, low: float, high: float, p: float, **kwargs: Any) -> tuple[dict, dict]:
    """`org`'s report and simulation under the registration with H2 confirmatory: three H1
    organizations on two scores make six cells, read at Holm's 97.5% and 95%."""
    report = _gerrit_report(org, low, high, p, cells=6, **kwargs)
    bound = report["bounds"][0.95]
    report |= {
        "levels": [0.975, 0.95],
        "intervals": {0.975: {"low": low, "high": high}, 0.95: {"low": low, "high": high}},
        "bounds": {0.975: bound, 0.95: bound},
    }
    sim = _gerrit_sim(org, bound, cells=6)
    at = {"by_cells": {"6": {"minimum_detectable_effect": bound}}}
    sim["by_target"]["sizing_bound_90"]["by_level"] = {"0.975": at, "0.95": at}
    return report, sim


def test_a_withdrawn_qt_leaves_h1_alone_confirmatory_at_95(admitted) -> None:
    admitted("openstack", "wikimedia", "qt")
    pairs = {o: _two_levels(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    # Qt not withdrawn: its H1 reports and its H2 read are owed.
    with pytest.raises(ValueError, match=r"no reports for \['qt'\]"):
        _h1(reports, sims)
    out = confirmatory_gate(
        reports,
        simulations=sims,
        coprimary={o: _on_other(r) for o, r in reports.items()},
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
        withdrawn={"qt": _failed_battery("leakage:qt-a")},
    )
    assert out["design"]["H1"] == ("openstack", "wikimedia")
    assert out["design"]["admitted"] == ("openstack", "wikimedia", "qt")
    assert out["design"]["H2"] == () and out["design"]["withdrawn"] == ("qt",)
    assert out["withdrawn"] == {"qt": ["leakage:qt-a"]}
    assert out["holm_levels"] == [0.95]
    assert out["verdicts"] == {"H1": "pass"} and out["passed_at"] == {"H1": 0.95}
    # The reports are still checked against the registration: six cells, two levels.
    assert set(out["cells"]["openstack"]["verdicts"]) == {0.975, 0.95}


def test_a_withdrawn_organization_is_read_over_the_rest(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {"wikimedia": _gerrit_report("wikimedia", 0.01, 0.05, 0.001)}
    out = confirmatory_gate(
        reports,
        simulations={"wikimedia": _gerrit_sim("wikimedia")},
        coprimary={"wikimedia": _on_other(reports["wikimedia"])},
        coprimary_simulations={"wikimedia": _on_other(_gerrit_sim("wikimedia"))},
        withdrawn={"openstack": _failed_battery("positive_control_crossed:openstack")},
    )
    assert out["design"]["H1"] == ("wikimedia",)
    assert out["verdicts"] == {"H1": "pass"}
    # The withdrawn organization's report is not read, and one passed is refused.
    with pytest.raises(ValueError, match="outside"):
        confirmatory_gate(
            {**reports, "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001)},
            simulations={"wikimedia": _gerrit_sim("wikimedia")},
            coprimary={"wikimedia": _on_other(reports["wikimedia"])},
            coprimary_simulations={"wikimedia": _on_other(_gerrit_sim("wikimedia"))},
            withdrawn={"openstack": _failed_battery("positive_control_crossed:openstack")},
        )


@pytest.mark.parametrize(
    ("withdrawn", "match"),
    [
        ({"qt": _failed_battery("leakage:qt-a")}, "not among the admitted"),
        ({"chromium": _failed_battery("leakage:chromium")}, "H2_WITHDRAWN"),
        # A string is no evidence, and a battery that held withdraws nothing.
        ({"wikimedia": "check 5"}, "not a recorded battery"),
        ({"wikimedia": {"checks": []}}, "not a recorded battery"),
        ({"wikimedia": _failed_battery()}, r"failed no check that withdraws \(2 to 6,"),
        # Check 1 is a reported measurement: its failure withdraws nothing.
        ({"wikimedia": _failed_battery("contamination:wikimedia-a")}, "failed no check"),
        # One run's own check 2 is reported; check 2 is read crossed over the cell's runs.
        ({"wikimedia": _failed_battery("positive_control:wikimedia-a|s1")}, "failed no check"),
        (["wikimedia"], "must map organizations to batteries"),
        # A foreign arm's failure is H2's: Qt stays in H1 (check 4).
        (
            {"wikimedia": _failed_battery("leakage:foreign-chromium-for-wikimedia-a->wikimedia-b")},
            "not a foreign arm's",
        ),
        # A foreign adapter failing check 3 is the foreign source's failure too.
        (
            {"wikimedia": _failed_battery("manipulation:foreign-chromium-for-wikimedia-a|s1")},
            "not a foreign arm's",
        ),
        # Another organization's battery, a malformed flag, a battery that says it held.
        ({"wikimedia": _failed_battery("leakage:openstack-a")}, "another organization's"),
        # A label naming its halves and another's is not the organization's alone.
        (
            {"wikimedia": _failed_battery("leakage:wikimedia-a->openstack-b")},
            "another organization's",
        ),
        (
            {
                "wikimedia": _failed_battery("non_degeneracy")
                | {
                    "checks": [
                        {
                            "name": "leakage:foreign-chromium-for-openstack-a->openstack-b",
                            "passed": True,
                        },
                        {"name": "non_degeneracy", "passed": False},
                    ]
                }
            },
            "another organization's",
        ),
        ({"wikimedia": {"checks": [{"name": "non_degeneracy"}]}}, "records no pass flag"),
        (
            {"wikimedia": {"checks": [{"name": "non_degeneracy", "passed": "no"}]}},
            "records no pass flag",
        ),
        (
            {"wikimedia": _failed_battery("non_degeneracy") | {"apparatus_holds": True}},
            "says it held",
        ),
        (
            {
                "openstack": _failed_battery("non_degeneracy"),
                "wikimedia": _failed_battery("leakage:wikimedia-a"),
            },
            "every admitted organization",
        ),
        # A failed check 5 says which plant failed, and only the registered one withdraws.
        (
            {"wikimedia": _failed_battery("planted_convention") | {"org": "wikimedia"}},
            "names no plant",
        ),
        ({"wikimedia": _failed_check_5("marker", 0.5, org="wikimedia")}, "its registered plant"),
        (
            {
                "wikimedia": _failed_check_5(
                    "code", 1.0, org="wikimedia", reason="trained at 1900, not 1850"
                )
            },
            "read another run, so it did not fail",
        ),
        ({"wikimedia": _failed_check_5("code", 1.0)}, "names no organization"),
        (
            {"wikimedia": _failed_check_5("code", 1.0, org="wikimedia", verdict="pass")},
            "no failing verdict",
        ),
        (
            {"wikimedia": _failed_check_5("code", 1.0, org="wikimedia", verdict=None)},
            "no failing verdict",
        ),
        (
            {"wikimedia": _failed_battery("non_degeneracy") | {"org": "qt"}},
            "another organization's",
        ),
    ],
)
def test_a_withdrawal_names_an_admitted_organization_and_its_check(
    admitted, withdrawn: Any, match: str
) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    sims = {o: _gerrit_sim(o) for o in reports}
    with pytest.raises(ValueError, match=match):
        confirmatory_gate(
            reports,
            simulations=sims,
            coprimary={o: _on_other(r) for o, r in reports.items()},
            coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
            withdrawn=withdrawn,
        )


@pytest.mark.parametrize(
    "evidence", [{}, {"reason": "degenerate adapter arms ['s1']", "verdict": "pass"}]
)
def test_a_gerrit_organization_failing_its_registered_plant_alone_is_withdrawn(
    admitted, evidence: dict
) -> None:
    admitted("openstack", "wikimedia")
    report = _gerrit_report("wikimedia", 0.01, 0.05, 0.001)
    out = confirmatory_gate(
        {"wikimedia": report},
        simulations={"wikimedia": _gerrit_sim("wikimedia")},
        coprimary={"wikimedia": _on_other(report)},
        coprimary_simulations={"wikimedia": _on_other(_gerrit_sim("wikimedia"))},
        withdrawn={"openstack": _failed_check_5("code", 1.0, org="openstack", **evidence)},
    )
    assert out["withdrawn"] == {"openstack": ["planted_convention"]}
    assert out["design"]["H1"] == ("wikimedia",)


def test_a_rank_256_withdrawal_is_the_gerrit_reruns_alone(admitted) -> None:
    admitted("openstack", "wikimedia")
    report = _gerrit_report("wikimedia", 0.01, 0.05, 0.001)
    record = _failed_check_5("code", 1.0, org="openstack") | {"lora_rank": 256}

    def gate(rank: int) -> dict:
        at_rank = report | {"lora_rank": rank}
        return confirmatory_gate(
            {"wikimedia": at_rank},
            simulations={"wikimedia": _gerrit_sim("wikimedia")},
            coprimary={"wikimedia": _on_other(at_rank)},
            coprimary_simulations={"wikimedia": _on_other(_gerrit_sim("wikimedia"))},
            withdrawn={"openstack": record},
            lora_rank=rank,
        )

    assert gate(256)["rerun"]["withdrawn"] == {"openstack": ["planted_convention"]}
    with pytest.raises(ValueError, match="which this gate at 32 does not read"):
        gate(32)


def _plant_reading(org: str, convention: str, fraction: float, failed: int = 4) -> dict:
    """A `planted_check.py` artifact whose first `failed` runs of ten did not pass."""
    return {
        "kind": "planted_check",
        "org": org,
        "convention": convention,
        "fraction": fraction,
        "rule_met": failed == 0,
        "by_run": [
            {
                "file": f"p{k}.json",
                "partition": k,
                "metric": "logprob_per_token",
                "passed": k >= failed,
                "projected_pass": 0.99,
                "evidence": {
                    "convention": convention,
                    "fraction": fraction,
                    "verdict": "pass" if k >= failed else "mixed",
                },
            }
            for k in range(10)
        ],
    }


def _withdrawn_on(org: str, *readings: dict) -> dict:
    return {
        "org": org,
        "lora_rank": 32,
        "apparatus_holds": False,
        "checks": [
            {
                "name": f"planted_convention:{org}|{r['convention']}{r['fraction']}",
                "passed": r["rule_met"],
                "evidence": r,
            }
            for r in readings
        ],
    }


def test_a_member_failing_every_plant_is_withdrawn_and_the_family_read_over_the_other(
    frozen, monkeypatch: pytest.MonkeyPatch
) -> None:
    frozen("apache", "dotnet")
    monkeypatch.delitem(cells.PLANT_BY_ORG, "dotnet")
    code, marker = _plant_reading("dotnet", "code", 1.0), _plant_reading("dotnet", "marker", 0.5)
    record = json.loads(json.dumps(_withdrawn_on("dotnet", code, marker)))
    out = replication_gate({"apache": _GOOD}, simulations=_SIM, withdrawn={"dotnet": record})
    assert out["withdrawn"] == {
        "dotnet": ["planted_convention:dotnet|code1.0", "planted_convention:dotnet|marker0.5"]
    }
    assert set(out["cells"]) == {"apache"} and out["members"] == ("apache", "dotnet")
    assert out["partial_conjunction"]["at_least"] == 1
    # One plant failed: the other is still owed, or it passed and is the check 5.
    passed = _plant_reading("dotnet", "marker", 0.5, failed=0)
    for readings in ((code,), (marker,), (code, code), (code, passed), (code, marker, marker)):
        with pytest.raises(ValueError, match="only when every plant"):
            replication_gate(
                {"apache": _GOOD},
                simulations=_SIM,
                withdrawn={"dotnet": _withdrawn_on("dotnet", *readings)},
            )


@pytest.mark.parametrize(
    "check",
    [
        "positive_control_crossed",
        "manipulation:dotnet-a|s1",
        "leakage:dotnet-a",
        "planted_convention",
        "non_degeneracy",
    ],
)
def test_a_rank_256_withdrawal_leaves_the_registered_gate_as_it_is(
    frozen, monkeypatch: pytest.MonkeyPatch, check: str
) -> None:
    """The rerun cannot change a verdict, so its record withdraws from the rerun's gate alone."""
    frozen("apache", "dotnet")
    monkeypatch.setitem(cells.PLANT_BY_ORG, "dotnet", ("code", 1.0))
    failed = _failed_check_5("code", 1.0, org="dotnet")
    failed["checks"][-1]["name"] = check
    at_256 = {"dotnet": failed | {"lora_rank": 256}}
    with pytest.raises(ValueError, match="which this gate at 32 does not read"):
        replication_gate({"apache": _GOOD}, simulations=_SIM, withdrawn=at_256)
    rerun = {"apache": _GOOD | {"lora_rank": 256}}
    # A record that names no rank could be either's, so neither gate takes it.
    unranked = {k: v for k, v in failed.items() if k != "lora_rank"}
    for rank, cells_ in ((32, {"apache": _GOOD}), (256, rerun)):
        with pytest.raises(ValueError, match="withdrawn at rank {'dotnet': None}"):
            replication_gate(
                cells_, simulations=_SIM, withdrawn={"dotnet": unranked}, lora_rank=rank
            )
    for record in (at_256, {"dotnet": failed}):
        out = replication_gate(rerun, simulations=_SIM, withdrawn=record, lora_rank=256)
        assert out["rerun"]["withdrawn"] == {"dotnet": [check]}


def test_design_reads_the_rest_after_a_withdrawal() -> None:
    spec = design(("openstack", "wikimedia", "qt"), "chromium", withdrawn=("qt",))
    assert spec["H1"] == ("openstack", "wikimedia") and spec["H2"] == ()
    assert spec["exploratory_h2"] == (("openstack", "wikimedia"), ("wikimedia", "openstack"))
    spec = design(("openstack", "wikimedia", "qt"), "chromium", withdrawn=("openstack",))
    assert spec["H1"] == ("wikimedia", "qt") and spec["H2"] == (("qt", "chromium"),)
    with pytest.raises(ValueError, match="never admitted"):
        design(("openstack",), withdrawn=("qt",))
    with pytest.raises(ValueError, match="every admitted organization is withdrawn"):
        design(("openstack",), withdrawn=("openstack",))


def test_the_registered_design_drops_h2_without_qt_or_its_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admitted_ = ("openstack", "wikimedia", "qt")
    assert decomposition.registered_design(admitted_)["H2"] == (("qt", "chromium"),)
    assert decomposition.registered_design(admitted_, withdrawn=("qt",))["H2"] == ()
    assert decomposition.registered_design(admitted_, withdrawn=("wikimedia",))["H2"] == (
        ("qt", "chromium"),
    )
    # With the pair admitted, a withdrawn Chromium leaves Qt no foreign side.
    assert design(("openstack", "qt", "chromium"), withdrawn=("chromium",))["H2"] == ()
    monkeypatch.setattr(decomposition, "FOREIGN_SOURCE", "chromium")
    pair = ("openstack", "qt", "chromium")
    assert decomposition.registered_design(pair, withdrawn=("chromium",))["H2"] == ()


def test_small_window_reads_the_detectable_effect_at_the_realised_size() -> None:
    size = {
        "realised": 1_200,
        "projected": 1_913,
        "power": {
            0.975: {"power": 0.9, "mc_se": 0.01, "detectable": 0.0170},
            0.95: {"power": 0.95, "mc_se": 0.01, "detectable": 0.0150},
        },
    }
    assert small_window(size, _DELTA, 0.975) == (
        "detects +0.0170 at 0.975 at its realised 1200 of 1913 projected, above the SESOI 0.0161"
    )
    # Only the family's first level decides: read at 95% alone, the 97.5% entry says nothing.
    assert small_window(size, _DELTA, 0.95) is None
    size["power"][0.95]["detectable"] = 0.0170
    assert str(small_window(size, _DELTA, 0.95)).startswith("detects +0.0170 at 0.95 ")
    size["power"][0.975]["detectable"] = 0.0160
    assert small_window(size, _DELTA, 0.975) is None
    # At the projection there is no power artifact and nothing to read.
    assert small_window({"realised": 1_913, "projected": 1_913}, _DELTA, 0.975) is None


def test_a_cell_that_cannot_detect_delta_at_its_realised_size_is_exploratory(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {
        "openstack": _gerrit_report("openstack", -0.01, 0.05, 0.3, changes=1_999),
        "wikimedia": _gerrit_report("wikimedia", 0.01, 0.05, 0.001),
    }
    sims = {o: _gerrit_sim(o) for o in reports}
    powers = {"openstack": _power("openstack", detectable=0.02)}
    out = _h1(reports, sims, powers=powers)
    assert out["cells"]["openstack"]["exploratory"].startswith("detects +0.0200 at 0.95")
    assert out["exploratory"] == sorted(["H1:openstack", f"H1:openstack:{COPRIMARY_METRIC}"])
    # Only Wikimedia's cells decide H1, and they pass.
    assert out["verdicts"] == {"H1": "pass"}
    # Detecting δ at the realised size, the same cell stays in and H1 does not pass.
    out = _h1(reports, sims, powers={"openstack": _power("openstack", detectable=0.0161)})
    assert out["exploratory"] == [] and out["cells"]["openstack"]["exploratory"] is None
    assert out["verdicts"] == {"H1": "inconclusive"}


def test_with_every_cell_exploratory_h1_is_not_tested(admitted) -> None:
    admitted(
        "openstack",
    )
    reports = {"openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001, changes=1_999, cells=2)}
    sims = {"openstack": _gerrit_sim("openstack", cells=2)}
    out = _h1(reports, sims, powers={"openstack": _power("openstack", cells=2, detectable=0.03)})
    assert out["verdicts"] == {"H1": "not tested"} and out["passed_at"] == {"H1": None}
    assert out["reading"] == "unresolved" and out["below_sesoi"] == []


def test_a_power_artifact_without_its_detectable_effect_is_refused(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {
        "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001, changes=1_999),
        "wikimedia": _gerrit_report("wikimedia", 0.01, 0.05, 0.001),
    }
    power = _power("openstack")
    del power["by_level"]["0.95"]["detectable"]
    with pytest.raises(ValueError, match="no detectable effect at the realised size"):
        _h1(reports, {o: _gerrit_sim(o) for o in reports}, powers={"openstack": power})


def _at_first_level(*verdicts: str) -> dict:
    return {f"c{i}": {"verdicts": {0.975: v}} for i, v in enumerate(verdicts)}


@pytest.mark.parametrize(
    ("verdicts", "mixed"),
    [
        (("supported", "bounded"), True),
        (("supported", "bounded", "bounded"), True),
        (("supported", "supported"), False),
        (("bounded", "bounded"), False),
        (("supported", "bounded", "inconclusive"), False),
        (("supported", "inconclusive"), False),
    ],
)
def test_is_mixed_is_some_supported_and_the_rest_bounded(verdicts: tuple, mixed: bool) -> None:
    assert is_mixed(_at_first_level(*verdicts), 0.975) is mixed


@pytest.mark.parametrize(
    ("h1", "h2", "expected"),
    [
        ("inconclusive", None, decomposition.MIXED_READING),
        ("inconclusive", "bounded", decomposition.MIXED_READING),
        ("inconclusive", "inconclusive", decomposition.MIXED_READING),
        # H2 passing is "not pass & pass": the organization row, not the mixed one.
        ("inconclusive", "pass", "organization"),
    ],
)
def test_the_mixed_row_reads_when_h2_does_not_pass(h1: str, h2: Any, expected: str) -> None:
    assert reading(h1, h2, mixed=True) == expected
    assert reading(h1, h2) != decomposition.MIXED_READING


def test_the_confirmatory_gate_reads_the_mixed_row(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {
        "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001),
        "wikimedia": _gerrit_report("wikimedia", -0.004, 0.012, 0.3),
    }
    out = _h1(reports, {o: _gerrit_sim(o) for o in reports})
    assert out["verdicts"] == {"H1": "inconclusive"}
    assert out["mixed"] is True and out["reading"] == decomposition.MIXED_READING
    # One cell inconclusive instead of bounded: not mixed.
    reports["wikimedia"] = _gerrit_report("wikimedia", -0.004, 0.02, 0.3)
    out = _h1(reports, {o: _gerrit_sim(o) for o in reports})
    assert out["mixed"] is False and out["reading"] == "unresolved"


def test_below_sesoi_lists_passing_cells_whose_every_upper_bound_is_below_delta() -> None:
    """The Table III legend: a pass reads "below δ" when its upper bounds are below δ."""
    cells: dict[str, dict[str, Any]] = {
        "a": {"intervals": {0.95: {"high": 0.010}, 0.975: {"high": 0.020}}},
        "b": {"intervals": {0.95: {"high": 0.020}, 0.975: {"high": 0.010}}},
    }
    assert below_sesoi({"H1": cells}, {"H1": 0.95}, sesoi=_DELTA) == ["H1:a"]
    assert below_sesoi({"H1": cells}, {"H1": 0.975}, sesoi=_DELTA) == ["H1:b"]
    assert below_sesoi({"H1": cells}, {"H1": None}, sesoi=_DELTA) == []
    # A cell recording its bounded test is read by it, so a calibrated cell's p counts.
    cells["a"]["below"] = {0.95: False}
    assert below_sesoi({"H1": cells}, {"H1": 0.95}, sesoi=_DELTA) == []


def test_a_cell_that_detects_nothing_under_the_bracket_is_exploratory(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {
        "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001, changes=1_999),
        "wikimedia": _gerrit_report("wikimedia", 0.01, 0.05, 0.001),
    }
    power = _power("openstack")
    power["by_level"]["0.95"] |= {"detectable": None, "detectable_above": 0.1}
    out = _h1(reports, {o: _gerrit_sim(o) for o in reports}, powers={"openstack": power})
    assert out["cells"]["openstack"]["exploratory"].startswith("detects nothing up to +0.1000")
    # Neither, or both, is no reading of the size at all.
    for bad in ({"detectable": None, "detectable_above": None}, {"detectable_above": 0.1}):
        power["by_level"]["0.95"] |= {"detectable": 0.012} | bad
        with pytest.raises(ValueError, match="no detectable effect at the realised size"):
            _h1(reports, {o: _gerrit_sim(o) for o in reports}, powers={"openstack": power})


def test_a_level_the_family_does_not_read_decides_no_cell_exploratory(admitted) -> None:
    """Qt withdrawn, H1 is read at 95% alone, so a detectable effect above δ at the unread 97.5%
    leaves the cell in the family."""
    admitted("openstack", "wikimedia", "qt")
    pairs = {
        "openstack": _two_levels("openstack", -0.001, 0.05, 0.3, changes=1_999),
        "wikimedia": _two_levels("wikimedia", 0.01, 0.05, 0.001),
    }
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    entry = {"lift": 0.05, "bound": 0.03, "power": 0.93, "mc_se": _SE_93}
    power = _power("openstack", cells=6) | {
        "by_level": {
            "0.975": entry | {"detectable": 0.020},
            "0.95": entry | {"detectable": 0.012},
        }
    }

    def gate(power_: dict) -> dict:
        return confirmatory_gate(
            reports,
            simulations=sims,
            coprimary={o: _on_other(r) for o, r in reports.items()},
            coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
            powers={"openstack": power_},
            coprimary_powers={"openstack": power_},
            withdrawn={"qt": _failed_battery("leakage:qt-a")},
        )

    out = gate(power)
    assert out["exploratory"] == [] and out["verdicts"] == {"H1": "inconclusive"}
    power["by_level"]["0.95"]["detectable"] = 0.020
    out = gate(power)
    assert "H1:openstack" in out["exploratory"] and out["verdicts"] == {"H1": "pass"}


def test_a_replication_member_that_cannot_detect_delta_leaves_the_conjunction(frozen) -> None:
    """The family is read with the Gerrit cells' rules (Stage 1 report, the GitHub family)."""
    frozen("apache", "llvm")
    cells = {
        "apache": _replication_cell(0.02, 0.05, 0.0001, changes=1_999),
        "llvm": _replication_cell(0.02, 0.05, 0.0001, org="llvm"),
    }
    se = (0.9 * 0.1 / 1_000) ** 0.5
    power = _power("apache", cells=1) | {
        "by_level": {
            "0.975": {"lift": 0.05, "bound": 0.03, "power": 0.9, "mc_se": se, "detectable": 0.25}
        }
    }
    sims = {"apache": _sim(0.03), "llvm": _sim(0.03, "llvm")}
    out = replication_gate(cells, simulations=sims, powers={"apache": power})
    assert out["cells"]["apache"]["exploratory"].startswith("detects +0.2500 at 0.975")
    assert out["exploratory"] == ["apache"]
    assert out["partial_conjunction"]["at_least"] == 1
    power["by_level"]["0.975"]["detectable"] = 0.012
    out = replication_gate(cells, simulations=sims, powers={"apache": power})
    assert out["exploratory"] == [] and out["partial_conjunction"]["at_least"] == 2


def test_a_score_with_every_cell_exploratory_is_named_in_the_reading(admitted) -> None:
    """H1 is registered on s and s'; passing on s with every s' cell exploratory says so."""
    admitted("openstack", "wikimedia")
    reports = {
        o: _gerrit_report(o, 0.01, 0.05, 0.001, changes=1_999) for o in ("openstack", "wikimedia")
    }
    sims = {o: _gerrit_sim(o) for o in reports}
    small = {o: _power(o, detectable=0.05) for o in reports}
    out = confirmatory_gate(
        reports,
        simulations=sims,
        coprimary={o: _on_other(r) for o, r in reports.items()},
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
        powers={o: _power(o) for o in reports},
        coprimary_powers=small,
    )
    assert out["verdicts"] == {"H1": "pass"}
    assert out["scores"][COPRIMARY_METRIC] == "not tested"
    assert out["reading"] == (
        f"within-half; {COPRIMARY_METRIC} not tested (every cell exploratory)"
    )


@pytest.mark.parametrize(
    ("label", "org", "names"),
    [
        ("wikimedia-a|s1", "wikimedia", {"wikimedia"}),
        ("wikimedia-b->wikimedia-a", "wikimedia", {"wikimedia"}),
        ("foreign-chromium-for-qt-a->qt-b", "qt", {"qt"}),
        ("openstack-a", "qt", {"openstack"}),
        ("qt", "qt", set()),
    ],
)
def test_a_checks_label_names_its_organizations_halves(label: str, org: str, names: set) -> None:
    from sphragis.experiment.neutral import labelled_halves

    assert labelled_halves(label) == names


def test_a_whole_organization_label_is_its_own() -> None:
    from sphragis.experiment.neutral import withdrawing_failures

    battery = {"apparatus_holds": False, "checks": [{"name": "leakage:qt", "passed": False}]}
    assert withdrawing_failures(battery, org="qt") == ["leakage:qt"]
    with pytest.raises(ValueError, match="another organization's"):
        withdrawing_failures(battery, org="wikimedia")


# --- H2's test read and the Holm gate over both hypotheses; the spread rule (#253 items 4, 6).

_H2_CRITICAL = {"0.975": 0.0121, "0.95": 0.0255}


def _h2_pair(low: float, high: float, p: float, **kwargs: Any) -> tuple[dict, dict]:
    """Qt's H2 test read on s against Chromium and its simulation: its s cell at Holm's two levels,
    sized at H2's two cells (s and s'), its K and bounds calibrated at the registered K
    (`partitions.registered_coverage`)."""
    report, sim = _two_levels("qt", low, high, p, **kwargs)
    cell = {"hypothesis": "H2", "foreign_source": "chromium"}
    report |= cell
    # At H2's registered K, its K source the coverage rule read there (`k_coverage.py
    # --registered-runs`).
    for record in (report, report["k_from"], report["sensitivity"], sim):
        record["runs"] = decomposition.H2_RUNS
    report["k_from"]["registered_runs"] = decomposition.H2_RUNS
    if isinstance(report.get("positive_control"), dict):
        report["positive_control"]["evidence"]["runs"] = decomposition.H2_RUNS
    # Beside the cell, binding nothing: the joint reading over its K runs.
    report["joint"] = {
        "runs": report["runs"],
        "metric": "logprob_per_token",
        "population": "cpp",
        "summed": {"estimate": 0.04, "low": 0.02, "high": 0.06, "confidence": 0.95},
        "h2": {"foreign": "chromium", "role": "confirmatory"},
    }
    report["k_from"] |= {"cell": ["H2", "chromium"], "calibrated": True, "critical_p": _H2_CRITICAL}
    report["sensitivity"] |= {"cell": ["H2", "chromium"], "cells": 2, "calibrated": True}
    bound = report["bounds"][0.95]
    at = {"by_cells": {"2": {"minimum_detectable_effect": bound}}}
    sim |= cell | {"calibrated": True}
    sim["by_target"]["sizing_bound_90"] |= {
        "by_level": {"0.975": at, "0.95": at},
        "critical_p": _H2_CRITICAL,
    }
    return report, sim


# H2's s' cell's own critical p, calibrated from its own null at K = 40 (research log, 2026-11-13).
_H2_PRIME_CRITICAL = {"0.975": 0.0148, "0.95": 0.0241}


def _h2_prime(report: dict, sim: dict) -> tuple[dict, dict]:
    """H2's s' read twinned from an s read `report` and its simulation `sim` (`_h2_pair`): the same
    runs, changes and numbers, its K source, bounds and critical p its own s' pilot's."""
    prime, prime_sim = _on_other(report), _on_other(sim)
    prime.pop("joint", None)
    prime["k_from"]["critical_p"] = _H2_PRIME_CRITICAL
    prime_sim["by_target"]["sizing_bound_90"]["critical_p"] = _H2_PRIME_CRITICAL
    return prime, prime_sim


def _h2_reads(
    report: dict, sim: dict, prime: tuple[dict, dict] | None = None, **kwargs: Any
) -> dict:
    """`confirmatory_gate`'s H2 arguments: Qt's s read and its s' twin (`_h2_prime`) unless given;
    `kwargs` maps an H2 argument's suffix (`powers`, `spreads`) to its s cell's and s' cell's."""
    prime_report, prime_sim = _h2_prime(report, sim) if prime is None else prime
    out = {
        "h2": {"qt": report},
        "h2_simulations": {"qt": sim},
        "h2_coprimary": {"qt": prime_report},
        "h2_coprimary_simulations": {"qt": prime_sim},
    }
    for suffix, (on_s, on_prime) in kwargs.items():
        out[f"h2_{suffix}"] = on_s
        out[f"h2_coprimary_{suffix}"] = on_prime
    return out


def _full(
    h1: dict[str, tuple[float, float, float]], h2: tuple[float, float, float], **kwargs: Any
) -> dict:
    """The gate over OpenStack, Wikimedia and Qt with H2 confirmatory."""
    pairs = {o: _two_levels(o, *at) for o, at in h1.items()}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    h2_report, h2_sim = _h2_pair(*h2)
    return confirmatory_gate(
        reports,
        simulations=sims,
        coprimary={o: _on_other(r) for o, r in reports.items()},
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
        **_h2_reads(h2_report, h2_sim),
        **kwargs,
    )


_PASS = (0.01, 0.05, 0.001)
_THREE = ("openstack", "wikimedia", "qt")


@pytest.mark.parametrize(
    ("h2", "verdict", "reading_"),
    [
        (_PASS, "pass", "nested"),
        ((-0.004, 0.009, 0.3), "bounded", "within-half"),
        ((-0.004, 0.03, 0.3), "inconclusive", "within-half, organization unresolved"),
    ],
)
def test_the_gate_reads_h2_beside_h1_under_holm(
    admitted, h2: tuple, verdict: str, reading_: str
) -> None:
    admitted(*_THREE)
    out = _full(dict.fromkeys(_THREE, _PASS), h2)
    assert out["verdicts"] == {"H1": "pass", "H2": verdict}
    assert out["holm_levels"] == [0.975, 0.95] and out["reading"] == reading_
    assert out["h2_cells"]["qt"]["critical_p"] == {0.975: 0.0121, 0.95: 0.0255}
    assert out["detectable"]["H2"] == {"qt": {0.975: 0.03, 0.95: 0.03}}


def test_h2_passing_at_the_second_level_after_h1(admitted) -> None:
    """Holm: H1 passes at 97.5%, so H2 is read again at 95%, where its p clears 0.0255."""
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(0.001, 0.03, 0.02)
    # Below zero at 97.5%, above it at 95%: p 0.02 lies between the two alphas.
    h2_report["intervals"][0.975]["low"] = -0.001
    out = _full_with(h2_report, h2_sim)
    assert out["verdicts"] == {"H1": "pass", "H2": "pass"}
    assert out["passed_at"] == {"H1": 0.975, "H2": 0.95}


def test_the_calibrated_h2_cell_reads_its_critical_p(admitted) -> None:
    """Above zero by its interval at 97.5%, its p 0.0123 above the critical 0.0121: not
    supported there; at 95% it is."""
    admitted(*_THREE)
    out = _full(dict.fromkeys(_THREE, _PASS), (0.0001, 0.03, 0.0123))
    assert out["h2_cells"]["qt"]["verdicts"] == {0.975: "inconclusive", 0.95: "supported"}


def test_the_gate_needs_h2s_read_exactly_when_the_design_has_its_cell(admitted) -> None:
    admitted(*_THREE)
    pairs = {o: _two_levels(o, *_PASS) for o in _THREE}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    kwargs: dict[str, Any] = {
        "simulations": sims,
        "coprimary": {o: _on_other(r) for o, r in reports.items()},
        "coprimary_simulations": {o: _on_other(s) for o, s in sims.items()},
    }
    with pytest.raises(ValueError, match="H2 reports must map"):
        confirmatory_gate(reports, **kwargs)
    # Qt withdrawn: no H2 cell, so an H2 read given is refused.
    h2_report, h2_sim = _h2_pair(*_PASS)
    rest = {o: r for o, r in reports.items() if o != "qt"}
    rest_kwargs: dict[str, Any] = {
        k: {o: x for o, x in v.items() if o != "qt"} for k, v in kwargs.items()
    }
    with pytest.raises(ValueError, match="the design has no confirmatory H2 cell"):
        confirmatory_gate(
            rest,
            **rest_kwargs,
            h2={"qt": h2_report},
            h2_simulations={"qt": h2_sim},
            withdrawn={"qt": _failed_battery("leakage:qt-a")},
        )
    # Its s' read alone is refused the same way.
    prime, _ = _h2_prime(h2_report, h2_sim)
    with pytest.raises(ValueError, match="the design has no confirmatory H2 cell"):
        confirmatory_gate(
            rest,
            **rest_kwargs,
            h2_coprimary={"qt": prime},
            withdrawn={"qt": _failed_battery("leakage:qt-a")},
        )


def test_an_h1_read_given_as_h2s_is_refused(admitted) -> None:
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    for name in ("hypothesis", "foreign_source"):
        del h2_report[name]
    with pytest.raises(ValueError, match=r"qt: the read is of the cell \('H1', None\)"):
        _full_with(h2_report, h2_sim)


def test_h2s_reads_draw_the_test_chains_h1s_did(admitted) -> None:
    admitted(*_THREE)
    for on_other in (False, True):
        h2_report, h2_sim = _h2_pair(*_PASS)
        prime = _h2_prime(h2_report, h2_sim)
        _full_with(h2_report, h2_sim, prime)
        given = prime[0] if on_other else h2_report
        given["cluster_unit"] = given["cluster_unit"] | {"test_sha256": "d" * 64}
        with pytest.raises(ValueError, match="qt: its test reads drew different test chain"):
            _full_with(h2_report, h2_sim, prime)


def _full_with(
    h2_report: dict, h2_sim: dict, prime: tuple[dict, dict] | None = None, **kwargs: Any
) -> dict:
    """The gate over every H1 cell passing, with H2's s read given and its s' read `prime` (the
    s read's twin unless given)."""
    pairs = {o: _two_levels(o, *_PASS) for o in _THREE}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    return confirmatory_gate(
        reports,
        simulations=sims,
        coprimary={o: _on_other(r) for o, r in reports.items()},
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
        **_h2_reads(h2_report, h2_sim, prime),
        **kwargs,
    )


def test_an_h2_cell_that_cannot_detect_delta_leaves_h1_alone_at_95(admitted) -> None:
    """The two-step read: H2 exploratory at the design's 97.5% drops out, and H1 is read at the
    95% of the family that remains, where a 97.5%-only shortfall decides nothing."""
    admitted(*_THREE)
    entry = {"lift": 0.05, "bound": 0.03, "power": 0.93, "mc_se": _SE_93}
    h2_power = _power("qt", cells=2) | {
        "by_level": {
            "0.975": entry | {"detectable": 0.02},
            "0.95": entry | {"detectable": 0.012},
        }
    }
    h2_report, h2_sim = _h2_pair(*_PASS, changes=1_999)
    h1 = {o: _two_levels(o, *_PASS) for o in _THREE}
    h1["openstack"] = _two_levels("openstack", -0.001, 0.05, 0.3, changes=1_999)
    h1_power = _power("openstack", cells=6) | {"by_level": h2_power["by_level"]}
    reports = {o: r for o, (r, _) in h1.items()}
    sims = {o: s for o, (_, s) in h1.items()}
    out = confirmatory_gate(
        reports,
        simulations=sims,
        coprimary={o: _on_other(r) for o, r in reports.items()},
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
        **_h2_reads(h2_report, h2_sim, powers=({"qt": h2_power}, {"qt": h2_power})),
        powers={"openstack": h1_power},
        coprimary_powers={"openstack": h1_power},
    )
    assert "H2:qt" in out["exploratory"] and "H1:openstack" not in out["exploratory"]
    assert out["holm_levels"] == [0.95]
    # OpenStack's s cell, inconclusive and standing at 95%, keeps H1 from passing.
    assert out["verdicts"] == {"H1": "inconclusive", "H2": "not tested"}
    assert out["reading"] == "unresolved"


def _narrow_coprimary(reports: dict) -> dict:
    """Each report's co-primary twin, its runs within the twin's own sizing bound."""
    twins = {o: _on_other(r) for o, r in reports.items()}
    for twin in twins.values():
        twin["per_run"] = [0.0, 0.001]
    return twins


def _spread_sim_for(report: dict, null: dict) -> dict:
    """The null `partition_sensitivity.py --test-read` writes at `report`'s own spread."""
    from sphragis.experiment.partitions import TEST_SPREAD_TARGET, run_spread

    spread = run_spread(report)
    return {
        "org": report["org"],
        "metric": report["metric"],
        "runs": report["runs"],
        "planned_changes": report["changes"],
        "null_trials": 4_000,
        "spread_targets": report["k_from"]["spread_targets"],
        **({"cluster_unit": report["cluster_unit"]} if "cluster_unit" in report else {}),
        "calibrated": "critical_p" in null,
        **{k: report[k] for k in ("hypothesis", "foreign_source") if k in report},
        "test_read": {"spread": spread},
        "by_target": {TEST_SPREAD_TARGET: {"calibration": {"target": spread}, **null}},
    }


def test_a_cell_above_its_sizing_bound_is_read_at_the_critical_p_calibrated_there(
    admitted,
) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.02) for o in ("openstack", "wikimedia")}
    # OpenStack's runs spread 0.03 apart, above the sizing bound 0.015.
    reports["openstack"]["per_run"] = [0.0, 0.03, 0.06]
    sims = {o: _gerrit_sim(o) for o in reports}
    with pytest.raises(ValueError, match="above its sizing bound 0.01500, with no simulation"):
        _h1(reports, sims)
    null = {
        "null_false_positive": {"0.95": 0.04},
        "critical_p": {"0.95": 0.015},
        "null_false_positive_calibrated": {"0.95": 0.027},
    }
    spreads = {"openstack": _spread_sim_for(reports["openstack"], null)}
    out = confirmatory_gate(
        reports,
        simulations=sims,
        coprimary=_narrow_coprimary(reports),
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
        spreads=spreads,
    )
    # p 0.02 is below alpha 0.025 but above the critical 0.015 calibrated at the test spread.
    assert out["cells"]["openstack"]["critical_p"] == {0.95: 0.015}
    assert out["cells"]["openstack"]["verdicts"] == {0.95: "inconclusive"}
    assert out["cells"]["wikimedia"]["verdicts"] == {0.95: "supported"}
    assert out["verdicts"] == {"H1": "inconclusive"}
    assert out["cells"]["openstack"]["spread"]["above"] is True


def test_a_spread_calibration_refused_by_bradley_leaves_the_cell_exploratory(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    reports["openstack"] = _gerrit_report("openstack", -0.01, 0.05, 0.3)
    reports["openstack"]["per_run"] = [0.0, 0.03, 0.06]
    sims = {o: _gerrit_sim(o) for o in reports}
    null = {
        "null_false_positive": {"0.95": 0.06},
        "critical_p": {"0.95": 0.001},
        "null_false_positive_calibrated": {"0.95": 0.04},  # above 1.5 x 0.025
    }
    out = confirmatory_gate(
        reports,
        simulations=sims,
        # The co-primary cells all supported, so only the whole score's OpenStack cell is in doubt.
        coprimary=_narrow_coprimary(
            {**reports, "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001)}
        ),
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
        spreads={"openstack": _spread_sim_for(reports["openstack"], null)},
    )
    assert "Bradley" in out["cells"]["openstack"]["exploratory"]
    assert out["exploratory"] == ["H1:openstack"]
    assert out["verdicts"] == {"H1": "pass"}


def test_spread_simulations_for_cells_not_read_are_refused(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    with pytest.raises(ValueError, match=r"spread simulations for \['qt'\]"):
        confirmatory_gate(
            reports,
            simulations={o: _gerrit_sim(o) for o in reports},
            coprimary={o: _on_other(r) for o, r in reports.items()},
            coprimary_simulations={o: _on_other(_gerrit_sim(o)) for o in reports},
            spreads={"qt": {}},
        )


@pytest.mark.parametrize("given", ["h2_spreads", "h2_coprimary_spreads"])
def test_h2_spread_simulations_for_an_organization_without_an_h2_cell_are_refused(
    admitted, given: str
) -> None:
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    with pytest.raises(ValueError, match=r"H2 spread simulations for \['openstack'\]"):
        _full_with(h2_report, h2_sim, None, **{given: {"openstack": {}}})


def test_an_s_cell_supported_where_its_s_prime_is_not_reads_as_names(admitted) -> None:
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    sims = {o: _gerrit_sim(o) for o in reports}
    other = {o: _on_other(r) for o, r in reports.items()}
    other["wikimedia"] = _on_other(_gerrit_report("wikimedia", -0.01, 0.05, 0.3))
    out = _h1(reports, sims, coprimary=other)
    assert out["names"] == {"openstack": {0.95: False}, "wikimedia": {0.95: True}}


def test_a_replication_member_above_its_bound_is_read_at_its_spread(frozen) -> None:
    frozen("apache", "llvm")
    cells = {
        "apache": _replication_cell(0.02, 0.05, 0.004) | {"per_run": [0.0, 0.03, 0.06]},
        "llvm": _replication_cell(0.02, 0.05, 0.004, org="llvm"),
    }
    sims = {"apache": _sim(0.03), "llvm": _sim(0.03, "llvm")}
    with pytest.raises(ValueError, match="apache: per-run spread"):
        replication_gate(cells, simulations=sims)
    calibrated = {
        "null_false_positive": {"0.975": 0.03},
        "critical_p": {"0.975": 0.002},
        "null_false_positive_calibrated": {"0.975": 0.013},
    }
    cells["apache"]["p_bounded"] = 0.4
    out = replication_gate(
        cells, simulations=sims, spreads={"apache": _spread_sim_for(cells["apache"], calibrated)}
    )
    # p 0.004 is below alpha 0.0125 but above the 0.002 calibrated at the test spread.
    assert out["cells"]["apache"]["verdict"] == "inconclusive"
    assert out["cells"]["llvm"]["verdict"] == "supported"
    # In the conjunction its p counts as 0.004 x 0.0125 / 0.002 = 0.025, above alpha.
    assert out["partial_conjunction"]["at_least"] == 1
    refused = calibrated | {"null_false_positive_calibrated": {"0.975": 0.02}}
    out = replication_gate(
        cells, simulations=sims, spreads={"apache": _spread_sim_for(cells["apache"], refused)}
    )
    assert out["exploratory"] == ["apache"] and "Bradley" in out["cells"]["apache"]["exploratory"]


def test_an_organization_without_an_h2_cell_has_no_h2_read(admitted) -> None:
    admitted(*_THREE)
    assert registered_read("qt", hypothesis="H2")["cell"] == ["H2", "chromium"]
    with pytest.raises(ValueError, match="openstack has no confirmatory H2 cell"):
        registered_read("openstack", hypothesis="H2")
    with pytest.raises(ValueError, match="no hypothesis 'H3'"):
        registered_read("qt", hypothesis="H3")


def test_a_cell_calibrated_at_its_k_and_its_spread_reads_the_smaller_critical_p(admitted) -> None:
    """H2's K calibrates 0.0121 at 97.5%; its test spread calibrates 0.02 there: 0.0121 is read."""
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    prime = _h2_prime(h2_report, h2_sim)
    h2_report["per_run"] = [0.0, 0.03, 0.06]
    null = {
        "null_false_positive": {"0.975": 0.03, "0.95": 0.03},
        "critical_p": {"0.975": 0.02, "0.95": 0.02},
        "null_false_positive_calibrated": {"0.975": 0.012, "0.95": 0.024},
    }
    pairs = {o: _two_levels(o, *_PASS) for o in _THREE}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    out = confirmatory_gate(
        reports,
        simulations=sims,
        coprimary={o: _on_other(r) for o, r in reports.items()},
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
        **_h2_reads(h2_report, h2_sim, prime),
        h2_spreads={"qt": _spread_sim_for(h2_report, null)},
    )
    assert out["h2_cells"]["qt"]["critical_p"] == {0.975: 0.0121, 0.95: 0.02}


def test_a_spread_refusal_at_a_level_the_family_does_not_read_decides_nothing(admitted) -> None:
    """Qt withdrawn, H1 alone is read at 95%; a calibration refused only at 97.5% leaves the cell
    in the family."""
    admitted(*_THREE)
    pairs = {o: _two_levels(o, *_PASS) for o in ("openstack", "wikimedia")}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    reports["openstack"]["per_run"] = [0.0, 0.03, 0.06]
    null = {
        "null_false_positive": {"0.975": 0.03, "0.95": 0.03},
        "critical_p": {"0.975": 0.0005, "0.95": 0.0009},
        # Above 1.5 x 0.0125 at 97.5% only.
        "null_false_positive_calibrated": {"0.975": 0.02, "0.95": 0.024},
    }

    def gate(withdrawn: dict | None) -> dict:
        rest = {o: x for o, x in reports.items()}
        return confirmatory_gate(
            rest,
            simulations=sims,
            coprimary=_narrow_coprimary(rest),
            coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
            spreads={"openstack": _spread_sim_for(reports["openstack"], null)},
            withdrawn=withdrawn,
        )

    out = gate({"qt": _failed_battery("leakage:qt-a")})
    assert out["holm_levels"] == [0.95] and out["exploratory"] == []
    assert out["cells"]["openstack"]["spread"]["refused_at"] == [0.975]


def test_h1_untested_and_h2_passing_reads_the_organization_row() -> None:
    """Table III's "not pass & pass": H1 anything but a pass, untested included."""
    assert reading("not tested", "pass") == "organization"
    assert reading("inconclusive", "pass") == "organization"
    assert reading("pass", "pass") == "nested"


def test_a_replication_member_has_no_h2_read(frozen) -> None:
    frozen("apache")
    with pytest.raises(ValueError, match="read on H1 alone"):
        registered_read("apache", hypothesis="H2")


def test_an_exploratory_cell_leaves_the_readings_across(admitted) -> None:
    """A refused calibration has no critical p to scale by, so the cell leaves the readings across
    as it leaves its hypothesis, whichever refusal it was."""
    admitted("openstack", "wikimedia")
    reports = {o: _gerrit_report(o, 0.01, 0.05, 0.001) for o in ("openstack", "wikimedia")}
    reports["openstack"]["per_run"] = [0.0, 0.03, 0.06]
    null = {
        "null_false_positive": {"0.95": 0.06},
        "critical_p": {"0.95": 0.0},
        "null_false_positive_calibrated": {"0.95": 0.0},
    }
    sims = {o: _gerrit_sim(o) for o in reports}
    out = confirmatory_gate(
        reports,
        simulations=sims,
        coprimary=_narrow_coprimary(reports),
        coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
        spreads={"openstack": _spread_sim_for(reports["openstack"], null)},
    )
    assert out["exploratory"] == ["H1:openstack"]
    assert "its critical p is zero" in out["cells"]["openstack"]["exploratory"]
    assert "Bradley" not in out["cells"]["openstack"]["exploratory"]
    assert out["across"]["partial_conjunction"]["at_least"] == 1
    assert out["across"]["random_effects"]["organizations"] == ["wikimedia"]


def test_a_small_window_cell_stays_in_the_readings_across(admitted) -> None:
    """Its p is valid if underpowered; only a refused calibration, with no critical p to scale
    by, leaves the readings across."""
    admitted("openstack", "wikimedia")
    reports = {
        "openstack": _gerrit_report("openstack", 0.01, 0.05, 0.001, changes=1_999),
        "wikimedia": _gerrit_report("wikimedia", 0.01, 0.05, 0.001),
    }
    sims = {o: _gerrit_sim(o) for o in reports}
    out = _h1(reports, sims, powers={"openstack": _power("openstack", detectable=0.02)})
    assert "H1:openstack" in out["exploratory"]
    assert out["across"]["partial_conjunction"]["at_least"] == 2
    assert out["across"]["random_effects"]["organizations"] == ["openstack", "wikimedia"]


def test_an_h2_s_cell_supported_where_its_s_prime_cell_is_not_reads_as_names(admitted) -> None:
    """Stage 1 report, "Verdicts and Readings": an s cell supported where its s' cell is not reads
    as carried by names, H2's as H1's; binding no verdict."""
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    # s': p 0.02, above 0.0125 and below its own 0.0241: inconclusive at 97.5%, supported at 95%.
    prime = _h2_prime(*_h2_pair(0.001, 0.05, 0.02))
    prime[0]["intervals"][0.975]["low"] = -0.001
    out = _full_with(h2_report, h2_sim, prime)
    qt = out["h2_cells"]["qt"]
    assert qt["verdicts"] == {0.975: "supported", 0.95: "supported"}
    assert out["h2_coprimary_cells"]["qt"]["verdicts"] == {
        0.975: "inconclusive",
        0.95: "supported",
    }
    assert out["h2_names"] == {"qt": {0.975: True, 0.95: False}}
    # Holm: H1 passes at 97.5%, where s' keeps H2 from passing; read again at 95%, both cells are.
    assert out["verdicts"] == {"H1": "pass", "H2": "pass"}
    assert out["passed_at"] == {"H1": 0.975, "H2": 0.95}
    # The readings beside the verdicts are carried, binding none.
    assert qt["joint"]["summed"]["confidence"] == 0.95
    assert out["cells"]["openstack"]["positive_control"]["passed"] is True
    assert "change_averaged" in out["cells"]["openstack"]
    assert out["cells"]["openstack"][length.KEY] == _NONE_LEFT_OUT


def test_an_h2_s_reads_uncalibrated_s_prime_reading_is_not_carried(admitted) -> None:
    """The Stage 1 report (papers 2f77b02) no longer registers H2 on s' at its s levels: an s read
    written before it was dropped (the development pilots carry `on_s_prime`) leaves it out of the
    gate, where it could read supported beside an s' cell that is not."""
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    h2_report["on_s_prime"] = {
        "metric": COPRIMARY_METRIC,
        "runs": h2_report["runs"],
        "verdicts": {"0.975": "supported", "0.95": "supported"},
    }
    out = _full_with(h2_report, h2_sim, _h2_prime(*_h2_pair(*_INCONCLUSIVE)))
    qt = out["h2_cells"]["qt"]
    assert "on_s_prime" not in qt and "joint" in qt
    assert out["verdicts"]["H2"] == "inconclusive"


_INCONCLUSIVE = (-0.004, 0.03, 0.3)


def test_h2_is_registered_as_two_cells_one_per_score(admitted) -> None:
    """Stage 1 report, "Sample size": H2's two cells, s and s', each sized at 0.95^(1/2)."""
    admitted(*_THREE)
    read = registered_read("qt", hypothesis="H2")
    assert read["cells"] == 2 and read["metric"] == "logprob_per_token"
    assert read["cell"] == ["H2", "chromium"] and read["levels"] == [0.975, 0.95]
    assert decomposition.coprimary_read(read) == read | {"metric": COPRIMARY_METRIC}


def test_h2_with_qt_and_chromium_both_admitted_is_two_cells_per_pair_direction(admitted) -> None:
    """Protocol: H2 is confirmatory for Qt against Chromium and Chromium against Qt when both are
    admitted, each direction on s and s', so each of its four cells is sized at four."""
    admitted("openstack", "qt", "chromium")
    for org, foreign in (("qt", "chromium"), ("chromium", "qt")):
        read = registered_read(org, hypothesis="H2")
        assert read["cells"] == 4 and read["cell"] == ["H2", foreign]
        assert decomposition.coprimary_read(read)["cells"] == 4


@pytest.mark.parametrize(
    ("on_s", "on_other", "verdict"),
    [
        (_PASS, _PASS, "pass"),
        (_PASS, _INCONCLUSIVE, "inconclusive"),
        (_INCONCLUSIVE, _PASS, "inconclusive"),
        (_INCONCLUSIVE, _INCONCLUSIVE, "inconclusive"),
    ],
)
def test_h2_passes_only_when_its_s_and_s_prime_cells_both_do(
    admitted, on_s: tuple, on_other: tuple, verdict: str
) -> None:
    """Stage 1 report, "Gate": a hypothesis passes only when every confirmatory cell does; H2's
    are its s and s' cells, each at its Holm level."""
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*on_s)
    out = _full_with(h2_report, h2_sim, _h2_prime(*_h2_pair(*on_other)))
    assert out["verdicts"] == {"H1": "pass", "H2": verdict}
    assert out["detectable"]["H2"] == {"qt": {0.975: 0.03, 0.95: 0.03}}
    assert out["detectable"][f"H2:{COPRIMARY_METRIC}"] == {"qt": {0.975: 0.03, 0.95: 0.03}}


def test_h2s_s_prime_cell_reads_its_own_calibrated_critical_p(admitted) -> None:
    """At 95% the s' cell's p 0.0245 lies below s's critical 0.0255 and above its own 0.0241, so
    it is not supported: read at s's it would be, and H2 would pass at 95%."""
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    prime = _h2_prime(*_h2_pair(0.001, 0.05, 0.0245))
    prime[0]["intervals"][0.975]["low"] = -0.001
    out = _full_with(h2_report, h2_sim, prime)
    cell = out["h2_coprimary_cells"]["qt"]
    assert cell["critical_p"] == {0.975: 0.0148, 0.95: 0.0241}
    assert out["h2_cells"]["qt"]["critical_p"] == {0.975: 0.0121, 0.95: 0.0255}
    assert cell["verdicts"] == {0.975: "inconclusive", 0.95: "inconclusive"}
    assert out["verdicts"] == {"H1": "pass", "H2": "inconclusive"}


def test_h2s_s_prime_cell_takes_its_k_source_and_bounds_from_its_own_score(admitted) -> None:
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    prime, prime_sim = _h2_prime(h2_report, h2_sim)
    on_s = copy.deepcopy(prime) | {"k_from": copy.deepcopy(h2_report["k_from"])}
    with pytest.raises(
        ValueError, match=f"qt: k_from is on logprob_per_token, registered {COPRIMARY_METRIC}"
    ):
        _full_with(h2_report, h2_sim, (on_s, prime_sim))
    # Bounds sized for H2 alone on s, one cell, are not the registration's two.
    one = copy.deepcopy(prime) | {"sensitivity": prime["sensitivity"] | {"cells": 1}}
    with pytest.raises(ValueError, match="qt: bounds at cells 1, registered 2"):
        _full_with(h2_report, h2_sim, (one, prime_sim))


def test_h2_is_read_at_its_registered_k(admitted) -> None:
    """H2's K is registered at `H2_RUNS`, not found by the coverage rule (registered-decisions.md,
    "H2's K"): a read at another K, its K source, bounds and s' twin all at that K, is refused."""
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    off = decomposition.H2_RUNS - 10
    for record in (h2_report, h2_report["k_from"], h2_report["sensitivity"], h2_sim):
        record["runs"] = off
    h2_report["k_from"]["registered_runs"] = off
    h2_report["positive_control"]["evidence"]["runs"] = off
    h2_report["joint"]["runs"] = off
    with pytest.raises(
        ValueError, match=f"qt: read at K = {off}, registered at {decomposition.H2_RUNS}"
    ):
        _full_with(h2_report, h2_sim)


def test_a_k_source_not_the_coverage_rule_read_at_its_k_is_refused(admitted) -> None:
    """H2's two cells and every co-primary cell take K from the coverage rule read at the read's K
    (`k_coverage.py --registered-runs`), whose null was simulated at that K on the cell's own
    score; a K source the grid found (no `registered_runs`), or read at another K, is refused. An
    H1 cell on s takes the grid's K."""
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    prime, prime_sim = _h2_prime(h2_report, h2_sim)
    refused = f"qt: its K source is not the coverage rule read at K = {decomposition.H2_RUNS}"
    for registered in (None, decomposition.H2_RUNS - 10):
        on_s = copy.deepcopy(h2_report)
        on_s["k_from"]["registered_runs"] = registered
        with pytest.raises(ValueError, match=refused):
            _full_with(on_s, h2_sim, (prime, prime_sim))
        on_prime = copy.deepcopy(prime)
        on_prime["k_from"]["registered_runs"] = registered
        with pytest.raises(ValueError, match=refused):
            _full_with(h2_report, h2_sim, (on_prime, prime_sim))
    pairs = {o: _two_levels(o, *_PASS) for o in _THREE}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    coprimary = {o: _on_other(r) for o, r in reports.items()}
    coprimary["openstack"]["k_from"].pop("registered_runs")
    with pytest.raises(
        ValueError,
        match=f"openstack: its K source is not the coverage rule read at K = "
        f"{reports['openstack']['runs']}",
    ):
        confirmatory_gate(
            reports,
            simulations=sims,
            coprimary=coprimary,
            coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
            **_h2_reads(h2_report, h2_sim),
        )
    assert all("registered_runs" not in r["k_from"] for r in reports.values())
    _full_with(h2_report, h2_sim)


def test_the_gate_needs_h2s_s_prime_read_beside_its_s_read(admitted) -> None:
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    reads = _h2_reads(h2_report, h2_sim)
    pairs = {o: _two_levels(o, *_PASS) for o in _THREE}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    h1: dict[str, Any] = {
        "simulations": sims,
        "coprimary": {o: _on_other(r) for o, r in reports.items()},
        "coprimary_simulations": {o: _on_other(s) for o, s in sims.items()},
    }
    for name, what in (
        ("h2_coprimary", "H2 co-primary reports"),
        ("h2_coprimary_simulations", "H2 co-primary simulations"),
    ):
        given: dict[str, Any] = {k: v for k, v in reads.items() if k != name}
        with pytest.raises(ValueError, match=f"{what} must map"):
            confirmatory_gate(reports, **h1, **given)
    # The two reads score the same runs and changes, as H1's co-primary pair does.
    prime, prime_sim = _h2_prime(h2_report, h2_sim)
    for field, value in (("runs", 41), ("changes", 1), ("run_files", ["x"])):
        with pytest.raises(ValueError, match=f"qt: the co-primary read has {field} unlike"):
            _full_with(h2_report, h2_sim, (prime | {field: value}, prime_sim))
    # Its own check 2 too, as every test read carries.
    with pytest.raises(ValueError, match="qt: the read carries no crossed check 2"):
        _full_with(h2_report, h2_sim, (_without(prime, "positive_control"), prime_sim))


def test_an_exploratory_h2_s_prime_cell_leaves_h2_read_on_s_and_says_so(admitted) -> None:
    """A cell below its projection that cannot detect δ leaves its hypothesis (`small_window`);
    H2 is then read on its s cell, and the reading names the score left untested."""
    admitted(*_THREE)
    # Both read below their projection; at 97.5% s detects 0.012, below δ, and s' 0.02, above.
    h2_report, h2_sim = _h2_pair(*_PASS, changes=1_999)
    entry = {"lift": 0.05, "bound": 0.03, "power": 0.93, "mc_se": _SE_93}

    def power(detects: float) -> dict:
        at = entry | {"detectable": detects}
        return _power("qt", cells=2) | {"by_level": {"0.975": at, "0.95": at}}

    out = _full_with(
        h2_report,
        h2_sim,
        h2_powers={"qt": power(0.012)},
        h2_coprimary_powers={"qt": power(0.02)},
    )
    assert out["exploratory"] == [f"H2:qt:{COPRIMARY_METRIC}"]
    assert out["verdicts"] == {"H1": "pass", "H2": "pass"}
    assert out["reading"] == f"nested; H2 on {COPRIMARY_METRIC} not tested (its cell exploratory)"
    assert out["h2_below_projection"] == out["h2_coprimary_below_projection"] == ["qt"]


def _without(record: dict, key: str) -> dict:
    return {k: v for k, v in record.items() if k != key}


@pytest.mark.parametrize(
    ("h1_change", "h2_change", "match"),
    [
        (lambda r: _without(r, "positive_control"), None, "carries no crossed check 2"),
        (
            lambda r: (
                r
                | {
                    "positive_control": r["positive_control"]
                    | {
                        "passed": False,
                        "evidence": r["positive_control"]["evidence"] | {"low": -0.01},
                    }
                }
            ),
            None,
            "check 2 failed; the organization is withdrawn",
        ),
        (
            lambda r: (
                r | {"positive_control": r["positive_control"] | {"name": "positive_control:x|s1"}}
            ),
            None,
            "not the crossed read over its own runs",
        ),
        (
            lambda r: (
                r
                | {
                    "positive_control": r["positive_control"]
                    | {"evidence": r["positive_control"]["evidence"] | {"runs": 23}}
                }
            ),
            None,
            "not the crossed read over its own runs",
        ),
        (
            lambda r: (
                r
                | {
                    "positive_control": r["positive_control"]
                    | {"evidence": r["positive_control"]["evidence"] | {"confidence": 0.9}}
                }
            ),
            None,
            "not the crossed read over its own runs",
        ),
        (
            lambda r: (
                r
                | {"positive_control": r["positive_control"] | {"passed": True}}
                | {
                    "positive_control": r["positive_control"]
                    | {"evidence": r["positive_control"]["evidence"] | {"low": -0.01}}
                }
            ),
            None,
            "says passed True, low -0.01",
        ),
        (
            lambda r: (
                r
                | {
                    "positive_control": r["positive_control"]
                    | {"evidence": r["positive_control"]["evidence"] | {"metric": "exact_match"}}
                }
            ),
            None,
            "not the crossed read over its own runs",
        ),
        # Every test read runs check 2 before its comparison, H2's too.
        (None, lambda r: _without(r, "positive_control"), "carries no crossed check 2"),
        (None, lambda r: _without(r, "joint"), "no joint reading with H1"),
        (None, lambda r: r | {"joint": r["joint"] | {"h2": "chromium"}}, "no joint reading"),
        (
            None,
            lambda r: r | {"joint": r["joint"] | {"h2": {"foreign": "aosp"}}},
            "no joint reading with H1",
        ),
        (
            None,
            lambda r: r | {"joint": r["joint"] | {"summed": {}}},
            "no joint reading with H1",
        ),
        (
            None,
            lambda r: r | {"joint": r["joint"] | {"metric": COPRIMARY_METRIC}},
            "no joint reading with H1",
        ),
        (
            None,
            lambda r: r | {"joint": r["joint"] | {"summed": r["joint"]["summed"] | {"low": 0.07}}},
            "no joint reading with H1",
        ),
        (
            None,
            lambda r: r | {"joint": r["joint"] | {"summed": {"confidence": 0.95, "low": None}}},
            "no joint reading with H1",
        ),
        (None, lambda r: r | {"joint": r["joint"] | {"runs": 10}}, "no joint reading with H1"),
        (
            None,
            lambda r: r | {"joint": r["joint"] | {"population": "all"}},
            "no joint reading with H1",
        ),
    ],
)
def test_a_test_read_without_its_registered_analyses_is_refused(
    admitted, h1_change: Any, h2_change: Any, match: str
) -> None:
    admitted(*_THREE)
    pairs = {o: _two_levels(o, *_PASS) for o in _THREE}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    coprimary = {o: _on_other(r) for o, r in reports.items()}
    h2_report, h2_sim = _h2_pair(*_PASS)
    if h1_change is not None:
        reports["wikimedia"] = h1_change(reports["wikimedia"])
    if h2_change is not None:
        h2_report = h2_change(h2_report)
    with pytest.raises(ValueError, match=match):
        confirmatory_gate(
            reports,
            simulations=sims,
            coprimary=coprimary,
            coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
            **_h2_reads(h2_report, h2_sim),
        )


def test_a_replication_member_without_its_crossed_check_2_is_refused(frozen) -> None:
    frozen("apache")
    with pytest.raises(ValueError, match="carries no crossed check 2"):
        replication_gate({"apache": _without(_GOOD, "positive_control")}, simulations=_SIM)


def test_a_withdrawn_replication_member_is_read_over_the_rest(frozen) -> None:
    """A member whose crossed check 2 failed is withdrawn (Stage 1 report, "Outcome-Neutral
    Tests"); the family is read over the rest."""
    frozen("apache", "dotnet")
    battery = _failed_battery("positive_control_crossed:dotnet")
    out = replication_gate({"apache": _GOOD}, simulations=_SIM, withdrawn={"dotnet": battery})
    assert out["withdrawn"] == {"dotnet": ["positive_control_crossed:dotnet"]}
    assert set(out["cells"]) == {"apache"}
    with pytest.raises(ValueError, match=r"no cells for \['dotnet'\]|must map"):
        replication_gate({"apache": _GOOD}, simulations=_SIM)
    with pytest.raises(ValueError, match="not among the frozen members"):
        replication_gate(
            {"apache": _GOOD},
            simulations=_SIM,
            withdrawn={"llvm": _failed_battery("positive_control_crossed:llvm")},
        )
    # One run's own check 2 withdraws nothing.
    with pytest.raises(ValueError, match="failed no check that withdraws"):
        replication_gate(
            {"apache": _GOOD},
            simulations=_SIM,
            withdrawn={"dotnet": _failed_battery("positive_control:dotnet-a|s1")},
        )


def test_a_coprimary_test_read_without_its_crossed_check_2_is_refused(admitted) -> None:
    admitted(*_THREE)
    pairs = {o: _two_levels(o, *_PASS) for o in _THREE}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    coprimary = {o: _on_other(r) for o, r in reports.items()}
    coprimary["qt"] = _without(coprimary["qt"], "positive_control")
    h2_report, h2_sim = _h2_pair(*_PASS)
    with pytest.raises(ValueError, match="qt: the read carries no crossed check 2"):
        confirmatory_gate(
            reports,
            simulations=sims,
            coprimary=coprimary,
            coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
            **_h2_reads(h2_report, h2_sim),
        )


def test_a_test_read_is_held_to_its_rank(admitted) -> None:
    """The registered gate reads rank 32 alone; the rerun's gate reads rank 256 alone (Stage 1
    report, "Rank 256")."""
    admitted(*_THREE)
    pairs = {o: _two_levels(o, *_PASS) for o in _THREE}
    reports = {o: r for o, (r, _) in pairs.items()}
    sims = {o: s for o, (_, s) in pairs.items()}
    h2_report, h2_sim = _h2_pair(*_PASS)

    def gate(reports: dict, h2: dict, **kwargs: Any) -> dict:
        return confirmatory_gate(
            reports,
            simulations=sims,
            coprimary={o: _on_other(r) for o, r in reports.items()},
            coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
            **_h2_reads(h2, h2_sim),
            **kwargs,
        )

    assert gate(reports, h2_report)["lora_rank"] == 32
    rerun = {o: r | {"lora_rank": 256} for o, r in reports.items()}
    with pytest.raises(ValueError, match="at rank 256, read at 32"):
        gate(rerun, h2_report | {"lora_rank": 256})
    supplementary = gate(rerun, h2_report | {"lora_rank": 256}, lora_rank=256)
    # Nothing it read can be quoted as the registered gate's: all of it is under `rerun`.
    assert set(supplementary) == {"lora_rank", "supplementary", "rerun"}
    assert supplementary["rerun"]["verdicts"] == gate(reports, h2_report)["verdicts"]
    with pytest.raises(ValueError, match="qt: its runs are at rank 32, read at 256"):
        gate(rerun, h2_report, lora_rank=256)
    with pytest.raises(ValueError, match="at rank None"):
        gate({**reports, "openstack": _without(reports["openstack"], "lora_rank")}, h2_report)
    for rank in (64, True):
        with pytest.raises(ValueError, match="registered 32, rerun 256"):
            gate(reports, h2_report, lora_rank=rank)


def _ranked(rank: int, h1: dict, h2: dict | None = None) -> dict:
    """A gate output at `rank` with the given cells' verdicts by level."""
    out = {
        "lora_rank": rank,
        "verdicts": {"H1": "inconclusive"},
        "cells": {o: {"verdicts": v} for o, v in h1.items()},
        "coprimary_cells": {o: {"verdicts": v} for o, v in h1.items()},
    }
    if h2 is not None:
        out["h2_cells"] = {o: {"verdicts": v} for o, v in h2.items()}
        out["h2_coprimary_cells"] = {o: {"verdicts": v} for o, v in h2.items()}
    return decomposition._marked_by_rank(out)


def test_the_rank_256_rerun_reads_capacity_and_bounded_cells_beside_the_verdicts() -> None:
    from sphragis.experiment.decomposition import rank_reading

    at_32 = _ranked(
        32,
        {
            "openstack": {0.95: "inconclusive", 0.975: "inconclusive"},
            "wikimedia": {0.95: "bounded", 0.975: "bounded"},
            "qt": {0.95: "supported", 0.975: "inconclusive"},
        },
        {"qt": {"0.95": "bounded", "0.975": "inconclusive"}},
    )
    at_256 = _ranked(
        256,
        {
            "openstack": {0.95: "supported", 0.975: "inconclusive"},
            "wikimedia": {0.95: "bounded", 0.975: "inconclusive"},
            "qt": {0.95: "supported", 0.975: "supported"},
        },
        {"qt": {"0.95": "supported", "0.975": "supported"}},
    )
    at_256["rerun"]["verdicts"] = {"H1": "pass"}
    out = rank_reading(at_32, at_256)
    cells = out["readings"]["cells"]
    assert cells["openstack"] == {0.95: "capacity-limited", 0.975: None}
    assert cells["wikimedia"] == {0.95: "bounded at both ranks", 0.975: "bounded at 32 only"}
    assert cells["qt"] == {0.95: None, 0.975: "capacity-limited"}
    assert out["readings"]["h2_cells"]["qt"] == {
        0.95: "bounded at 32 only",
        0.975: "capacity-limited",
    }
    # H2's s' cell is read at both ranks as its s cell is.
    assert out["readings"]["h2_coprimary_cells"] == out["readings"]["h2_cells"]
    # Supplementary: the verdicts are the registered gate's, whatever the rerun read.
    assert out["verdicts"] == {"H1": "inconclusive"}
    with pytest.raises(ValueError, match="ranks 256 and 32"):
        rank_reading(at_256, at_32)
    # A rerun output not nested as a gate writes it is refused, and so is a rerun in both slots
    # or a nested output whose own rank says 32.
    with pytest.raises(ValueError, match="ranks 32 and 256"):
        rank_reading(at_32, {**at_256["rerun"], "lora_rank": 256})
    with pytest.raises(ValueError, match="ranks 256 and 256"):
        rank_reading(at_256, at_256)
    with pytest.raises(ValueError, match="ranks 32 and 32"):
        rank_reading(at_32, {**at_256, "lora_rank": 32})
    assert out["one_rank"] == {} and out["exploratory"] == {}
    # A cell set aside at either rank carries its reason beside its reading.
    at_256["rerun"]["cells"]["wikimedia"]["exploratory"] = "small window at 0.95"
    marked = rank_reading(at_32, at_256)
    assert marked["exploratory"] == {"cells": {"wikimedia": {256: "small window at 0.95"}}}
    assert marked["readings"]["cells"]["wikimedia"][0.95] == "bounded at both ranks"
    del at_256["rerun"]["cells"]["wikimedia"]["exploratory"]
    # An organization withdrawn at one rank leaves the others read, and is listed.
    fewer = _ranked(
        256,
        {"openstack": {0.95: "supported", 0.975: "supported"}},
        {"qt": {"0.95": "supported", "0.975": "supported"}},
    )
    partial = rank_reading(at_32, fewer)
    assert partial["readings"]["cells"] == {
        "openstack": {0.95: "capacity-limited", 0.975: "capacity-limited"}
    }
    assert partial["one_rank"]["cells"] == ["qt", "wikimedia"]
    other_levels = _ranked(
        256,
        {o: {0.95: "supported"} for o in ("openstack", "wikimedia", "qt")},
        {"qt": {"0.95": "supported", "0.975": "supported"}},
    )
    with pytest.raises(ValueError, match="at other levels"):
        rank_reading(at_32, other_levels)


def test_a_replication_members_rerun_is_read_on_its_one_verdict() -> None:
    from sphragis.experiment.decomposition import rank_reading

    def family(rank: int, verdict: str) -> dict:
        out = {"lora_rank": rank, "members": ("apache",), "cells": {"apache": {"verdict": verdict}}}
        return decomposition._marked_by_rank(out)

    out = rank_reading(family(32, "inconclusive"), family(256, "supported"))
    assert out["readings"]["cells"] == {"apache": {REPLICATION_CONFIDENCE: "capacity-limited"}}
    # Its r at 256 is nested too, never beside the registered family's.
    assert "partial_conjunction" not in decomposition._marked_by_rank(
        {"lora_rank": 256, "members": ("apache",), "partial_conjunction": {"at_least": 1}}
    )
    with pytest.raises(ValueError, match="replication gate's output"):
        rank_reading(family(32, "inconclusive"), _ranked(256, {}, None))


def test_qt_check_5_is_the_marker_plant(admitted) -> None:
    """Qt's check 5 keeps the end-of-line marker in half its refinements (research log, 2026-11-17):
    the code plant failed item 4's rule there, so a Qt read on it is refused, as is a marker read
    elsewhere."""
    assert cells.registered_plant("qt") == ("marker", 0.5)
    assert cells.registered_plant("openstack") == ("code", 1.0)
    assert cells.registered_plant("wikimedia") == ("code", 1.0)
    admitted(*_THREE)
    h2_report, h2_sim = _h2_pair(*_PASS)
    pairs = {o: _two_levels(o, *_PASS) for o in _THREE}
    sims = {o: s for o, (_, s) in pairs.items()}
    for org, planted, refused in (
        ("qt", ("code", 1.0), "qt: check 5 planted 'code' at 1.0, registered 'marker' at 0.5"),
        (
            "openstack",
            ("marker", 0.5),
            "openstack: check 5 planted 'marker' at 0.5, registered 'code' at 1.0",
        ),
    ):
        reports = copy.deepcopy({o: r for o, (r, _) in pairs.items()})
        reports[org]["planted_convention"] |= dict(
            zip(("convention", "fraction"), planted, strict=True)
        )
        with pytest.raises(ValueError, match=refused):
            confirmatory_gate(
                reports,
                simulations=sims,
                coprimary={o: _on_other(r) for o, r in reports.items()},
                coprimary_simulations={o: _on_other(s) for o, s in sims.items()},
                **_h2_reads(h2_report, h2_sim),
            )


def test_a_members_k_and_bound_are_at_one_planned_size_and_k_at_a_refused_one_too(frozen) -> None:
    """.NET is sized from its development rate, its K read at the refused rate's size as well."""
    frozen("apache")

    def gate(k_from: dict, sensitivity: dict, drop: tuple[str, str] | None = None) -> dict:
        cell = {
            **_GOOD,
            "k_from": {**_GOOD["k_from"], **k_from},
            "sensitivity": {**_GOOD["sensitivity"], **sensitivity},
        }
        if drop:
            del cell[drop[0]][drop[1]]
        simulation = _sim(0.03, planned=cell["sensitivity"]["planned_changes"])
        refused = cell["sensitivity"].get("refused_changes")
        return replication_gate(
            {"apache": cell}, simulations={"apache": {**simulation, "refused_changes": refused}}
        )

    both = {"refused_changes": 2_500}
    assert gate({}, {})["cells"]["apache"]["verdict"]
    assert gate(both, both)["cells"]["apache"]["verdict"]
    with pytest.raises(ValueError, match="refused size None, and its projection refused 2500"):
        gate({}, both)
    # The simulation handed to the gate is the one the cell recorded, refused size included.
    with pytest.raises(ValueError, match="not the one its cell was read under"):
        replication_gate(
            {"apache": _GOOD}, simulations={"apache": {**_sim(0.03), "refused_changes": 2_500}}
        )
    with pytest.raises(ValueError, match="simulated at 2000 planned changes, its bounds at 1900"):
        gate({}, {"planned_changes": 1_900})
    for source, name in (("k_from", "K source"), ("sensitivity", "simulation")):
        for field in ("refused_changes", "planned_changes"):
            if (source, field) == ("sensitivity", "planned_changes"):
                continue
            with pytest.raises(ValueError, match=f"its {name} does not record the test sizes"):
                gate({}, {}, drop=(source, field))
