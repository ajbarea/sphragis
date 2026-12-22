"""Each held GitHub repository's main line, and whether it merges its release branches back.

The backport rule for Apache and .NET (registered decisions, "Added after registration") leaves
out an example merged into a release-named branch that is not the repository's main line, unless
the repository merges its release branches back into its default branch, where a change on the
release branch is the original. This reads both once, for every repository the frozen windows hold,
before the test window is fetched, so nothing in that window can move them.

A merge back is read from the titles of the default branch's commits of `MERGED_SINCE` to
`MERGED_UNTIL` (`backports.release_merged_back`), so a project that words its merges otherwise
reads as never merging back. A repository's read stops at its first page with one; the rest are
read whole. Titles are counted, never kept. `--read` gets a line per repository, so a stopped run
resumes; lines read under other patterns or dates are refused (`backports.GITHUB_READING`).

    GITHUB_TOKEN=$(gh auth token) uv run --no-sync --no-active \\
        python scripts/github_release_lines.py --org dotnet \\
        --root ~/ajsoftworks/sphragis-data-local/github/gerrit \\
        --answers ~/ajsoftworks/sphragis-data-local/github/merges/answers-dotnet.jsonl \\
        --read ~/ajsoftworks/sphragis-data-local/github/merges/release-lines-dotnet.jsonl \\
        --out datasets/results/github-release-lines-dotnet.json

Apache's is the same with `--org apache` and its own files, to
`--out datasets/results/github-release-lines-apache.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from sphragis.corpus.backports import (
    GITHUB_READING,
    MERGED_SINCE,
    MERGED_UNTIL,
    release_merged_back,
    release_named,
)
from sphragis.corpus.github import GITHUB_ORGS
from sphragis.corpus.github_api import GitHubAPI, Gone
from sphragis.corpus.windowed import read_split
from sphragis.durable import read_records
from sphragis.provenance import provenance_header

BATCH = 20
WINDOWS_READ = ("pilot", "train", "dev")
HISTORY = (
    f'history(first: 100, since: "{MERGED_SINCE}", until: "{MERGED_UNTIL}"%s) '
    "{ pageInfo { hasNextPage endCursor } nodes { messageHeadline } }"
)

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, required=True, help="the corpus root holding the windows")
parser.add_argument("--org", required=True, choices=sorted(GITHUB_ORGS))
parser.add_argument("--answers", type=Path, required=True, help="github_merges.py's answers")
parser.add_argument("--read", type=Path, required=True, help="one line per repository read")
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--request-interval", type=float, default=1.0)


def history_query(repos: Sequence[str], after: str | None = None) -> str:
    """One GraphQL query for each repository's default branch and a page of its commit titles."""
    page = HISTORY % (f", after: {json.dumps(after)}" if after else "")
    parts = []
    for index, repo in enumerate(repos):
        owner, name = repo.split("/")
        parts.append(
            f"r{index}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) "
            f"{{ defaultBranchRef {{ name target {{ ... on Commit {{ {page} }} }} }} }}"
        )
    return "query { " + " ".join(parts) + " }"


def read_history(api: GitHubAPI, repo: str, ref: Mapping[str, Any] | None) -> dict[str, Any]:
    """The repository's default branch and the release branches merged back into it, read page by
    page from `ref`, its first page, to the first that holds a merge back or to the end."""
    if ref is None:
        return {"repo": repo, "gone": True}
    default, titles = ref["name"], 0
    while True:
        page = ref["target"]["history"]
        found = Counter(
            name
            for node in page["nodes"]
            if (name := release_merged_back(node["messageHeadline"], default))
        )
        titles += len(page["nodes"])
        if found or not page["pageInfo"]["hasNextPage"]:
            return {
                "repo": repo,
                "default": default,
                "merged_back": dict(sorted(found.items())),
                "titles_read": titles,
            }
        ref = api.graphql(history_query([repo], after=page["pageInfo"]["endCursor"]), {})["r0"][
            "defaultBranchRef"
        ]


def ask(api: GitHubAPI, repos: Sequence[str]) -> list[dict[str, Any]]:
    """Each repository's read. One withdrawn repository fails its whole batch, so a batch that
    holds one is halved until it stands alone."""
    try:
        data = api.graphql(history_query(repos), {})
    except Gone:
        if len(repos) == 1:
            return [read_history(api, repos[0], None)]
        middle = len(repos) // 2
        return ask(api, repos[:middle]) + ask(api, repos[middle:])
    return [
        read_history(api, repo, (data.get(f"r{index}") or {}).get("defaultBranchRef"))
        for index, repo in enumerate(repos)
    ]


def under(reading: Mapping[str, str]) -> str:
    """A short digest of the patterns and dates a line was read under."""
    return hashlib.sha256(json.dumps(reading, sort_keys=True).encode()).hexdigest()[:12]


def busiest(bases: Iterable[str]) -> str | None:
    """The one branch most of the examples were merged into, where it is named for a release: no
    other matters to the rule, and a topic branch can carry a person's name. None on a tie."""
    top = Counter(bases).most_common(2)
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return None
    return top[0][0] if release_named(top[0][0]) else None


def main() -> None:
    args = parser.parse_args()
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit("set GITHUB_TOKEN (e.g. GITHUB_TOKEN=$(gh auth token))")
    try:
        windows, _, _ = read_split(args.root, args.org)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    if windows["test"]:
        raise SystemExit(f"{args.org}: fixed before the test window is fetched, which is held")
    answers = {a["change_id"]: a for a in read_records(args.answers)}
    bases: dict[str, list[str]] = defaultdict(list)
    missing = {r["change_id"] for name in WINDOWS_READ for r in windows[name]} - answers.keys()
    if missing:
        raise SystemExit(f"{args.answers} lacks {len(missing)} changes; run github_merges.py")
    for name in WINDOWS_READ:
        for row in windows[name]:
            answer = answers[row["change_id"]]
            if not answer.get("gone"):
                bases[row["project"]].append(answer["base"])
    held = {row["project"] for name in WINDOWS_READ for row in windows[name]}
    args.read.parent.mkdir(parents=True, exist_ok=True)
    reading = under(GITHUB_READING)
    read = read_records(args.read) if args.read.is_file() else []
    if any(line.get("reading") != reading for line in read):
        raise SystemExit(f"{args.read} was read under other patterns or dates: give a new --read")
    done = {line["repo"] for line in read}
    wanted = sorted(held - done)
    api = GitHubAPI(token, min_interval=args.request_interval)
    with args.read.open("a") as out:
        for start in range(0, len(wanted), BATCH):
            for line in ask(api, wanted[start : start + BATCH]):
                out.write(json.dumps({**line, "reading": reading}) + "\n")
                out.flush()
            print(f"{args.org}: {min(start + BATCH, len(wanted))}/{len(wanted)}", flush=True)
    lines = {line["repo"]: line for line in read_records(args.read) if line["repo"] in held}
    report = {
        "org": args.org,
        "reading": GITHUB_READING,
        "merge_back": sorted(repo for repo, line in lines.items() if line.get("merged_back")),
        "repositories": {
            repo: {
                **{
                    key: value
                    for key, value in lines[repo].items()
                    if key not in ("repo", "reading")
                },
                "busiest": busiest(bases[repo]),
                "examples_on_release_names": sum(map(release_named, bases[repo])),
            }
            for repo in sorted(lines)
        },
        "provenance": provenance_header(),
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    gone = sum(bool(line.get("gone")) for line in lines.values())
    print(f"{args.org}: {len(lines)} repositories, {gone} gone; merge back: {report['merge_back']}")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
