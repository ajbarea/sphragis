"""One corpus read as the study reads it: refined, deduplicated whole, split into time windows.

The loader meets the seal (`load.refuse_sealed`): until the organization's opens, a corpus holding
any test-window example is refused outright; once it opens, the same corpus is read with the test
window beside the earlier ones. Deduplication runs over the whole corpus, so what a fetch adds can
change what the earlier windows keep.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sphragis.corpus.load import refined_examples
from sphragis.corpus.pipeline import run_dedup, run_split
from sphragis.corpus.windows import WINDOWS


def read_split(root: Path, org: str) -> tuple[dict[str, list[dict[str, Any]]], int, dict[str, int]]:
    """Every window of `org`'s corpus, how many refined examples it holds, and what dedup removed.

    Refused when the corpus is empty, when a change straddles a boundary or falls outside every
    window, and, by the loader, when it holds test-window examples while its seal is closed.
    """
    rows = refined_examples(root, org)
    if not rows:
        raise ValueError(f"no refined examples under {Path(root) / org}; build and refine first")
    kept, removed = run_dedup(rows)
    windows, straddling, unassigned = run_split(kept, WINDOWS)
    if straddling or unassigned:
        raise ValueError(
            f"{org}: {len(straddling)} straddling and {len(unassigned)} unassigned changes"
        )
    return windows, len(rows), removed
