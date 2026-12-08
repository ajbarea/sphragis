"""The study's time windows, and where the sealed confirmatory test window starts.

Kept apart from `cli` so `notedb.collect`, which refuses to read past the seal before fetching
anything, and the experiment modules can read them without importing the collection CLI: `cli`
already imports from `notedb`.
"""

from __future__ import annotations

TEST_WINDOW_START = "2025-11-01"

# Window bounds are a study parameter, not a runtime flag: they are fixed in the Stage 1
# report and changing them after the fact would move the confirmatory set.
#
# The test window runs twelve months rather than ten. The gate is conjunctive, so its power
# is the probability BOTH organizations clear zero, and twelve months clears it more often than
# ten (the figures that chose it are superseded as absolute power; see the ROADMAP's registered
# decisions) for 0.4 points of additional differential censoring, still a twelfth of what the
# dev window carries. It is set before any test data exists to be seen: 2026-10 closes before
# the Stage 1 submission on 2026-11-20, and the window is fetched only once its seal opens
# (`split.is_test_window_unlocked`) and the fetch horizon has passed.
WINDOWS = {
    "pilot": ("2024-10-01", "2024-11-01"),
    "train": ("2024-11-01", "2025-09-01"),
    "dev": ("2025-09-01", TEST_WINDOW_START),
    "test": (TEST_WINDOW_START, "2026-11-01"),
}

# The test window is fetched no earlier than this many months after it ends, so that the
# confirmatory contrast's censoring is a protocol guarantee rather than an accident of when the
# seal opened ("fetched at least three months after it ends", Stage 1 plan, OSF jhnva). The
# window ends 2026-11-01, so the earliest fetch is 2027-02-01: the capture projection the
# simulations read (OpenStack's captured 0.973) counts changes updated through 2027-01, a month
# that is whole only from 2027-02-01.
FETCH_HORIZON_MONTHS = 3


def shift_month(month: str, months: int) -> str:
    """The month `YYYY-MM` that lies `months` after `month` (before it when negative)."""
    year, number = (int(part) for part in month[:7].split("-"))
    if not 1 <= number <= 12:
        raise ValueError(f"no month {month[:7]!r}")
    index = year * 12 + number - 1 + months
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def fetch_horizon() -> str:
    """The first day `YYYY-MM-DD` the sealed test window may be fetched on."""
    return f"{shift_month(WINDOWS['test'][1], FETCH_HORIZON_MONTHS)}-01"
