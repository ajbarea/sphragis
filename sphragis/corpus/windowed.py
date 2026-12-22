"""One corpus read as the study reads it: refined, deduplicated whole, split into time windows.

A reader that comes through here meets the seal: until the organization's opens
(`split.seal_refusal`), a corpus holding any test-window example is refused outright; once it opens,
the same corpus is read with the test window beside the earlier ones. Deduplication runs over the
whole corpus, so what a fetch adds can change what the earlier windows keep.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sphragis.corpus.load import DERIVED, built_dir, refined_dir, refined_examples
from sphragis.corpus.pipeline import run_dedup, run_split
from sphragis.corpus.split import read_seal, seal_path, seal_refusal
from sphragis.corpus.windows import TEST_WINDOW_START, WINDOWS
from sphragis.durable import read_json_object


def sealed_corpus(root: Path, org: str) -> tuple[Path, str]:
    """The fetched corpus whose seal governs `org` under `root`.

    A corpus cut from another (a partition's halves) holds its source's examples, so it is under
    the source's seal; a `seal.json` of its own opens nothing. A corpus with built months of its own
    was fetched, whatever a derived record in it says, as the loader reads it
    (`load.stale_refinements`), and is under its own.
    """
    seen: set[tuple[Path, str]] = set()
    at = (Path(root), org)
    while not built_dir(*at).is_dir() and (record_path := refined_dir(*at) / DERIVED).is_file():
        if at in seen:
            raise ValueError(f"{org}: its derived records name each other")
        seen.add(at)
        source = (read_json_object(record_path) or {}).get("source")
        if not isinstance(source, dict) or not {"root", "org"} <= source.keys():
            raise ValueError(f"{record_path} names no source")
        at = (Path(source["root"]), str(source["org"]))
    return at


def sealed_reason(root: Path, org: str) -> str | None:
    """Why the test window of `org`'s corpus under `root` may not be read, or None once it may."""
    at = sealed_corpus(root, org)
    reason = seal_refusal(read_seal(*at))
    return None if reason is None else f"{seal_path(*at)}: {reason}"


def read_split(root: Path, org: str) -> tuple[dict[str, list[dict[str, Any]]], int, dict[str, int]]:
    """Every window of `org`'s corpus, how many refined examples it holds, and what dedup removed.

    Refused when the corpus is empty, when a change straddles a boundary or falls outside every
    window, and when it holds test-window examples while its seal is closed.
    """
    rows = refined_examples(root, org)
    if not rows:
        raise ValueError(f"no refined examples under {Path(root) / org}; build and refine first")
    # Before deduplication, which could drop a sealed example as a copy and still count it.
    if any(str(row["created"])[:10] >= TEST_WINDOW_START for row in rows) and (
        reason := sealed_reason(root, org)
    ):
        raise ValueError(f"{org}: the corpus holds test-window examples; it is sealed ({reason})")
    kept, removed = run_dedup(rows)
    windows, straddling, unassigned = run_split(kept, WINDOWS)
    if straddling or unassigned:
        raise ValueError(
            f"{org}: {len(straddling)} straddling and {len(unassigned)} unassigned changes"
        )
    return windows, len(rows), removed
