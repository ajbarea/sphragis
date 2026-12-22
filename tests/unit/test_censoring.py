"""The lag each route's snapshots show, from creation to what the collection boundary selects on."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import censoring  # noqa: E402  # ty: ignore[import-not-found]

from sphragis.corpus.storage import write_snapshot  # noqa: E402


def _row(number: int, created: str, **fields: object) -> dict:
    return {
        "_number": number,
        "change_id": f"I{number}",
        "project": "p",
        "created": f"{created}-05 00:00:00.000000000",
        **fields,
    }


def _snapshots(root: Path, months: dict[str, list[dict]]) -> None:
    for month, rows in months.items():
        write_snapshot(root, "o", month, rows, record={})


def test_a_github_row_settles_in_the_month_that_lists_its_merge(tmp_path: Path) -> None:
    _snapshots(
        tmp_path,
        {
            "2024-12": [_row(1, "2024-12", github={})],
            # Another repository's pull request 1: a number names a change only within its project.
            "2025-01": [dict(_row(1, "2024-12", github={}), project="q")],
            "2025-02": [_row(2, "2024-12", github={}), _row(3, "2025-01", github={})],
        },
    )
    end = censoring.month_index("2025-03-01")
    seen = censoring.observations("o", end, root=tmp_path)
    assert sorted(seen) == [(0, 3), (1, 2), (1, 3), (2, 3)]
    only = {("p", "I2", "2024-12-05 00:00:00.000000000")}
    assert censoring.observations("o", end, only=only, root=tmp_path) == [(2, 3)]


def test_a_gerrit_row_settles_at_its_last_update_and_is_counted_once(tmp_path: Path) -> None:
    # Its own date is read, not its file's: the git route files a change by the month it merged in.
    held = _row(1, "2024-12", id="p~1", updated="2025-02-09 00:00:00.000000000")
    again = dict(held, updated="2025-03-09 00:00:00.000000000")
    _snapshots(tmp_path, {"2025-01": [held], "2025-02": [again]})
    end = censoring.month_index("2025-03-01")
    assert censoring.observations("o", end, root=tmp_path) == [(2, 3)]


def test_a_month_of_the_test_fetch_moves_no_reading(tmp_path: Path) -> None:
    """The windows were cut from what was collected before it, and are sized by that alone."""
    _snapshots(tmp_path, {"2025-10": [_row(1, "2025-09", github={})]})
    end = censoring.month_index("2025-10")
    before = censoring.observations("o", end, root=tmp_path)
    _snapshots(tmp_path, {"2025-12": [_row(2, "2025-09", github={})]})
    assert censoring.observations("o", end, root=tmp_path) == before == [(1, 1)]
    examples = tmp_path / "o" / "examples"
    examples.mkdir()
    for month in ("2025-10", "2025-12"):
        (examples / f"{month}.jsonl").write_text("")
    assert censoring.last_collected("o", tmp_path) == "2025-10"
