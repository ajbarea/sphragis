"""Reviewer overlap between an evaluated half's dev window and its sibling's training data."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("overlap", ROOT / "scripts" / "reviewer_overlap.py")
assert _spec is not None and _spec.loader is not None
script = importlib.util.module_from_spec(_spec)
sys.argv = ["reviewer_overlap"]
_spec.loader.exec_module(script)


def _row(project: str, change: str) -> dict:
    return {"project": project, "change_id": change}


def test_reviewers_are_pseudonyms_never_raw_keys_or_reason_text() -> None:
    change = {
        "owner": {"_account_id": "own"},
        "attention_set": {
            "12345": {"account": {"_account_id": "r1"}, "reason": "<GERRIT_ACCOUNT_9>"}
        },
        "removed_from_attention_set": {
            "2": {"account": {"_account_id": "own"}},
            "3": {"account": {"_account_id": "r2"}},
        },
    }
    assert script.change_reviewers(change) == {"r1", "r2"}


def test_exposure_shared_reviewers_and_skips_in_both_directions() -> None:
    side = {"a": 0, "b": 1}
    reviewers = {
        ("b", "T1"): {"r1", "r2"},
        ("b", "T2"): {"r9"},
        ("a", "T3"): {"r5"},
        ("a", "D1"): {"r1", "r2"},
        ("a", "D2"): set(),
        ("b", "D4"): {"r5", "r7"},
    }
    train = [_row("b", "T1"), _row("b", "T2"), _row("b", "T2"), _row("a", "T3")]
    dev = [_row("a", "D1"), _row("a", "D2"), _row("z", "D3"), _row("b", "D4")]
    out = script.overlap(train, dev, side, reviewers)
    assert out["dev_examples_in_halves"] == 3 and out["dev_examples_without_a_half"] == 1
    assert out["dev_examples_with_reviewers"] == 2
    assert out["dev_examples_sharing_a_sibling_reviewer"] == 2
    assert out["dev_examples_sharing_two_sibling_reviewers"] == 1, "D4 shares only r5"
    assert out["exposure_quantiles"]["0.1"] == 1 / 3 and out["exposure_quantiles"]["0.9"] == 1.0
    assert out["reviewers_per_half"] == [1, 3] and out["reviewers_in_both_halves"] == 0


def test_training_rows_read_once_give_what_a_list_gives() -> None:
    """The windows can arrive as a generator, which the counts over changes read a second time."""
    side = {"a": 0, "b": 1}
    reviewers = {("b", "T1"): {"r1"}, ("a", "T2"): {"r2"}, ("a", "D1"): {"r1"}}
    train = [_row("b", "T1"), _row("a", "T2")]
    dev = [_row("a", "D1")]
    listed = script.overlap(train, dev, side, reviewers)
    assert script.overlap(iter(train), iter(dev), side, reviewers) == listed
    assert listed["concentration"]["training_changes"] is not None


def test_an_empty_sibling_half_has_no_exposure() -> None:
    out = script.overlap([], [_row("a", "D1")], {"a": 0}, {("a", "D1"): {"r1"}})
    assert out["dev_examples_sharing_a_sibling_reviewer"] == 0
    assert out["exposure_quantiles"] == {str(q): 0.0 for q in script.QUANTILES}


def test_quantiles_are_nearest_rank() -> None:
    assert script.quantiles([4.0, 1.0, 3.0, 2.0])["0.5"] == 3.0
    assert script.quantiles([]) == {}


def test_gini_is_zero_when_equal_and_rises_as_one_reviewer_holds_more() -> None:
    assert script.gini([3, 3, 3]) == pytest.approx(0.0)
    assert script.gini([0, 0, 0, 12]) == pytest.approx(0.75)
    assert script.gini([1, 2, 3, 4]) == pytest.approx(0.25)
    with pytest.raises(ValueError, match="positive count"):
        script.gini([0, 0])


def test_concentration_credits_every_reviewer_of_an_item() -> None:
    credited = [{"a", "b"}, {"a"}, {"a"}, {"c"}]
    report = script.concentration(credited)
    assert report is not None and report["reviewers"] == 3
    assert report["top_tenth_reviewers"] == 1 and report["top_tenth_share"] == pytest.approx(3 / 5)
    assert report["gini"] == pytest.approx(script.gini([3, 1, 1]))


def test_concentration_without_any_reviewer_is_none() -> None:
    assert script.concentration([set(), set()]) is None


def test_a_reviewer_the_test_fetch_lists_joins_no_earlier_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sphragis.corpus.storage import write_snapshot

    def change(name: str, reviewer: str) -> dict:
        people = {"1": {"account": {"_account_id": reviewer}}}
        return {"project": name, "change_id": name, "owner": {}, "attention_set": people}

    write_snapshot(tmp_path, "o", "2025-09", [change("p", "r1"), change("q", "r2")], record={})
    write_snapshot(tmp_path, "o", "2025-12", [change("q", "r1")], record={})
    train, dev = _row("p", "p") | {"created": "2025-01-10"}, _row("q", "q")
    other = _row("q", "t") | {"created": "2025-01-10"}
    monkeypatch.setattr(script, "earlier_examples", lambda root, org: [train, other])
    monkeypatch.setattr(script, "read_split", lambda *a: ({"train": [train], "dev": [dev]}, 2, {}))
    monkeypatch.setattr(sys, "argv", ["x", "--root", f"o={tmp_path}", "--out", str(tmp_path / "r")])
    script.main()
    read = json.loads((tmp_path / "r").read_text())["orgs"]["o"]
    assert read["dev_examples_with_reviewers"] == 1
    assert read["dev_examples_sharing_a_sibling_reviewer"] == 0
