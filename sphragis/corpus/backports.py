"""Which changes sit on release, maintenance or deployment branches: the backport rule.

A backport shares its Change-Id with the change it was picked from, and the examples keep no
branch, so the rule reads every raw change with an example's (project, Change-Id): an example is
only on a backport branch when every such change is, and possibly from one when any is. Both
count only backports that keep their Change-Id. One definition, read by `backport_share.py`
(the bounds) and `sensitivity_ids.py` (the examples the registered sensitivity removes).
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from sphragis.corpus.github import GITHUB_ORGS
from sphragis.corpus.storage import iter_snapshot
from sphragis.corpus.windows import TEST_WINDOW_START

# Release, maintenance and deployment branches, as named on the hosts (read from the raw
# snapshots): OpenStack `stable/`, `unmaintained/`, `bugfix/`, `release_N` and StarlingX `r/stx`;
# MediaWiki `REL1_xx` (also under `fundraising/`), `wmf/` and `deploy/wmf/`, `wmf_deploy`,
# `deployment` and a bare `stable`; Qt's version lines (`6.8`, `6.8.1`, Creator's `15.0`), `lts-`
# lines, Design Studio's `qds/4.7` and `qds-4.6`, and the Yocto releases its layers keep. A bare
# version names a release line on the other hosts too (`2024.1`). Feature branches (`feature/`,
# `f/`) are development, as are Qt's `dev`, `master`, `qds/dev` and `upstream-master`, and the
# `N-based` lines its Chromium fork for Qt WebEngine develops on, whose examples are Qt's own
# patches; its `[Backport]` picks of upstream fixes there are not read as backports.
#: The Yocto Project's releases from Dunfell (3.1) through those announced
#: (wiki.yoctoproject.org/wiki/Releases, read 2026-10-19), so a layer's later line reads too.
YOCTO = [
    "dunfell",
    "gatesgarth",
    "hardknott",
    "honister",
    "kirkstone",
    "langdale",
    "mickledore",
    "nanbield",
    "scarthgap",
    "styhead",
    "walnascar",
    "whinlatter",
    "wrynose",
    "blacksail",
    "garburn",
]
BACKPORT = re.compile(
    r"^(?:stable(?:/|-|$)|unmaintained/|bugfix/|release_[\d.]+$|r/stx|(?:fundraising/)?REL\d"
    r"|(?:deploy/)?wmf/|wmf_deploy$|deployment$"
    r"|\d+(?:\.\d+)+$|lts-\d|qds[/-]\d"
    rf"|(?:{'|'.join(YOCTO)})$)"
)
#: A merge onto a branch, as Gerrit and git title it (`Merge branch 'X'`, `Merge remote-tracking
#: branch 'origin/X'`) or as Qbs does (`Merge X into master`).
MERGE_FROM = re.compile(
    r"^Merge (?:remote-tracking )?branch '(?:origin/)?([^']+)'|^Merge '?([\w.+/-]+?)'? into "
)
#: The merge-up projects each organization's raw changes showed when the reading was registered
#: (registered decisions, 2026-10-19), so a merge in a later window cannot change it for a test
#: read; an organization not listed is read from its changes.
MERGE_UP = {
    "openstack": frozenset(),
    "wikimedia": frozenset(),
    "qt": frozenset(
        {
            "installer-framework/installer-framework",
            "qbs/qbs",
            "qt-creator/perfparser",
            "qt-creator/plugin-telemetry",
            "qt-creator/qt-creator",
            "qt/qttranslations",
        }
    ),
}

#: Release branches as Apache's and .NET's repositories name them, beside `BACKPORT` (registered
#: decisions, "Added after registration", 2026-12-22): `release/9.0` and `branch-3.1`, `7.0.x`,
#: `maven-3.9.x`, Airflow's `v2-10-stable`, MSBuild's `vs17.14`, IoTDB's `dev/1.3`, TinkerPop's
#: `3.7-dev` and Ozone's `ozone-1.4`.
GITHUB_RELEASE = re.compile(
    r"^(?:release|branch|stable|support|maintenance|servicing|rel)[-_/](?:[a-z]+-?)?v?\d"
    r"|^\d+(?:[._]\d+)*[._]x$"
    r"|^[a-z][\w./-]*-\d+(?:\.\d+)*\.x$"
    r"|^(?:[\w-]+/)?v\d+-\d+(?:-(?:stable|test))?$"
    r"|^vs\d+\.\d+$|^dev/\d+\.\d+$|^\d+\.\d+-dev$"
    r"|^ozone-\d",
    re.IGNORECASE,
)
#: A merge onto a branch as GitHub's repositories title it: git's own titles, .NET's merge-flow
#: (`from dotnet/merge/release/9.0-to-main`) and a bare `Merge release/9.0 into main`.
GITHUB_MERGED_FROM = re.compile(
    r"Merge (?:remote-tracking )?(?:branch(?:es)? )?'(?:origin/|upstream/|apache/)?([\w./-]+)'"
    r"|from [\w-]+/merge/([\w./-]+?)-to-"
    r"|^Merge (?!pull request)(?:origin/|upstream/|apache/)?([\w./-]+)(?: |$)",
    re.IGNORECASE,
)


#: The default branches' commits searched for merges back: the pilot, train and development windows'
#: months, all before the test window opens.
MERGED_SINCE, MERGED_UNTIL = "2024-10-01T00:00:00Z", "2025-10-31T23:59:59Z"

#: What a read of the merge-backs depends on. Each read and the artifact made from it record this,
#: so neither passes for one made under other patterns or dates.
GITHUB_READING = {
    "gerrit_pattern": BACKPORT.pattern,
    "release_pattern": GITHUB_RELEASE.pattern,
    "merge_pattern": GITHUB_MERGED_FROM.pattern,
    "merged_since": MERGED_SINCE,
    "merged_until": MERGED_UNTIL,
}


def release_named(branch: str) -> bool:
    """Whether a GitHub branch is named for a release."""
    return bool(BACKPORT.match(branch) or GITHUB_RELEASE.match(branch))


def release_merged_back(title: str, default: str) -> str | None:
    """The release branch a default-branch commit's title says it merged, if it says one."""
    match = GITHUB_MERGED_FROM.search(title)
    name = next((group for group in match.groups() if group), "") if match else ""
    return name if name != default and release_named(name) else None


def github_backport(branch: str, line: Mapping[str, Any]) -> bool:
    """Whether a pull request merged into `branch` is a backport: a release-named branch, not the
    repository's main line (its default, or the one most of its frozen examples were merged into),
    in a repository that does not merge its release branches back. `line` is the repository's entry
    in `github_release_lines.py`'s artifact, or its default branch alone where that holds none."""
    return (
        release_named(branch)
        and branch not in (line["default"], line.get("busiest"))
        and not line.get("merged_back")
    )


def raw_changes(root: Path, org: str, *, earlier: bool = False) -> Iterator[dict]:
    """Every raw change in an organization's snapshots, month by month; with `earlier`, in the
    months before the test window alone, so a report on the windows frozen from them stays as it
    was once the test fetch lists their changes again."""
    for path in sorted((Path(root) / org / "raw").glob("*.ndjson.gz")):
        if not earlier or path.name[:7] < TEST_WINDOW_START[:7]:
            yield from iter_snapshot(path)


def index_changes(
    root: Path, org: str, *, earlier: bool = False
) -> tuple[dict[tuple[str, str], set[str]], dict[tuple[str, str], str | None]]:
    """In one pass over the raw snapshots, per (project, Change-Id): every branch it has a raw
    change on, and the earliest merge of any of them (None if none merged)."""
    branches: dict[tuple[str, str], set[str]] = {}
    merged: dict[tuple[str, str], str | None] = {}
    for change in raw_changes(root, org, earlier=earlier):
        key = (change["project"], change["change_id"])
        branches.setdefault(key, set()).add(str(change.get("branch") or ""))
        when = change.get("submitted") if change.get("status") == "MERGED" else None
        merged[key] = min((t for t in (merged.get(key), when) if t), default=None)
    return branches, merged


def branches_by_change(
    root: Path, org: str, *, earlier: bool = False
) -> dict[tuple[str, str], set[str]]:
    """Every branch a (project, Change-Id) has a raw change on, from the raw snapshots.

    Refused for a GitHub organization: its rows hold no branch, and the rule's names are the Gerrit
    hosts', so every pull request would read as not a backport.
    """
    if org in GITHUB_ORGS:
        raise SystemExit(
            f"{org}: this rule reads Gerrit branches; a GitHub member's is `github_backport`"
        )
    return index_changes(root, org, earlier=earlier)[0]


def merge_up_projects(root: Path, org: str, *, earlier: bool = False) -> frozenset[str]:
    """The projects whose development branch merges a release branch up into it (Qt Creator's
    model, research log 2026-10-19): there a change lands on the release line first, so one on
    release branches alone is the original, not a pick of one."""
    found = set()
    for change in raw_changes(root, org, earlier=earlier):
        merged = MERGE_FROM.match(str(change.get("subject") or ""))
        onto = str(change.get("branch") or "")
        if (
            merged
            and not BACKPORT.match(onto)
            and BACKPORT.match(merged.group(1) or merged.group(2))
        ):
            found.add(change["project"])
    return frozenset(found)


def registered_merge_up(org: str, found: frozenset[str]) -> frozenset[str]:
    """The merge-up projects a reading uses: the registered set (`MERGE_UP`) where there is one,
    else those `merge_up_projects` found."""
    return MERGE_UP.get(org, found)


def only_backport(names: set[str], *, merge_up: bool = False) -> bool:
    """On a backport branch and on no other: the lower bound, and the registered rule. In a
    merge-up project such a change is the original, so none is."""
    return not merge_up and bool(names) and all(BACKPORT.match(name) for name in names)


def possibly_backport(names: set[str], *, merge_up: bool = False) -> bool:
    """On a backport branch, whatever else: the upper bound. In a merge-up project, on a backport
    branch and another line too, as a pick between lines is."""
    on_one = any(BACKPORT.match(name) for name in names)
    return on_one and (not merge_up or len(names) > 1)
