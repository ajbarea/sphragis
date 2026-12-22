"""An organization's deduplicated examples, once the test fetch has joined its frozen windows.

The pilot, training and development windows were frozen by digest before any test fetch, and K, the
bounds and the admissible splits rest on them. The fetch then adds months that hold test-window
changes and also changes created earlier that settled late. Read together, those would change the
earlier windows. So from the first such month on, the earlier windows are the frozen split files,
and a late change joins no window. A reader of the earlier windows alone takes
`load.earlier_examples`, which reads none of those months.

Until such a month exists, a corpus is deduplicated whole, as it was when it was frozen.

Two rules about the test window alone were decided on 2026-12-22, before any test data (registered
decisions, "Added after registration"). Each is one function here: `dedup_against_frozen` and
`leave_out_reused_change_ids`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from sphragis.corpus.load import built_dir, in_test_window, refined_month_files
from sphragis.corpus.manifest import verify
from sphragis.corpus.pipeline import run_dedup
from sphragis.corpus.windows import TEST_WINDOW_START, WINDOWS

Row = dict[str, Any]
FROZEN = tuple(name for name in WINDOWS if name != "test")
#: Tags a row with its place in the refined files, since an id is not unique until deduplicated.
_AT = "_position"


class Kept(NamedTuple):
    """What survives of a corpus, in deduplication order, and where each row was refined."""

    rows: list[Row]
    #: Per row, its position in the corpus's refined files read in order.
    positions: list[int]
    #: Per position, the month file it came from.
    months: list[str]
    removed: dict[str, int]


def dedup_against_frozen(
    frozen: Sequence[Mapping[str, Any]], test: Sequence[Mapping[str, Any]]
) -> tuple[list[Row], dict[str, int]]:
    """The test examples deduplication keeps beside the frozen ones, and what was removed: a copy of
    a frozen example or an earlier test one, boilerplate, and an id already held.

    Every frozen example is earlier than every test one, so the earliest copy is the frozen one.
    Boilerplate is judged over both, and a frozen example it would remove stays: only test
    examples are ever left out here.
    """
    kept, removed = run_dedup([*frozen, *test])
    held = {row["id"] for row in frozen}
    survivors = [row for row in kept if in_test_window(row) and row["id"] not in held]
    lost = len(test) - len(survivors)
    # A frozen example counted as boilerplate was not removed, so the counts are the test's own.
    removed["boilerplate"] -= sum(removed.values()) - lost
    return survivors, removed


def leave_out_reused_change_ids(
    frozen: Sequence[Mapping[str, Any]], test: Sequence[Mapping[str, Any]]
) -> tuple[list[Row], int]:
    """The test examples whose Change-Id is in no frozen window, and how many others there were.

    A cherry-pick can carry the Change-Id of a change already held. Kept, it would put one
    Change-Id in two windows; placed by its earliest example, it would join training. The frozen
    change is unchanged, and `read_kept` refuses a test example that still shares its Change-Id.
    """
    held = {row["change_id"] for row in frozen}
    fresh = [dict(row) for row in test if row["change_id"] not in held]
    return fresh, len(test) - len(fresh)


def _line(row: Mapping[str, Any]) -> str:
    return json.dumps({k: v for k, v in row.items() if k != _AT}, sort_keys=True)


def frozen_rows(root: Path, org: str, refined: Sequence[Row]) -> list[Row]:
    """The frozen windows' rows, each the refined row it was frozen from, in split-file order.

    Refused unless the split files match the manifest and every row in them is still among the
    refined ones: the manifest's digest covers ids alone, and a run reads the text.
    """
    org_dir = Path(root) / org
    try:
        manifest = json.loads((org_dir / "manifest.json").read_text())
        lines = {
            name: (org_dir / "splits" / f"{name}.jsonl").read_text().splitlines() for name in FROZEN
        }
    except FileNotFoundError as error:
        raise SystemExit(
            f"{org}: holds months from the test fetch but no frozen windows ({error.filename}); "
            "the earlier windows are frozen before that fetch"
        ) from error
    windows = {name: [json.loads(line) for line in held] for name, held in lines.items()}
    problems = verify(manifest, {n: [str(r["id"]) for r in rows] for n, rows in windows.items()})
    if problems:
        raise SystemExit(f"{org}: frozen windows differ from their manifest: {problems}")
    at: dict[str, Row] = {}
    for row in refined:
        at.setdefault(_line(row), row)
    found = [at.get(_line(row)) for name in FROZEN for row in windows[name]]
    rows = [row for row in found if row is not None]
    if len(rows) != len(found):
        raise SystemExit(
            f"{org}: {len(found) - len(rows)} frozen examples are not among the refined ones; "
            "rebuild the earlier months as they were frozen"
        )
    return rows


def read_kept(root: Path, org: str) -> Kept:
    """`org`'s examples after deduplication, its frozen windows as they were frozen.

    Refused as `load.refined_month_files` refuses: a stale corpus, or test-window examples while
    the seal is closed.
    """
    refined: list[Row] = []
    months: list[str] = []
    for path in refined_month_files(root, org):
        for line in path.read_text().splitlines():
            if line:
                refined.append({**json.loads(line), _AT: len(refined)})
                months.append(path.name)
    fetched = [month[:7] >= TEST_WINDOW_START[:7] for month in months]
    test = [row for row in refined if in_test_window(row)]
    if not (any(fetched) or test):
        kept, removed = run_dedup(refined)
    elif not built_dir(root, org).is_dir():
        # A half cut from a corpus the fetch has joined holds what this function kept of its source.
        # Deduplicated again, its share of boilerplate would be judged beside test examples, and
        # frozen ones would go. In deduplication's order, so a run trains in the order it did.
        kept = sorted(refined, key=lambda row: (str(row["created"]), str(row["id"])))
        removed = {}
    else:
        frozen = frozen_rows(root, org, refined)
        late = sum(
            new and not in_test_window(row) for new, row in zip(fetched, refined, strict=True)
        )
        fresh, reused = leave_out_reused_change_ids(frozen, test)
        survivors, removed = dedup_against_frozen(frozen, fresh)
        removed |= {"late_change": late, "reused_change_id": reused}
        if {row["change_id"] for row in survivors} & {row["change_id"] for row in frozen}:
            # The split would place the whole change in the earlier window, training included.
            raise SystemExit(f"{org}: a test-window example shares a frozen window's Change-Id")
        kept = [*frozen, *survivors]
    positions = [row[_AT] for row in kept]
    return Kept(
        [{k: v for k, v in row.items() if k != _AT} for row in kept], positions, months, removed
    )
