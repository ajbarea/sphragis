"""How a pull request landed, and which of its landed commits name an AI tool."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import github_merges as merges  # noqa: E402  # ty: ignore[import-not-found]

from sphragis.corpus.github_api import Gone  # noqa: E402

CLAUDE = "Fix x\n\nCo-Authored-By: Claude <noreply@anthropic.com>"


MERGED = "2025-09-20T00:00:00Z"


def _node(message: str, day: int) -> dict:
    return {"commit": {"message": message, "authoredDate": f"2025-09-{day:02}T00:00:00Z"}}


def _repository(pull: dict) -> dict:
    return {"defaultBranchRef": {"name": "main"}, "pullRequest": pull}


def _pull(merged: str, own: list[str], parents: int = 1, replayed: int | None = None) -> dict:
    """A pull request whose merged commit is authored at the merge, or is its `replayed` commit."""
    nodes = [_node(message, 1 + at % 15) for at, message in enumerate(own)]
    authored = MERGED if replayed is None else nodes[replayed]["commit"]["authoredDate"]
    return {
        "baseRefName": "main",
        "mergedAt": MERGED,
        "mergeCommit": {
            "message": merged,
            "authoredDate": authored,
            "parents": {"totalCount": parents},
        },
        "commits": {
            "totalCount": len(own),
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": nodes,
        },
    }


@pytest.mark.parametrize(
    ("pull", "landing", "flagged"),
    [
        # A merge commit names the pull request; the commits it merged are what landed.
        (_pull("Merge pull request #1", ["Add y", CLAUDE], parents=2), "merge", True),
        (_pull("Merge pull request #1", ["Add y", "Add z"], parents=2), "merge", False),
        # A rebase replays each commit, and its merged commit is the last.
        (_pull("Add z", [CLAUDE, "Add z"], replayed=1), "rebase", True),
        # It drops a merge of the base branch, so the last commit is not always the one it ends on.
        (_pull("Add z", [CLAUDE, "Add z", "Merge branch 'main'"], replayed=1), "rebase", True),
        # A squash lands one message: a trailer its merger dropped did not land, one it kept did.
        (_pull("Fix x (#1)", ["Add y", CLAUDE]), "squash", False),
        (_pull(CLAUDE.replace("Fix x", "Fix x (#1)"), ["Add y", "Add z"]), "squash", True),
        (_pull(CLAUDE, [CLAUDE]), "squash", True),
        # One that reuses the last commit's message is still a squash.
        (_pull("Add z", [CLAUDE, "Add z"]), "squash", False),
        ({**_pull("", [CLAUDE]), "mergeCommit": None}, "unknown", True),
        ({**_pull("", ["Add y"]), "mergeCommit": None}, "unknown", False),
        # A script's own trailer names no AI tool.
        (_pull("x\n\nGenerated-By: a/b:tools/x.sh", ["Add y"]), "squash", False),
    ],
)
def test_the_flag_reads_the_commits_that_landed(pull: dict, landing: str, flagged: bool) -> None:
    answer = merges.entry("o/r#1", _repository(pull))
    assert answer["landing"] == landing
    assert merges.ai_assisted(answer) is flagged


def test_an_answer_keeps_tools_and_never_a_message() -> None:
    pull = _pull("Fix x\n\nCo-Authored-By: Claude (Jane Doe) <jane@example.org>", ["Jane's fix"])
    answer = merges.entry("o/r#1", _repository(pull))
    assert answer["merged_commit"] == {"Co-Authored-By": ["claude"]}
    assert "Jane" not in json.dumps(answer) and "example.org" not in json.dumps(answer)


class _API:
    """Answers by number; a batch naming a withdrawn pull request fails whole, as GitHub's does."""

    def __init__(self, gone: set[int]) -> None:
        self.gone, self.asked = gone, []

    def graphql(self, query: str, variables: dict) -> dict[str, Any]:
        import re

        numbers = [int(n) for n in re.findall(r"number: (\d+)", query)]
        assert query.count("defaultBranchRef { name }") == len(numbers)
        self.asked.append(numbers)
        if self.gone & set(numbers):
            raise Gone("NOT_FOUND")
        return {f"c{i}": _repository(_pull(f"Fix {n}", ["Add y"])) for i, n in enumerate(numbers)}


def test_one_withdrawn_pull_request_costs_only_itself() -> None:
    answers = merges.ask(_API({3}), [f"o/r#{n}" for n in range(1, 6)])  # ty: ignore[invalid-argument-type]
    assert [a["change_id"] for a in answers] == [f"o/r#{n}" for n in range(1, 6)]
    assert [a["change_id"] for a in answers if a.get("gone")] == ["o/r#3"]
    assert (answers[0]["default"], answers[0]["base"]) == ("main", "main")


def test_a_change_id_that_is_not_a_pull_request_never_reaches_the_query() -> None:
    with pytest.raises(ValueError, match="not a pull request"):
        merges.batch_query(['o/r#1) { id } evil: repository(owner: "x"'])


def test_the_commits_past_the_first_page_are_read() -> None:
    """The last of 101 names the tool, and a merge commit put them all on the base branch."""
    whole = _pull("Merge pull request #1", ["Add y"] * 100 + [CLAUDE], parents=2)
    nodes = whole["commits"]["nodes"]

    class Paged:
        def graphql(self, query: str, variables: dict) -> dict[str, Any]:
            later = 'after: "at-100"' in query
            page = {"hasNextPage": not later, "endCursor": None if later else "at-100"}
            shown = nodes[100:] if later else nodes[:100]
            commits = {"totalCount": 101, "pageInfo": page, "nodes": shown}
            return {"c0": _repository({**whole, "commits": commits})}

    (answer,) = merges.ask(Paged(), ["o/r#1"])  # ty: ignore[invalid-argument-type]
    assert (answer["commits"], answer["commits_read"]) == (101, 101)
    assert merges.ai_assisted(answer) and merges.read_whole(answer)


@pytest.mark.parametrize(
    ("change", "whole"),
    [
        ({}, True),
        ({"landing": "squash", "commits": 300}, False),
        ({"commits": 300}, False),
        ({"landing": "unknown"}, False),
    ],
)
def test_an_answer_is_whole_when_every_commit_was_read(change: dict, whole: bool) -> None:
    assert (
        merges.read_whole({"landing": "merge", "commits": 5, "commits_read": 5} | change) is whole
    )


def _main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, windows: dict, api: _API) -> dict:
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setattr(merges, "read_split", lambda root, org: (windows, 0, {}))
    monkeypatch.setattr(merges, "GitHubAPI", lambda *a, **k: api)
    out = tmp_path / "out.json"
    monkeypatch.setattr(
        sys,
        "argv",
        ["github_merges", "--root", str(tmp_path), "--org", "dotnet",
         "--answers", str(tmp_path / "answers.jsonl"), "--out", str(out)],
    )  # fmt: skip
    merges.main()
    return json.loads(out.read_text())


def _rows(*numbers: int) -> list[dict]:
    return [{"change_id": f"dotnet/r#{n}", "project": "dotnet/r"} for n in numbers]


def test_the_artifact_counts_each_reading_and_spans_the_windows_it_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    windows = {"pilot": [], "train": _rows(1), "dev": _rows(2, 2, 3), "test": []}
    held = {
        "change_id": "dotnet/r#2", "base": "main", "merged_at": None, "landing": "merge",
        "merged_commit": {}, "own_commits": {"Co-Authored-By": ["claude"]},
        "commits": 1, "commits_read": 1,
    }  # fmt: skip
    (tmp_path / "answers.jsonl").write_text(json.dumps(held) + "\n")
    api = _API({3})
    report = _main(tmp_path, monkeypatch, windows, api)
    assert not any(2 in numbers for numbers in api.asked), "an answered change is not asked again"
    read = report["orgs"]["dotnet"]
    assert read["changes_ai"] == ["dotnet/r dotnet/r#2"]
    assert read["changes_read"] == ["dotnet/r#1", "dotnet/r#2"]
    dev = read["windows"]["dev"]
    assert (dev["examples"], dev["changes"], dev["changes_gone"]) == (3, 2, 1)
    assert dev["examples_ai"] == dev["examples_ai_on_any_commit"] == 2
    assert dev["examples_ai_on_the_merged_commit_alone"] == 0
    assert (report["since"], report["merged_before"]) == ("2024-10-01", "2025-11-01")
    # Read in part and naming nothing is not read; a line a kill cut short is asked for again.
    part = {**held, "change_id": "dotnet/r#1", "own_commits": {}, "commits_read": 0}
    (tmp_path / "answers.jsonl").write_text(
        "".join(json.dumps(a) + "\n" for a in (held, part)) + "{"
    )
    read = _main(tmp_path, monkeypatch, windows, api)["orgs"]["dotnet"]
    assert read["changes_read"] == ["dotnet/r#2"]
    assert read["windows"]["train"]["changes_not_read_whole"] == 1
    assert api.asked[-1] == [3]
    windows["test"] = _rows(4)
    assert _main(tmp_path, monkeypatch, windows, api)["merged_before"] == "2026-11-01"


def test_a_sealed_corpus_is_refused_before_any_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sealed(root: Path, org: str) -> None:
        raise ValueError("it is sealed")

    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setattr(merges, "read_split", sealed)
    monkeypatch.setattr(merges, "GitHubAPI", lambda *a, **k: pytest.fail("asked"))
    monkeypatch.setattr(
        sys,
        "argv",
        ["github_merges", "--root", ".", "--org", "dotnet", "--answers", "a", "--out", "b"],
    )
    with pytest.raises(SystemExit, match="sealed"):
        merges.main()
