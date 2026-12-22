"""Which GitHub branches are release lines, and which repositories merge them back."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import github_release_lines as lines  # noqa: E402  # ty: ignore[import-not-found]

from sphragis.corpus.backports import (  # noqa: E402
    GITHUB_READING,
    release_merged_back,
    release_named,
)
from sphragis.corpus.github_api import Gone  # noqa: E402


@pytest.mark.parametrize(
    "branch",
    ["release/9.0", "release/10.0-rc2", "branch-3.1", "7.0.x", "maven-3.9.x", "v2-10-stable",
     "vs17.14", "dev/1.3", "3.7-dev", "ozone-1.4", "Release-2.0", "support/1.x", "2.1", "4.20"],
)  # fmt: skip
def test_a_release_line_is_known_by_its_name(branch: str) -> None:
    assert release_named(branch)


@pytest.mark.parametrize(
    "branch",
    ["main", "master", "trunk", "dev", "net10.0", "feature/9.0", "features/runtime-async",
     "releases", "release", "dev-build", "unstable", "v6"],
)  # fmt: skip
def test_a_development_branch_is_not(branch: str) -> None:
    assert not release_named(branch)


@pytest.mark.parametrize(
    ("title", "merged"),
    [
        ("Merge branch 'release/9.0' into main", "release/9.0"),
        ("Merge remote-tracking branch 'origin/release/9.0' into HEAD", "release/9.0"),
        ("Merge pull request #7 from dotnet/merge/release/9.0-to-main", "release/9.0"),
        ("Merge release/9.0 into main", "release/9.0"),
        ("Merge branch '7.0.x' into 8.0.x", "7.0.x"),
        ("Merge pull request #7 from someone/release/9.0", None),
        ("Merge branch 'main' into feature", None),
        ("Merge branch 'feature/x'", None),
        ("Fix release/9.0 build", None),
    ],
)
def test_a_merge_back_is_read_from_the_title(title: str, merged: str | None) -> None:
    assert release_merged_back(title, "main") == merged


def test_a_merge_of_the_default_branch_itself_is_no_merge_back() -> None:
    # Grails develops on a branch named like a release.
    assert release_merged_back("Merge branch '7.0.x' into fix", "7.0.x") is None


def _ref(titles: list[str], cursor: str | None = None, default: str = "main") -> dict:
    page = {"hasNextPage": cursor is not None, "endCursor": cursor}
    nodes = [{"messageHeadline": title} for title in titles]
    return {"name": default, "target": {"history": {"pageInfo": page, "nodes": nodes}}}


class _Api:
    def __init__(self, repos: dict[str, dict[str | None, dict]]) -> None:
        self.repos, self.asked = repos, []

    def graphql(self, query: str, variables: dict) -> dict:
        self.asked.append(query)
        named = [r for r in self.repos if '"{}", name: "{}"'.format(*r.split("/")) in query]
        data = {}
        for index, repo in enumerate(sorted(named)):
            pages = self.repos[repo]
            if not pages:
                raise Gone(repo)
            after = next((c for c in pages if c and f'after: "{c}"' in query), None)
            data[f"r{index}"] = {"defaultBranchRef": pages[after]}
        return data


def test_a_history_is_read_to_its_first_merge_back_or_its_end() -> None:
    back = "Merge branch 'release/9.0'"
    api = _Api(
        {
            "o/deep": {None: _ref(["a", "b"], "p2"), "p2": _ref([back, back], "p3")},
            "o/gone": {},
            "o/never": {None: _ref(["a"], "q2"), "q2": _ref(["b"])},
        }
    )
    assert lines.ask(api, ["o/deep", "o/gone", "o/never"]) == [
        {"repo": "o/deep", "default": "main", "merged_back": {"release/9.0": 2}, "titles_read": 4},
        {"repo": "o/gone", "gone": True},
        {"repo": "o/never", "default": "main", "merged_back": {}, "titles_read": 2},
    ]


def test_the_main_line_is_the_branch_most_examples_were_merged_into() -> None:
    assert lines.busiest(["7.0.x", "7.0.x", "main"]) == "7.0.x"
    assert lines.busiest(["main", "release-2.5.x"]) is None
    # A branch the rule never asks about is not kept: it can carry a person's name.
    assert lines.busiest(["dev/jane", "dev/jane", "main"]) is None
    assert lines.busiest([]) is None


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, test: list[dict]) -> dict:
    windows = {
        "pilot": [{"change_id": "o/a#1", "project": "o/a"}],
        "train": [
            {"change_id": "o/a#2", "project": "o/a"},
            {"change_id": "o/b#1", "project": "o/b"},
        ],
        "dev": [{"change_id": "o/c#1", "project": "o/c"}],
        "test": test,
    }  # fmt: skip
    monkeypatch.setattr(lines, "read_split", lambda root, org: (windows, 0, {}))
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    api = _Api(
        {
            "o/a": {None: _ref(["Merge branch 'release/9.0'"])},
            "o/b": {None: _ref(["b"])},
            "o/c": {None: _ref(["c"])},
        }
    )
    monkeypatch.setattr(lines, "GitHubAPI", lambda token, min_interval: api)
    answers = tmp_path / "answers.jsonl"
    rows = [
        {"change_id": "o/a#1", "base": "release/9.0"},
        {"change_id": "o/a#2", "base": "main"},
        {"change_id": "o/b#1", "gone": True},
        {"change_id": "o/c#1", "base": "4.x"},
    ]
    answers.write_text("".join(json.dumps(row) + "\n" for row in rows))
    out = tmp_path / "out.json"
    argv = ["x", "--root", str(tmp_path), "--org", "dotnet", "--answers", str(answers)]
    monkeypatch.setattr(
        sys, "argv", [*argv, "--read", str(tmp_path / "read.jsonl"), "--out", str(out)]
    )
    lines.main()
    first = len(api.asked)
    lines.main()
    assert len(api.asked) == first, "a finished read asks for nothing again"
    return json.loads(out.read_text())


def test_every_held_repository_is_listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    report = _run(tmp_path, monkeypatch, [])
    assert report["merge_back"] == ["o/a"]
    assert report["reading"] == GITHUB_READING
    assert report["repositories"] == {
        "o/a": {"default": "main", "merged_back": {"release/9.0": 1}, "titles_read": 1,
                "busiest": None, "examples_on_release_names": 1},
        "o/b": {"default": "main", "merged_back": {}, "titles_read": 1,
                "busiest": None, "examples_on_release_names": 0},
        "o/c": {"default": "main", "merged_back": {}, "titles_read": 1,
                "busiest": "4.x", "examples_on_release_names": 1},
    }  # fmt: skip


def test_the_list_is_not_made_once_the_test_window_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="fixed before the test window is fetched"):
        _run(tmp_path, monkeypatch, [{"change_id": "o/a#9", "project": "o/a"}])


def test_a_read_made_under_other_patterns_is_not_resumed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The artifact would name today's patterns over yesterday's read."""
    _run(tmp_path, monkeypatch, [])
    monkeypatch.setattr(lines, "GITHUB_READING", {**GITHUB_READING, "merge_pattern": "x"})
    with pytest.raises(SystemExit, match="under other patterns or dates"):
        lines.main()


def test_the_merge_backs_are_read_before_the_test_window_alone() -> None:
    from sphragis.corpus.windows import WINDOWS

    query = lines.history_query(["o/a"])
    assert f'until: "{GITHUB_READING["merged_until"]}"' in query
    assert GITHUB_READING["merged_until"][:10] < WINDOWS["test"][0]
