"""Two pseudo-organizations built from one organization's own projects.

The registered gate asks whether an adapter trained on one organization beats an adapter
trained on another, on the first organization's held-out refinements. It cannot by itself say
whether the *organization* is what the adapters learned: a project, a codebase family or a
document type would all produce the same reading, and this study's own separability probe
already reports that two projects inside one organization separate as well as two
organizations do.

This builds the control that answers it. One organization's projects are split into two
halves, each half is written as its own pseudo-organization under a new corpus root, and the
registered runner is pointed at the result with no change at all. If an arbitrary boundary
inside one organization reproduces the cross-organization contrast, the gate is reading
project idiom and the organization is not the unit. If it returns nothing where the real
boundary returns a gain, the boundary is doing the work.

The split is deterministic and stated in advance, because a placebo whose partition can be
reshuffled until it behaves is not a control. Projects are sorted by training-window example
count, largest first, and each is assigned to whichever side is smaller so far: the greedy
least-loaded rule, no seed, no search, and the resulting counts are recorded beside the
corpus rather than chosen.

    uv run --no-sync python scripts/placebo_corpus.py \
        --root ~/ajsoftworks/sphragis-data/corpus-windows --org qt \
        --out-root ~/ajsoftworks/sphragis-data/corpus-windows-placebo-qt
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from sphragis.corpus.frozen import read_kept
from sphragis.corpus.halves import assign, project_counts
from sphragis.corpus.load import (
    built_dir,
    in_test_window,
    mark_derived,
    refined_dir,
    refined_month_files,
)
from sphragis.corpus.windows import TEST_WINDOW_START, WINDOWS
from sphragis.experiment.planted import PLANT_CONVENTIONS, ROW_CONVENTIONS, plant
from sphragis.provenance import provenance_header

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, required=True, help="a built corpus root")
parser.add_argument("--org", required=True, help="the organization to split against itself")
parser.add_argument(
    "--out-root", type=Path, required=True, help="root for the pseudo-organizations"
)
parser.add_argument(
    "--names",
    nargs=2,
    default=None,
    help="the two pseudo-organization names; defaults to <org>-a and <org>-b",
)
parser.add_argument(
    "--dedup-org",
    action="store_true",
    help="deduplicate the whole organization before assigning halves, so every partition "
    "scores the identical held-out examples (the repeated-partition design)",
)
parser.add_argument(
    "--partition-seed",
    type=int,
    default=None,
    help="an alternative balanced partition (seeded order); omitted, the registered split",
)
parser.add_argument(
    "--plant",
    type=float,
    default=None,
    help="plant each half's own convention (--plant-convention) in this fraction of the "
    "refinements it can change, every window (outcome-neutral check 5 at its organization's "
    "`cells.registered_plant`: 1.0 with `code`, or 0.5 with `marker` on Qt and .NET)",
)
parser.add_argument(
    "--plant-convention",
    choices=sorted(PLANT_CONVENTIONS),
    default="marker",
    help="what --plant imposes: `code`, each half's quote style on Python, PHP and "
    "JavaScript and its control-keyword spacing on C++, Java and C#, check 5 on OpenStack, "
    "Wikimedia and Apache; "
    "`quotes`, the exchange rate's, on Python alone; `marker`, each half's end-of-line marker, "
    "check 5 on Qt and .NET and every organization's before 2026-11-16",
)
# The symmetric calibration's seed, so the plant is drawn as it was there.
parser.add_argument("--plant-seed", type=int, default=11)
parser.add_argument(
    "--train-window",
    default="train",
    help="the window whose counts the split balances; the others follow the same assignment",
)


def main() -> None:
    args = parser.parse_args()
    months = refined_month_files(args.root, args.org)
    if not months:
        raise SystemExit(f"no refined examples under {args.root / args.org}")

    rows_by_month = {
        month.name: [json.loads(line) for line in month.read_text().splitlines() if line]
        for month in months
    }
    fetched = {month for month in rows_by_month if month[:7] >= TEST_WINDOW_START[:7]}
    if not args.dedup_org and (
        fetched or any(in_test_window(r) for rows in rows_by_month.values() for r in rows)
    ):
        raise SystemExit(
            f"{args.org} holds months of the test fetch: halve it with --dedup-org, so the earlier "
            "windows stay as they were frozen"
        )
    dedup_removed: dict[str, int] | None = None
    if args.dedup_org:
        # Once over the organization, so no pair of duplicates can land in different halves and
        # survive in both, and every partition is scored on the same examples. A half that holds
        # the test window is not deduplicated again (`frozen.read_kept`).
        # By position, not by example id: an id is not unique across cherry-picks until dedup
        # itself has settled it.
        flat = [(month, row) for month, rows in rows_by_month.items() for row in rows]
        held = read_kept(args.root, args.org)
        dedup_removed, survivors = held.removed, set(held.positions)
        rows_by_month = {month: [] for month in rows_by_month}
        for i, (month, row) in enumerate(flat):
            if i in survivors:
                rows_by_month[month].append(row)
    if args.plant is not None:
        # A planted run is never read on the test window. Without its months a planted half is the
        # one it was before the fetch, deduplicated again after its text is rewritten.
        rows_by_month = {m: rows for m, rows in rows_by_month.items() if m not in fetched}
    # The split balances the window the adapters train on, because that is the budget a side
    # could be advantaged by. Every other window follows the same project assignment, so no
    # window is balanced twice and the evaluation sets are whatever the assignment gives.
    train_counts = project_counts(
        (row for rows in rows_by_month.values() for row in rows), WINDOWS[args.train_window]
    )
    if len(train_counts) < 2:
        raise SystemExit(f"{args.org} has {len(train_counts)} projects in {args.train_window}")

    side_of = assign(dict(train_counts), args.partition_seed)
    names = args.names or [f"{args.org}-a", f"{args.org}-b"]
    if len(set(names)) != 2:
        raise SystemExit(f"two distinct half names are needed, got {names}")
    for name in names:
        # A half is written over whatever corpus already carries its name under --out-root, so
        # a name must be a plain name, and never one a built corpus (its source included) has.
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            raise SystemExit(f"{name!r} is not a plain corpus name")
        if built_dir(args.out_root, name).exists():
            raise SystemExit(
                f"{name} is a built corpus under {args.out_root}; it would be overwritten"
            )
    # A reused out-root would keep months an earlier split wrote for a half that now has none.
    for name in names:
        for stale in refined_dir(args.out_root, name).glob("*"):
            if stale.is_file():
                stale.unlink()
    per_side: dict[int, Counter[str]] = {0: Counter(), 1: Counter()}
    written: dict[int, int] = {0: 0, 1: 0}

    by_month: dict[str, dict[int, list[dict]]] = {}
    for month, rows in rows_by_month.items():
        halves: dict[int, list[dict]] = defaultdict(list)
        for row in rows:
            # A project with no training-window rows was never assigned; it belongs to
            # neither side and is dropped rather than silently landing on side 0.
            side = side_of.get(row["project"])
            if side is None:
                continue
            row = dict(row, org=names[side])
            halves[side].append(row)
        by_month[month] = halves
    planted: dict[str, dict] | None = None
    if args.plant is not None:
        # Each half its own marker at the same rate, over all its windows, drawn as
        # `symmetric_planted_corpora` draws them: the convention is the half's, so the
        # references it is scored on carry it too.
        planted = {}
        transforms, applies = PLANT_CONVENTIONS[args.plant_convention]
        for side, offset in ((0, 2), (1, 1)):
            rows = [row for halves in by_month.values() for row in halves.get(side, [])]
            by_row = args.plant_convention in ROW_CONVENTIONS
            marked, report = plant(
                rows,
                fraction=args.plant,
                seed=args.plant_seed + offset,
                applies=applies,
                record_ids=True,
                **({"by_row": transforms[side]} if by_row else {"transform": transforms[side]}),
            )
            # Where a half's convention is the organization's own (Qt writes `if (`), the plant
            # changes few of its rows, though each carries the convention: those carrying it are
            # the rows the other half's transform would change.
            if by_row:
                other = transforms[1 - side]
                carrying = sum(
                    other(str(r.get("after", "")), r) != r.get("after", "") for r in marked
                )
                report["carrying"] = float(carrying)
                report["carrying_fraction"] = carrying / len(marked) if marked else 0.0
            planted[names[side]] = report
            marked_rows = iter(marked)
            for halves in by_month.values():
                if side in halves:
                    halves[side] = [next(marked_rows) for _ in halves[side]]

    for month, halves in by_month.items():
        for side, kept in halves.items():
            # Written as refined months of a derived corpus: the halves have no builds of their
            # own, and the loader checks them against the rules their source was refined under.
            out = refined_dir(args.out_root, names[side])
            out.mkdir(parents=True, exist_ok=True)
            (out / month).write_text("".join(json.dumps(r) + "\n" for r in kept))
            written[side] += len(kept)
            per_side[side][month] += len(kept)

    for name in names:
        mark_derived(args.out_root, name, source_root=args.root, source_org=args.org)
    manifest = {
        "provenance": provenance_header(),
        "source_root": str(args.root),
        "source_org": args.org,
        "rule": "greedy least-loaded over training-window example counts, largest first"
        if args.partition_seed is None
        else "greedy least-loaded over training-window example counts, seeded order",
        "partition_seed": args.partition_seed,
        "dedup_org": dedup_removed,
        "plant": None
        if planted is None
        else {
            "convention": args.plant_convention,
            "fraction": args.plant,
            "seed": args.plant_seed,
            "halves": planted,
        },
        "train_window": args.train_window,
        "names": names,
        "projects": {
            names[side]: sorted(p for p, s in side_of.items() if s == side) for side in (0, 1)
        },
        "train_examples": {
            names[side]: sum(c for p, c in train_counts.items() if side_of[p] == side)
            for side in (0, 1)
        },
        "examples_written": {names[side]: written[side] for side in (0, 1)},
        "dropped_projects": sorted(
            {row["project"] for rows in rows_by_month.values() for row in rows} - set(side_of)
        ),
    }
    args.out_root.mkdir(parents=True, exist_ok=True)
    (args.out_root / "placebo.json").write_text(json.dumps(manifest, indent=2) + "\n")
    for side in (0, 1):
        print(
            f"{names[side]:16} {len(manifest['projects'][names[side]]):4} projects, "
            f"{manifest['train_examples'][names[side]]:6} train examples, "
            f"{written[side]:6} written"
        )
    print(f"wrote {args.out_root / 'placebo.json'}")


if __name__ == "__main__":
    main()
