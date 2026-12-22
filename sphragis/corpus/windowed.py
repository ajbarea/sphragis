"""One corpus read as the study reads it: refined, deduplicated whole, split into time windows.

The loader meets the seal (`load.refuse_sealed`): until the organization's opens, a corpus holding
any test-window example is refused outright; once it opens, the same corpus is read with the test
window beside the earlier ones, which stay as they were frozen (`frozen.read_kept`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sphragis.corpus.frozen import read_kept
from sphragis.corpus.pipeline import run_split
from sphragis.corpus.windows import WINDOWS


def read_split(root: Path, org: str) -> tuple[dict[str, list[dict[str, Any]]], int, dict[str, int]]:
    """Every window of `org`'s corpus, how many refined examples it holds, and what dedup removed.

    Refused when the corpus is empty, when a change straddles a boundary or falls outside every
    window, and, by the loader, when it holds test-window examples while its seal is closed.
    """
    held = read_kept(root, org)
    if not held.months:
        raise ValueError(f"no refined examples under {Path(root) / org}; build and refine first")
    windows, straddling, unassigned = run_split(held.rows, WINDOWS)
    if straddling or unassigned:
        raise ValueError(
            f"{org}: {len(straddling)} straddling and {len(unassigned)} unassigned changes"
        )
    return windows, len(held.months), held.removed
