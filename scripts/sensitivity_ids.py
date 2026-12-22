"""The examples each registered sensitivity of H1 removes, by id, for one organization and window.

Four of the readings registered beside the pass rule recompute an H1 cell without a set of examples
(registered decisions, "Readings beside the pass rule"): those whose change's merged commit message
carries an AI trailer naming a tool (`scripts/ai_trailers.py`'s flagged changes), those whose
(project, Change-Id) sits only on release, maintenance or deployment branches
(`sphragis.corpus.backports`; a GitHub member's by its own rule, which needs `--release-lines` and
`--answers`), those whose revision changes the hunk's layout alone
(`sphragis.experiment.layout`), and those whose added lines stood in their project at the evaluated
weights' upload (`scripts/backport_lookup.py`'s found class). A run's rows carry ids and Change-Ids
but no project, so the ids are read here, from the corpus the partitions were built from,
deduplicated and split as the study loads it; `partition_pilot.py --without NAME=FILE` drops them
from every run.

    uv run --no-sync --no-active python scripts/sensitivity_ids.py \\
        --root ~/ajsoftworks/sphragis-data/corpus-v3 --org openstack \\
        --ai-trailers datasets/results/ai-trailers.json \\
        --lookup datasets/results/backport-lookup-openstack.json \\
        --out datasets/results/sensitivity-ids-openstack-dev.json

Apache and .NET take their own trailer artifact and two inputs more:

        --release-lines datasets/results/github-release-lines-dotnet.json \\
        --answers ~/ajsoftworks/sphragis-data-local/github/merges/answers-dotnet.jsonl
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from sphragis.corpus.backports import (
    BACKPORT,
    GITHUB_READING,
    GITHUB_RELEASE,
    github_backport,
    index_changes,
    merge_up_projects,
    only_backport,
    registered_merge_up,
    release_named,
)
from sphragis.corpus.github import GITHUB_ORGS
from sphragis.corpus.split import seal_open, seal_path
from sphragis.corpus.windows import WINDOWS
from sphragis.durable import read_records
from sphragis.experiment.holdout import window_split
from sphragis.experiment.layout import language, row_layout_only, whitespace_only
from sphragis.provenance import provenance_header

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, required=True, help="the corpus the partitions came from")
parser.add_argument("--org", required=True)
parser.add_argument(
    "--window",
    default="dev",
    choices=sorted(WINDOWS),
    help="the test window only once it is unsealed, as the runner reads it",
)
parser.add_argument("--ai-trailers", type=Path, required=True, help="ai_trailers.py's artifact")
parser.add_argument(
    "--lookup", type=Path, required=True, help="backport_lookup.py's artifact for the organization"
)
parser.add_argument(
    "--release-lines", type=Path, help="GitHub: github_release_lines.py's artifact, fixed once"
)
parser.add_argument("--answers", type=Path, help="GitHub: github_merges.py's answers")
parser.add_argument("--out", type=Path, required=True)


def found_before_checkpoint(lookup: dict, org: str, window: str, ids: list[str]) -> list[str]:
    """The examples `backport_lookup.py` found at η ≥ 0.8, refused unless its reading covers
    exactly this read's examples of the organization and window."""
    if lookup.get("org") != org or window not in lookup.get("windows", {}):
        raise SystemExit(f"the lookup artifact holds no {org} {window} window")
    reading = lookup["windows"][window]
    found = set(reading["ids"]["found"])
    if reading["examples"] != len(ids):
        raise SystemExit(
            f"the lookup read {reading['examples']} {window} examples, this read has {len(ids)}; "
            "rerun backport_lookup.py on this corpus"
        )
    if not found <= set(ids):
        raise SystemExit(
            f"the lookup found {len(found - set(ids))} {window} examples this read does not hold; "
            "rerun backport_lookup.py on this corpus"
        )
    return sorted(found)


def flagged_changes(trailers: dict, org: str) -> set[tuple[str, str]]:
    """The (project, Change-Id) pairs `ai_trailers.py` found an AI trailer on."""
    if org not in trailers.get("orgs", {}):
        raise SystemExit(f"the AI-trailer artifact holds no {org}")
    pairs = set()
    for entry in trailers["orgs"][org]["changes_ai"]:
        project, change_id = entry.rsplit(" ", 1)
        pairs.add((project, change_id))
    return pairs


def github_backports(
    rows: list[dict], org: str, release_lines: Path | None, answers: Path | None
) -> tuple[list[str], list[str], dict[str, int], str]:
    """The examples a GitHub member's backport rule leaves out, those whose pull request GitHub no
    longer returns, the examples of each repository the fixed list does not hold, and the rule
    (`backports.github_backport`). The repositories' main lines and merge-backs come from the
    artifact fixed before the test window was fetched, the branch each pull request was merged into
    from `github_merges.py`'s answers. A repository not on the list counts as never merging back,
    its default branch as its pull requests' answers give it."""
    if release_lines is None or answers is None:
        raise SystemExit(f"{org}: its backport rule needs --release-lines and --answers")
    lines = json.loads(release_lines.read_text())
    if lines["org"] != org:
        raise SystemExit(f"{release_lines} holds {lines['org']}, not {org}")
    if lines.get("reading") != GITHUB_READING:
        raise SystemExit(f"{release_lines} was read under other patterns or dates than the rule's")
    held = {answer["change_id"]: answer for answer in read_records(answers)}
    missing = {r["change_id"] for r in rows} - held.keys()
    if missing:
        raise SystemExit(f"{answers} lacks {len(missing)} changes; rerun github_merges.py")
    found, unread, unlisted = [], [], Counter()
    for row in rows:
        answer = held[row["change_id"]]
        if answer.get("gone"):
            unread.append(row["id"])
            continue
        line = lines["repositories"].get(row["project"], {})
        if "default" not in line:
            unlisted[row["project"]] += 1
            line = {**line, "default": answer.get("default")}
        if release_named(answer["base"]) and not line["default"]:
            raise SystemExit(
                f"{row['project']}: no default branch known; delete its lines from {answers}, read "
                "before they carried it, and rerun github_merges.py"
            )
        if github_backport(answer["base"], line):
            found.append(row["id"])
    rule = (
        f"merged into a branch matching {BACKPORT.pattern} or {GITHUB_RELEASE.pattern} (ignoring"
        f" case) that is not the repository's main line, outside {release_lines}'s merge_back"
    )
    return sorted(found), sorted(unread), dict(sorted(unlisted.items())), rule


def covers(trailers: dict, window: str) -> bool:
    """Whether the trailer searches span the window: changes are flagged only where searched."""
    start, end = WINDOWS[window]
    return trailers["since"] <= start and end <= trailers["merged_before"]


def whitespace_counts(rows: list[dict]) -> dict[str, dict[str, int]]:
    """Per rule, the whitespace-only revisions and how many of them are layout-only."""
    counts: dict[str, dict[str, int]] = {}
    for row in rows:
        if not whitespace_only(row["before"], row["after"]):
            continue
        tally = counts.setdefault(language(row["path"]) or "other", {"revisions": 0, "layout": 0})
        tally["revisions"] += 1
        tally["layout"] += row_layout_only(row)
    return dict(sorted(counts.items()))


def main() -> None:
    args = parser.parse_args()
    # Before the trailer artifact is asked whether it spans the window; `window_split` asks again.
    if args.window == "test" and not seal_open(args.root, args.org):
        raise SystemExit(f"{args.org}'s test window is sealed: {seal_path(args.root, args.org)}")
    trailers = json.loads(args.ai_trailers.read_text())
    if not covers(trailers, args.window):
        raise SystemExit(
            f"{args.ai_trailers} searched changes merged {trailers['since']} to "
            f"{trailers['merged_before']}, not the {args.window} window {WINDOWS[args.window]}; "
            "for the test window, once its seal opens, rerun "
            + ("github_merges.py" if args.org in GITHUB_ORGS else "ai_trailers.py --through-test")
        )
    try:
        _, rows, read = window_split(args.root, args.org, eval_window=args.window)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    lookup = json.loads(args.lookup.read_text())
    ai = flagged_changes(trailers, args.org)
    earlier = args.window != "test"
    branches, merged = index_changes(args.root, args.org, earlier=earlier)
    merge_up = registered_merge_up(
        args.org, merge_up_projects(args.root, args.org, earlier=earlier)
    )
    # The searches are bounded by merge date and windows by creation date, so an example whose
    # change merged on or after the search bound, or never, was never searched: counted, so the
    # AI-assisted reading states what it could not see.

    asked = trailers["orgs"][args.org].get("changes_read")

    def searched(row: dict) -> bool:
        if asked is not None:  # GitHub: each held pull request was asked for by number
            return row["change_id"] in asked
        when = merged.get((row["project"], row["change_id"]))
        return when is not None and when < trailers["merged_before"]

    unsearched = sorted(r["id"] for r in rows if not searched(r))
    if args.org in GITHUB_ORGS:
        backport_ids, unread, unlisted, backport_rule = github_backports(
            rows, args.org, args.release_lines, args.answers
        )
    else:
        unread, unlisted = [], {}
        backport_ids = sorted(
            r["id"]
            for r in rows
            if only_backport(
                branches.get((r["project"], r["change_id"]), set()),
                merge_up=r["project"] in merge_up,
            )
        )
        backport_rule = (
            f"(project, Change-Id) only on branches matching {BACKPORT.pattern}, outside the"
            f" projects that merge their release branches up ({sorted(merge_up)})"
        )
    removed = {
        "ai_assisted": sorted(r["id"] for r in rows if (r["project"], r["change_id"]) in ai),
        "backport_only": backport_ids,
        "layout_only": sorted(r["id"] for r in rows if row_layout_only(r)),
        "found_before_checkpoint": found_before_checkpoint(
            lookup, args.org, args.window, [r["id"] for r in rows]
        ),
    }
    report = {
        "org": args.org,
        "window": args.window,
        "source": read["source"],
        "examples": len(rows),
        "changes": len({(r["project"], r["change_id"]) for r in rows}),
        "rules": {
            "ai_assisted": f"(project, Change-Id) among {args.ai_trailers}'s changes_ai",
            "backport_only": backport_rule,
            "layout_only": "the revision changes the hunk's layout alone (experiment.layout)",
            "found_before_checkpoint": (
                f"η ≥ {lookup['rule']['found_from']} in {args.lookup}: the added lines stood in the"
                " project's branches at the evaluated weights' upload (corpus.lookup)"
            ),
        },
        "ids": removed,
        # The revisions that keep every character but whitespace, by the rule judging their file
        # (`experiment.layout.language`, `other` for a file whose whitespace can carry meaning),
        # beside how many of those it read as layout.
        "whitespace_only": whitespace_counts(rows),
        "ai_unsearched": unsearched,
        # GitHub: the examples whose pull request no longer answers, so its branch is unknown, and
        # those of repositories not on the fixed list, by repository.
        **(
            {"backport_unread": unread, "backport_unlisted": unlisted}
            if args.org in GITHUB_ORGS
            else {}
        ),
        # The lookup's other classes, reported beside its sensitivity as registered.
        "lookup_counts": {
            name: lookup["windows"][args.window][name]
            for name in ("suspicious", "no_eligible_line", "no_reference")
        },
        # Every example this listing was made from, so a reader can check its runs came from it.
        "universe": sorted(r["id"] for r in rows),
        "provenance": provenance_header(),
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(
        {name: len(ids) for name, ids in removed.items()},
        f"of {len(rows)};",
        f"{len(unsearched)} unsearched",
        *(
            [f"{len(unread)} of unread branch, {sum(unlisted.values())} in unlisted projects"]
            if args.org in GITHUB_ORGS
            else []
        ),
    )
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
