"""The held-out examples too long for the model, left out of every measure and counted.

The scoring step reads an example's prompt and target in one forward pass, and the model reads
`SCORING_MAX_LENGTH` tokens. An example that is longer is left out by the scoring step, by a
decoding run before it decodes, and by the readers, in both arms and in both windows (registered
decisions, "Added after registration", 2026-12-25). `split` decides it for all of them, on the
tokens `build_supervised` would score.

A run made since records what it left out (`KEY`): ids and lengths, never text. A run decoded
earlier holds no record. `scripts/long_examples.py` lists an organization's window once, and a
reader takes that listing from beside the run. A run with neither is unknown, which is not none.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from sphragis.corpus.redact import redact_text
from sphragis.experiment.likelihood import SCORING_MAX_LENGTH
from sphragis.experiment.runner import build_prompt
from sphragis.experiment.training import fits, token_ids

#: The field a run and a reader's report record it under.
KEY = "left_out_for_length"
#: A `LeftOut.source` read from the runs themselves.
RECORDED = "the runs' own records"

Example = Mapping[str, Any]


class LeftOut(NamedTuple):
    """What a run leaves out: each example's id and two lengths, and where that was read."""

    examples: tuple[Example, ...]
    source: str

    @property
    def ids(self) -> frozenset[str]:
        return frozenset(redact_text(e["id"]) for e in self.examples)


def scorable(prompt_tokens: int, target_tokens: int) -> bool:
    """Whether the model can read an example of these lengths whole."""
    return fits(prompt_tokens, target_tokens, SCORING_MAX_LENGTH)


def split(
    tokenizer: Any, rows: Sequence[Mapping[str, Any]]
) -> tuple[list[Mapping[str, Any]], list[dict[str, Any]]]:
    """The rows the model can read, and the id, as published, and lengths of each it cannot."""
    kept, left = [], []
    for row in rows:
        prompt, target = (len(t) for t in token_ids(tokenizer, row, prompt_builder=build_prompt))
        if scorable(prompt, target):
            kept.append(row)
        else:
            name = redact_text(row["id"])
            left.append({"id": name, "prompt_tokens": prompt, "target_tokens": target})
    return kept, sorted(left, key=lambda e: e["id"])


def record(by_half: Mapping[str, Sequence[Example]]) -> dict[str, Any]:
    """What a run writes under `KEY`."""
    return {
        "max_tokens": SCORING_MAX_LENGTH,
        "by_half": {half: [dict(e) for e in left] for half, left in by_half.items()},
    }


def _checked(entries: Any, max_tokens: Any, *, where: str) -> tuple[Example, ...]:
    """`entries` as examples left out under this limit, refused if any of them is not one."""
    if max_tokens != SCORING_MAX_LENGTH:
        raise ValueError(f"{where}: cut at {max_tokens} tokens, not {SCORING_MAX_LENGTH}")
    if not isinstance(entries, list):
        raise ValueError(f"{where}: lists no examples left out for length")
    for entry in entries:
        lengths = [entry.get(k) for k in ("prompt_tokens", "target_tokens")]
        if not all(type(n) is int and n >= 0 for n in lengths) or not entry.get("id"):
            raise ValueError(f"{where}: an example left out for length without id or lengths")
        if scorable(*lengths):
            raise ValueError(f"{where}: {entry['id']} fits and is left out for length")
    if len({redact_text(e["id"]) for e in entries}) != len(entries):
        raise ValueError(f"{where}: an example left out for length twice")
    return tuple(entries)


def _scored(run: Mapping[str, Any]) -> set[str]:
    raw = {row["id"] for rows in run["results"].values() for row in rows}
    return {redact_text(i) for i in raw}


def recorded(run: Mapping[str, Any], *, where: str) -> LeftOut | None:
    """What `run` records leaving out, None if it records nothing on it."""
    if KEY not in run:
        return None
    own = run[KEY]
    if set(own["by_half"]) != set(run["corpora"]):
        raise ValueError(f"{where}: what it left out for length is not by its halves")
    entries = [e for left in own["by_half"].values() for e in left]
    found = LeftOut(_checked(entries, own["max_tokens"], where=where), RECORDED)
    if held := found.ids & _scored(run):
        raise ValueError(f"{where}: still scores {sorted(held)}, which it left out for length")
    return found


def of_run(run: Mapping[str, Any], path: Path, *, org: str) -> LeftOut | None:
    """What a stored run leaves out: its own record, else the examples it scored that the window's
    committed listing beside it names. None is unknown: no listing, or one of another corpus. A
    record is refused when the run still scores an example the listing names."""
    # `neutral` reads `cells`, which reads a report's record here.
    from sphragis.experiment.neutral import source_windows

    own = recorded(run, where=str(path))
    windows = {source_windows(c["source"]).split(" -> ")[-1] for c in run["corpora"].values()}
    if len(windows) != 1:
        return own
    window = windows.pop()
    beside = path.parent / f"long-examples-{org}-{window}.json"
    if not beside.is_file():
        return own
    listing = json.loads(beside.read_text())
    if (listing.get("org"), listing.get("window")) != (org, window):
        raise ValueError(f"{beside} lists {listing.get('org')}'s {listing.get('window')} window")
    listed = _checked(listing.get("examples"), listing.get("max_tokens"), where=str(beside))
    scored = _scored(run)
    if own is not None:
        if held := sorted({redact_text(e["id"]) for e in listed} & scored):
            raise ValueError(f"{path}: still scores {held}, too long for the model ({beside.name})")
        return own
    if not scored <= set(listing["universe"]):
        return None
    return LeftOut(tuple(e for e in listed if redact_text(e["id"]) in scored), beside.name)


def of_verdict(run: Mapping[str, Any], path: Path, *, org: str) -> LeftOut | None:
    """`of_run` for a run read by its stored verdict (check 5), refused if that verdict counts an
    example too long for the model: a reader cannot take it out of an interval already drawn."""
    left = of_run(run, path, org=org)
    if left is not None and left.source != RECORDED and left.examples:
        raise ValueError(
            f"{path}: its stored verdict counts {_named(left.examples)}, too long for the model; "
            "read the run as likelihood_score.py scores it"
        )
    return left


def without(
    results: Mapping[str, Sequence[Mapping[str, Any]]], left: LeftOut
) -> dict[str, list[Mapping[str, Any]]]:
    """Every arm of a run without what it leaves out."""
    if not (ids := left.ids):
        return {arm: list(rows) for arm, rows in results.items()}
    return {
        arm: [row for row in rows if redact_text(row["id"]) not in ids]
        for arm, rows in results.items()
    }


def _named(examples: Sequence[Example]) -> str:
    named = [f"{e['id']} ({_tokens(e)})" for e in sorted(examples, key=lambda e: e["id"])]
    return ", ".join(named) or "none"


def _tokens(example: Example) -> str:
    prompt, target = example["prompt_tokens"], example["target_tokens"]
    return f"{prompt} + {target} = {prompt + target} tokens"


def agreed(per_run: Mapping[str, LeftOut | None]) -> LeftOut | None:
    """The one set of examples every run of a cell leaves out, None if no run says. Runs that
    leave out different examples are not read together: `partitions.on_common_examples` would cut
    the difference and count it among the examples missing from some run."""
    silent = [name for name, left in per_run.items() if left is None]
    if len(silent) == len(per_run):
        return None
    if silent:
        raise ValueError(f"{', '.join(silent)}: what was left out for length is unknown")
    sets: dict[str, list[str]] = {}
    found = {name: left for name, left in per_run.items() if left is not None}
    for name, left in found.items():
        sets.setdefault(_named(left.examples), []).append(name)
    if len(sets) > 1:
        what = "; ".join(f"{named} in {', '.join(names)}" for named, names in sets.items())
        raise ValueError(f"one cell's runs left out different examples for length: {what}")
    sources = sorted({left.source for left in found.values()})
    return LeftOut(next(iter(found.values())).examples, ", ".join(sources))


def report(left: LeftOut | None) -> dict[str, Any]:
    """What a reader's report writes under `KEY`: the count for its organization and window, or
    that it is unknown, which `require_report` refuses."""
    if left is None:
        return {"max_tokens": SCORING_MAX_LENGTH, "count": "unknown"}
    return {
        "max_tokens": SCORING_MAX_LENGTH,
        "count": len(left.examples),
        "examples": [dict(e) for e in left.examples],
        "read_from": left.source,
    }


def require_report(found: Any) -> dict[str, Any]:
    """A report's record, refused unless it states a count and the examples behind it."""
    if not isinstance(found, Mapping):
        raise ValueError("no count of the examples left out for length")
    entries = _checked(found.get("examples"), found.get("max_tokens"), where="left out for length")
    if found.get("count") != len(entries):
        raise ValueError(f"left out for length: counts {found.get('count')} of {len(entries)}")
    return dict(found)


def said_of(left: Sequence[Example]) -> str:
    """The line a job prints for a half's window, and a reader's for its runs."""
    return f"left out for length: {len(left)}" + (f", {_named(left)}" if left else "")


def said(left: LeftOut | None) -> str:
    """The line a reader prints before it reads a score."""
    if left is None:
        return "left out for length: unknown, no run records it"
    return f"{said_of(left.examples)} (from {left.source})"
