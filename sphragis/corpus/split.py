"""Time-ordered windows, grouped by change, plus the seal on the confirmatory window."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sphragis.corpus.windows import fetch_horizon


def assign_windows(
    examples: Sequence[Mapping[str, Any]], bounds: Mapping[str, tuple[str, str]]
) -> dict[str, list[dict[str, Any]]]:
    """Assign each change whole to the window holding its earliest example."""
    return partition(examples, bounds)[0]


def partition(
    examples: Sequence[Mapping[str, Any]], bounds: Mapping[str, tuple[str, str]]
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Windows, plus the change ids that fell outside every one of them.

    The unassigned list is the point. Dropping a change that matches no window is silent
    and total: the windows still look well formed, `straddling_changes` still comes back
    empty, and the freeze records counts for whatever survived. A change created outside
    every window's bounds matches no window, so without this list a corpus of such months would
    freeze empty while reporting success.
    """
    by_change: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for example in examples:
        by_change[str(example["change_id"])].append(example)

    windows: dict[str, list[dict[str, Any]]] = {name: [] for name in bounds}
    unassigned: list[str] = []
    for change_id, change_examples in by_change.items():
        earliest = min(str(e["created"]) for e in change_examples)
        for name, (start, end) in bounds.items():
            if start <= earliest < end:
                windows[name].extend(dict(e) for e in change_examples)
                break
        else:
            unassigned.append(change_id)
    return windows, sorted(unassigned)


def straddling_changes(windows: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[str]:
    """Every change id appearing in more than one window; must always be empty."""
    seen: dict[str, set[str]] = defaultdict(set)
    for name, examples in windows.items():
        for example in examples:
            seen[str(example["change_id"])].add(name)
    return sorted(change_id for change_id, names in seen.items() if len(names) > 1)


def seal(definition: Mapping[str, Any]) -> dict[str, Any]:
    """Hash and timestamp the test-window definition without collecting it."""
    canonical = json.dumps(definition, sort_keys=True, separators=(",", ":"))
    return {
        "definition": dict(definition),
        "definition_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
        "sealed_at": datetime.now(UTC).isoformat(),
        "accepted_at": None,
    }


# What can open the seal, one field per route, each holding the date `YYYY-MM-DD` it happened:
# in-principle acceptance of the registered report, or the second OSF update, filed on the
# registration before any fetch, that adds five steps to the plan (registered decisions,
# "Added after registration"). Neither opens it before `fetch_horizon()`. Each maps to
# the earliest date it can truly hold: acceptance follows the Stage 1 submission, and the second
# update was filed and accepted on 2026-12-24, its own date. So a slipped year, a placeholder date
# or the date of the first update, 2026-12-19, opens nothing (research log, 2026-12-24).
SEAL_OPENERS = {"accepted_at": "2026-11-20", "osf_update_at": "2026-12-24"}

_ISO_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def today_utc() -> str:
    """Today's date `YYYY-MM-DD` in UTC, the zone Gerrit's timestamps are in."""
    return datetime.now(UTC).date().isoformat()


def _day(value: object) -> date | None:
    """`value` as a calendar date when it is a string `YYYY-MM-DD` naming a real day."""
    if not isinstance(value, str) or not _ISO_DAY.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def seal_refusal(seal_record: Mapping[str, Any], *, today: str | None = None) -> str | None:
    """Why the test window stays sealed on `today` (UTC by default), or None once it may be read.

    It opens only when both hold: an opener in `SEAL_OPENERS` records a real date from its
    earliest possible date through today (a date still to come, one before it could have
    happened, or anything that is not a date, opens nothing), and today has reached
    `fetch_horizon()`, whichever route opened it. When none opened it, a date before its opener's
    earliest is named beside that earliest date.
    """
    checked = today if today is not None else today_utc()
    now = _day(checked)
    if now is None:
        raise ValueError(f"today must be a date YYYY-MM-DD, not {checked!r}")
    recorded = [
        (name, when, date.fromisoformat(earliest))
        for name, earliest in SEAL_OPENERS.items()
        if (when := _day(seal_record.get(name)))
    ]
    if not any(earliest <= when <= now for _, when, earliest in recorded):
        early = [
            f"{name} {when} is before {earliest}"
            for name, when, earliest in recorded
            if when < earliest
        ]
        if early:
            return f"records a date, but too early to open the seal: {'; '.join(early)}"
        return "records neither in-principle acceptance nor a filed OSF update dated by today"
    horizon = fetch_horizon()
    if now < date.fromisoformat(horizon):
        return f"the registered fetch horizon is {horizon}"
    return None


def is_test_window_unlocked(seal_record: Mapping[str, Any], *, today: str | None = None) -> bool:
    """True only once `seal_refusal` finds nothing keeping the test window sealed."""
    return seal_refusal(seal_record, today=today) is None


def seal_path(root: Path, org: str) -> Path:
    """Where an organization's seal lives: `<root>/<org>/seal.json`."""
    return Path(root) / org / "seal.json"


def read_seal(root: Path, org: str) -> dict[str, Any]:
    """The organization's seal record; a missing seal reads as one that never opened."""
    path = seal_path(root, org)
    record = json.loads(path.read_text()) if path.is_file() else {}
    if not isinstance(record, dict):
        raise ValueError(f"{path} is not a seal record")
    return record


def seal_open(root: Path, org: str, *, today: str | None = None) -> bool:
    """Whether the organization's test window may be read on `today` (`seal_refusal`); a missing
    seal is locked."""
    return is_test_window_unlocked(read_seal(root, org), today=today)
