"""Time windows grouped by change, and the seal on the confirmatory window."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sphragis.corpus.split import (
    SEAL_OPENERS,
    assign_windows,
    is_test_window_unlocked,
    read_seal,
    seal,
    seal_open,
    seal_refusal,
    straddling_changes,
)
from sphragis.corpus.windows import WINDOWS, fetch_horizon
from sphragis.experiment.decomposition import ADMITTED_ORGANIZATIONS, REPLICATION_MEMBERS

# The day the second OSF update was filed, the first date that opens the seal by that route.
FILED = SEAL_OPENERS["osf_update_at"]
BOUNDS = {
    "pilot": ("2024-10-01", "2024-11-01"),
    "train": ("2024-11-01", "2025-09-01"),
    "dev": ("2025-09-01", "2025-11-01"),
    "test": ("2025-11-01", "2026-09-01"),
}


def _ex(example_id: str, change_id: str, created: str) -> dict[str, Any]:
    return {"id": example_id, "change_id": change_id, "created": created}


def test_assign_windows_places_each_example_by_date() -> None:
    windows = assign_windows(
        [_ex("a", "I1", "2024-10-05"), _ex("b", "I2", "2025-01-05"), _ex("c", "I3", "2025-12-05")],
        BOUNDS,
    )
    assert [e["id"] for e in windows["pilot"]] == ["a"]
    assert [e["id"] for e in windows["train"]] == ["b"]
    assert [e["id"] for e in windows["test"]] == ["c"]
    assert windows["dev"] == []


def test_a_change_spanning_a_boundary_goes_whole_into_its_earliest_window() -> None:
    windows = assign_windows([_ex("a", "I1", "2024-10-28"), _ex("b", "I1", "2024-11-03")], BOUNDS)
    assert sorted(e["id"] for e in windows["pilot"]) == ["a", "b"]
    assert windows["train"] == []
    assert straddling_changes(windows) == []


def test_examples_outside_every_window_are_discarded() -> None:
    windows = assign_windows([_ex("old", "I0", "2024-01-01")], BOUNDS)
    assert all(w == [] for w in windows.values())


def test_seal_records_a_hash_and_a_timestamp_and_starts_locked() -> None:
    record = seal({"query": "status:merged", "after": "2025-11-01"})
    assert len(record["definition_sha256"]) == 64 and record["sealed_at"]
    assert record["accepted_at"] is None
    assert is_test_window_unlocked(record) is False


def test_seal_is_stable_for_the_same_definition_and_changes_with_it() -> None:
    a = seal({"query": "q", "after": "2025-11-01"})
    b = seal({"after": "2025-11-01", "query": "q"})
    c = seal({"query": "q", "after": "2025-12-01"})
    assert a["definition_sha256"] == b["definition_sha256"] != c["definition_sha256"]


def test_the_test_window_unlocks_only_once_an_acceptance_date_is_recorded() -> None:
    record = {**seal({"query": "q"}), "accepted_at": "2027-02-04"}
    assert is_test_window_unlocked(record, today="2027-02-04") is True


def test_months_shift_across_years_both_ways() -> None:
    from sphragis.corpus.windows import shift_month

    assert shift_month("2026-11-01", 3) == "2027-02"
    assert shift_month("2027-01", -1) == "2026-12"
    assert shift_month("2026-10", 0) == "2026-10"
    for bad in ("2026-13", "2026-00"):
        with pytest.raises(ValueError, match="no month"):
            shift_month(bad, 1)


def test_the_fetch_horizon_is_three_whole_months_after_the_window_ends() -> None:
    # The window ends 2026-11-01; changes updated through 2027-01 are whole on 2027-02-01.
    assert WINDOWS["test"][1] == "2026-11-01"
    assert fetch_horizon() == "2027-02-01"


@pytest.mark.parametrize("opener", SEAL_OPENERS)
def test_either_route_opens_the_seal_on_the_horizon_and_not_a_day_before(opener: str) -> None:
    record = {**seal({"query": "q"}), opener: SEAL_OPENERS[opener]}
    assert seal_refusal(record, today="2027-01-31") == "the registered fetch horizon is 2027-02-01"
    assert is_test_window_unlocked(record, today="2027-01-31") is False
    assert is_test_window_unlocked(record, today="2027-02-01") is True


def test_the_osf_route_opens_the_seal_only_when_its_update_is_filed() -> None:
    record = seal({"query": "q"})
    assert is_test_window_unlocked(record, today="2027-03-01") is False
    assert is_test_window_unlocked({**record, "osf_update_at": "2027-02-20"}, today="2027-03-01")


@pytest.mark.parametrize(
    "when",
    [
        "2027-03-02",  # filed after today: a date still to come opens nothing
        "2025-12-15",  # a slipped year: before the opener could have happened
        "0001-01-01",
        "yes",
        True,
        20270201,
        "2027-02-30",
        "2027-2-1",
        "2027-02-01T00:00:00",
        "20270201",  # ISO basic and week forms, which `date.fromisoformat` would take
        "2027-W05-1",
        "\u0662\u0660\u0662\u0666-\u0661\u0662-\u0661\u0660",  # Arabic-Indic digits
        "",
        None,
    ],
)
@pytest.mark.parametrize("opener", SEAL_OPENERS)
def test_an_opener_that_is_not_a_past_date_opens_nothing(opener: str, when: object) -> None:
    record = {**seal({"query": "q"}), opener: when}
    assert is_test_window_unlocked(record, today="2027-03-01") is False


@pytest.mark.parametrize(("opener", "earliest"), sorted(SEAL_OPENERS.items()))
def test_an_opener_opens_from_its_earliest_possible_date(opener: str, earliest: str) -> None:
    from datetime import date, timedelta

    before = (date.fromisoformat(earliest) - timedelta(days=1)).isoformat()
    assert is_test_window_unlocked({opener: earliest}, today="2027-03-01") is True
    assert is_test_window_unlocked({opener: before}, today="2027-03-01") is False


def test_the_openers_floors_are_the_submission_and_the_second_osf_update() -> None:
    assert SEAL_OPENERS == {"accepted_at": "2026-11-20", "osf_update_at": "2026-12-24"}


NOTHING_USABLE = "records neither in-principle acceptance nor a filed OSF update dated by today"
TOO_EARLY = "records a date, but too early to open the seal: "
FIRST_UPDATE = "osf_update_at 2026-12-19 is before 2026-12-24"


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        ({"osf_update_at": "2026-12-19"}, TOO_EARLY + FIRST_UPDATE),
        (
            {"osf_update_at": "2026-12-23"},
            TOO_EARLY + "osf_update_at 2026-12-23 is before 2026-12-24",
        ),
        ({"accepted_at": "2026-11-19"}, TOO_EARLY + "accepted_at 2026-11-19 is before 2026-11-20"),
        # One early beside one that is missing, still to come or no date: the early one is named.
        ({"accepted_at": None, "osf_update_at": "2026-12-19"}, TOO_EARLY + FIRST_UPDATE),
        ({"accepted_at": "2027-03-02", "osf_update_at": "2026-12-19"}, TOO_EARLY + FIRST_UPDATE),
        ({"accepted_at": "soon", "osf_update_at": "2026-12-19"}, TOO_EARLY + FIRST_UPDATE),
        (
            {"accepted_at": "2026-11-19", "osf_update_at": "2026-12-19"},
            TOO_EARLY + "accepted_at 2026-11-19 is before 2026-11-20; " + FIRST_UPDATE,
        ),
        # No early date: nothing recorded, a date still to come, or no date at all.
        ({}, NOTHING_USABLE),
        ({"accepted_at": None, "osf_update_at": None}, NOTHING_USABLE),
        ({"osf_update_at": "2027-03-02"}, NOTHING_USABLE),
        ({"osf_update_at": "2026-12-19T00:00:00"}, NOTHING_USABLE),
        ({"opened_at": "2026-12-19"}, NOTHING_USABLE),
        # An early date does not shut a seal that the other route opens.
        ({"accepted_at": "2027-02-04", "osf_update_at": "2026-12-19"}, None),
        ({"accepted_at": "2026-11-19", "osf_update_at": "2026-12-24"}, None),
    ],
)
def test_a_refusal_names_a_date_recorded_too_early_and_the_earliest_taken(
    record: dict[str, object], reason: str | None
) -> None:
    assert seal_refusal(record, today="2027-03-01") == reason


def test_a_date_too_early_is_named_as_such_before_today_reaches_it() -> None:
    record = {"osf_update_at": "2026-12-19"}
    assert seal_refusal(record, today="2026-12-10") == TOO_EARLY + FIRST_UPDATE
    # The update's own date, read the day before it: still to come, not too early.
    assert seal_refusal({"osf_update_at": "2026-12-24"}, today="2026-12-23") == NOTHING_USABLE


def test_an_unknown_field_opens_nothing_and_a_bad_today_is_refused() -> None:
    assert is_test_window_unlocked({"opened_at": "2026-12-10"}, today="2027-03-01") is False
    with pytest.raises(ValueError, match="today must be a date"):
        is_test_window_unlocked({"osf_update_at": FILED}, today="soon")


def test_a_bad_clock_is_refused_by_the_value_it_gave(monkeypatch: pytest.MonkeyPatch) -> None:
    from sphragis.corpus import split

    monkeypatch.setattr(split, "today_utc", lambda: "later")
    with pytest.raises(ValueError, match="not 'later'"):
        split.is_test_window_unlocked({"osf_update_at": FILED})


def test_the_default_today_is_the_utc_date(monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, datetime, timedelta

    from sphragis.corpus import split

    before = datetime.now(UTC).date()
    assert split.today_utc() in {before.isoformat(), (before + timedelta(days=1)).isoformat()}

    record = {"osf_update_at": FILED}
    monkeypatch.setattr(split, "today_utc", lambda: "2027-01-31")
    assert split.is_test_window_unlocked(record) is False
    monkeypatch.setattr(split, "today_utc", lambda: "2027-02-01")
    assert split.is_test_window_unlocked(record) is True


def test_a_missing_seal_is_locked_and_a_malformed_one_refused(tmp_path) -> None:
    assert seal_open(tmp_path, "openstack", today="2027-03-01") is False
    (tmp_path / "openstack").mkdir()
    (tmp_path / "openstack" / "seal.json").write_text('["osf_update_at"]')
    with pytest.raises(ValueError, match="not a seal record"):
        seal_open(tmp_path, "openstack", today="2027-03-01")
    (tmp_path / "openstack" / "seal.json").write_text(json.dumps({"osf_update_at": FILED}))
    assert seal_open(tmp_path, "openstack", today="2027-03-01") is True


@pytest.mark.parametrize("org", [*(ADMITTED_ORGANIZATIONS or ()), *(REPLICATION_MEMBERS or ())])
def test_every_committed_seal_records_the_second_osf_update_and_opens_on_the_horizon(
    org: str,
) -> None:
    # The corpus the study reads: Qt's from its grant, a member's from GitHub.
    roots = {"qt": "gerrit-granted", **dict.fromkeys(REPLICATION_MEMBERS or (), "gerrit-github")}
    root = Path(__file__).resolve().parents[3] / "datasets" / roots.get(org, "gerrit")
    record = read_seal(root, org)
    definition = record["definition"]
    assert definition["org"] == org
    assert (definition["created_from"], definition["created_before"]) == WINDOWS["test"]
    assert record["definition_sha256"] == seal(definition)["definition_sha256"]
    assert record["accepted_at"] is None and record["osf_update_at"] == "2026-12-24"
    # Filed, it still waits for the registered horizon.
    for today in ("2026-12-24", "2027-01-15", "2027-01-31"):
        assert seal_refusal(record, today=today) == "the registered fetch horizon is 2027-02-01"
    for today in ("2027-02-01", "2027-02-02", "2028-01-01"):
        assert seal_refusal(record, today=today) is None
    # The first OSF update, of 2026-12-19, and any day before the second opens nothing.
    for filed in ("2026-12-19", "2026-12-22", "2026-12-23"):
        earlier = {**record, "osf_update_at": filed}
        for today in ("2027-01-31", "2027-02-01", "2028-01-01"):
            assert seal_refusal(earlier, today=today) == (
                f"{TOO_EARLY}osf_update_at {filed} is before 2026-12-24"
            )
