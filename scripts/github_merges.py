"""How each held GitHub pull request was merged, and which merged commits name an AI tool.

The registered sensitivities read a change's branch and its merged commit's message
(`sensitivity_ids.py`), which a Gerrit snapshot row carries or a Gerrit search answers. A GitHub
row carries neither, and a new field in `github.py` would make every frozen month stale, so they
are asked for here, by number, for the pull requests the corpus's windows hold and no others. The
corpus is read under its seal (`windowed.read_split`), so no sealed pull request is asked for.

A Gerrit change lands as one commit, whose message is what the AI flag reads. A pull request's flag
reads the messages of the commits that carried its change onto the base branch, however it was
merged (`landing`): the one commit of a squash, and the pull request's own commits when a merge
commit or a rebase put them there. The merge commit's own message names the pull request alone.
The merged commit's message read by itself, and any commit of the pull request, are counted beside.

A message is read for its trailers (`ai_trailers.trailer_kinds`) and dropped, since one can name a
person: what is kept is the kind of each trailer and the tool it names. `--answers` gets a line per
pull request as each batch is answered, so a stopped run resumes; `--out` gets the artifact
`sensitivity_ids.py` reads as it reads `ai_trailers.py`'s.

    GITHUB_TOKEN=$(gh auth token) uv run --no-sync --no-active python scripts/github_merges.py \\
        --root ~/ajsoftworks/sphragis-data-local/github/gerrit --org dotnet \\
        --answers ~/ajsoftworks/sphragis-data-local/github/merges/answers-dotnet.jsonl \\
        --out datasets/results/ai-trailers-dotnet.json

Apache's is the same with `--org apache` and its own answers file, to
`--out datasets/results/ai-trailers-apache.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ai_trailers import AI_TOOL_VALUE, SINCE, trailer_kinds

from sphragis.corpus.github import GITHUB_ORGS
from sphragis.corpus.github_api import GitHubAPI, Gone
from sphragis.corpus.windowed import read_split
from sphragis.corpus.windows import WINDOWS
from sphragis.durable import read_records
from sphragis.provenance import provenance_header

BATCH = 25
#: Commits a page, GitHub's most; the rest of a longer pull request is asked for by `whole`.
COMMITS = 100
_CHANGE = re.compile(r"([\w.-]+)/([\w.-]+)#(\d+)")
_FIELDS = """baseRefName mergedAt
      mergeCommit { message authoredDate parents(first: 2) { totalCount } }
      commits(%s) { totalCount pageInfo { hasNextPage endCursor }
        nodes { commit { message authoredDate } } }"""

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, required=True, help="the corpus root holding the changes")
parser.add_argument("--org", required=True, choices=sorted(GITHUB_ORGS))
parser.add_argument("--answers", type=Path, required=True, help="one line per pull request")
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--request-interval", type=float, default=1.0)


def batch_query(changes: Sequence[str], after: str | None = None) -> str:
    """One GraphQL query for the named pull requests, each under its position's alias; their
    commits from the first, or past the cursor `after`."""
    page = f"first: {COMMITS}" + (f", after: {json.dumps(after)}" if after else "")
    parts = []
    for index, change in enumerate(changes):
        match = _CHANGE.fullmatch(change)
        if match is None:
            raise ValueError(f"not a pull request's change id: {change!r}")
        owner, name, number = match.groups()
        parts.append(
            f"c{index}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) "
            "{ defaultBranchRef { name } "
            f"pullRequest(number: {number}) {{ {_FIELDS % page} }} }}"
        )
    return "query { " + " ".join(parts) + " }"


def trailers(messages: Iterable[str]) -> dict[str, list[str]]:
    """The AI trailers across `messages`, by kind, each with the tools it names; a scripted
    `Generated-By` (`tool`) keeps its kind alone, since its value is a path."""
    found: dict[str, set[str]] = {}
    for message in messages:
        for kind, values in trailer_kinds(message).items():
            tools = found.setdefault(kind, set())
            if kind != "tool":
                tools.update(
                    match.group(0).lower() for v in values if (match := AI_TOOL_VALUE.search(v))
                )
    return {kind: sorted(tools) for kind, tools in sorted(found.items())}


def landing(pull: Mapping[str, Any]) -> str:
    """How the pull request's change reached its base branch: `merge` (a merge commit over its own
    commits), `rebase` (its own commits replayed), `squash` (one new commit), or `unknown` when
    GitHub names no merged commit.

    A replayed commit keeps its author date and a squash is authored when it is merged. That is
    observed, not documented: it agreed with the base branch's history on 210 of the 211 held pull
    requests of several commits it was checked on, and the last was undecided (research log,
    2026-12-22)."""
    merged = pull.get("mergeCommit")
    if not merged:
        return "unknown"
    if merged["parents"]["totalCount"] > 1:
        return "merge"
    own = {node["commit"]["authoredDate"] for node in pull["commits"]["nodes"]}
    return "rebase" if merged["authoredDate"] in own else "squash"


def entry(change: str, repository: Mapping[str, Any] | None) -> dict[str, Any]:
    """What is kept of one pull request; `gone` when GitHub no longer serves it. The repository's
    default branch, as it stands when asked, is what the backport rule reads for a repository no
    frozen window holds (`backports.github_backport`)."""
    pull = (repository or {}).get("pullRequest")
    if not repository or not pull:
        return {"change_id": change, "gone": True}
    commits = pull["commits"]
    return {
        "change_id": change,
        "default": (repository.get("defaultBranchRef") or {}).get("name"),
        "base": pull["baseRefName"],
        "merged_at": pull["mergedAt"],
        "landing": landing(pull),
        "merged_commit": trailers([(pull.get("mergeCommit") or {}).get("message") or ""]),
        "own_commits": trailers(node["commit"]["message"] for node in commits["nodes"]),
        "commits": commits["totalCount"],
        "commits_read": len(commits["nodes"]),
    }


def whole(api: GitHubAPI, change: str, pull: dict[str, Any]) -> dict[str, Any]:
    """`pull` with the commits past its first page, asked for page by page. GitHub lists 250 of a
    pull request's commits at most, so `commits_read` can still fall short (`read_whole`)."""
    commits = pull["commits"]
    while commits["pageInfo"]["hasNextPage"]:
        data = api.graphql(batch_query([change], after=commits["pageInfo"]["endCursor"]), {})
        page = data["c0"]["pullRequest"]["commits"]
        commits = {**page, "nodes": [*commits["nodes"], *page["nodes"]]}
    return {**pull, "commits": commits}


def ask(api: GitHubAPI, changes: Sequence[str]) -> list[dict[str, Any]]:
    """Each change's entry. One withdrawn pull request fails its whole batch, so a batch that
    names one is halved until it stands alone."""
    try:
        data = api.graphql(batch_query(changes), {})
    except Gone:
        if len(changes) == 1:
            return [entry(changes[0], None)]
        middle = len(changes) // 2
        return ask(api, changes[:middle]) + ask(api, changes[middle:])
    answers = []
    for index, change in enumerate(changes):
        repository = data.get(f"c{index}") or {}
        if pull := repository.get("pullRequest"):
            repository = {**repository, "pullRequest": whole(api, change, pull)}
        answers.append(entry(change, repository))
    return answers


def names_a_tool(kinds: Iterable[str]) -> bool:
    """Whether any trailer names an AI tool, a scripted `Generated-By` (`tool`) aside."""
    return any(kind != "tool" for kind in kinds)


def landed(answer: Mapping[str, Any]) -> list[Mapping[str, list[str]]]:
    """The trailers of the commits that carried the change onto its base branch: the merged
    commit's, and the pull request's own where those are what landed (`landing`)."""
    own = [] if answer["landing"] == "squash" else [answer["own_commits"]]
    return [answer["merged_commit"], *own]


def ai_assisted(answer: Mapping[str, Any]) -> bool:
    """Whether a commit that carried the change onto its base branch names an AI tool."""
    return any(names_a_tool(kinds) for kinds in landed(answer))


def read_whole(answer: Mapping[str, Any]) -> bool:
    """Whether every commit that may have landed was read. An answer that is not is flagged by
    what it names, and never counted as naming nothing. A squash is one only when all its commits
    were read: the commit whose author date would make it a rebase may be past the last listed."""
    return answer["landing"] != "unknown" and answer["commits_read"] >= answer["commits"]


def tally(
    rows: Iterable[Mapping[str, Any]], answers: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """A window's examples and changes, and how many each reading of the trailers flags."""
    rows = list(rows)
    read = {c: answers[c] for c in {r["change_id"] for r in rows} if not answers[c].get("gone")}
    flags = {
        "ai": {c for c, a in read.items() if ai_assisted(a)},
        "ai_on_the_merged_commit_alone": {
            c for c, a in read.items() if names_a_tool(a["merged_commit"])
        },
        "ai_on_any_commit": {
            c for c, a in read.items() if names_a_tool([*a["merged_commit"], *a["own_commits"]])
        },
    }
    out = {
        "examples": len(rows),
        "changes": len({r["change_id"] for r in rows}),
        "changes_gone": len({r["change_id"] for r in rows}) - len(read),
        "changes_by_landing": dict(sorted(Counter(a["landing"] for a in read.values()).items())),
        "changes_not_read_whole": sum(not read_whole(a) for a in read.values()),
    }
    for name, flagged in flags.items():
        out[f"examples_{name}"] = sum(r["change_id"] in flagged for r in rows)
        out[f"changes_{name}"] = len(flagged)
    return out


def main() -> None:
    args = parser.parse_args()
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit("set GITHUB_TOKEN (e.g. GITHUB_TOKEN=$(gh auth token))")
    try:
        windows, _, _ = read_split(args.root, args.org)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    changes = {row["change_id"]: row["project"] for rows in windows.values() for row in rows}
    args.answers.parent.mkdir(parents=True, exist_ok=True)
    held = read_records(args.answers) if args.answers.is_file() else []
    wanted = sorted(changes.keys() - {answer["change_id"] for answer in held})
    api = GitHubAPI(token, min_interval=args.request_interval)
    with args.answers.open("a") as out:
        for start in range(0, len(wanted), BATCH):
            for line in ask(api, wanted[start : start + BATCH]):
                out.write(json.dumps(line) + "\n")
            out.flush()
            print(f"{args.org}: {min(start + BATCH, len(wanted))}/{len(wanted)}", flush=True)
    held = read_records(args.answers)
    answers = {answer["change_id"]: answer for answer in held if answer["change_id"] in changes}
    read = {change: a for change, a in answers.items() if not a.get("gone")}
    through = "test" if windows["test"] else "dev"
    # A change once per tool any of its landed commits names.
    tools = Counter(
        tool
        for answer in read.values()
        for tool in {t for kinds in landed(answer) for named in kinds.values() for t in named}
    )
    report = {
        "since": SINCE,
        # The windows are read by creation and every change they hold is asked for, so the reading
        # spans them whole, whenever each change merged.
        "merged_before": WINDOWS[through][1],
        "orgs": {
            args.org: {
                "changes_ai": sorted(
                    f"{changes[c]} {c}" for c, a in read.items() if ai_assisted(a)
                ),
                "changes_read": sorted(
                    c for c, a in read.items() if read_whole(a) or ai_assisted(a)
                ),
                "tools": dict(tools.most_common()),
                "windows": {name: tally(rows, answers) for name, rows in windows.items() if rows},
            }
        },
        "provenance": provenance_header(),
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    for name, counts in report["orgs"][args.org]["windows"].items():
        print(name, counts)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
