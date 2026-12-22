"""Deduplication: exact, near-duplicate, repeated boilerplate, then one example per id."""

from __future__ import annotations

import hashlib
import heapq
import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

_WHITESPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Collapse whitespace; identifier style is left alone because it is the signal."""
    return _WHITESPACE.sub(" ", text).strip()


def shingles(text: str, k: int = 5) -> frozenset[str]:
    """Character k-grams of the normalized text."""
    normalized = normalize(text)
    if len(normalized) <= k:
        return frozenset({normalized}) if normalized else frozenset()
    return frozenset(normalized[i : i + k] for i in range(len(normalized) - k + 1))


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    """Jaccard similarity, defined as 0.0 when both sides are empty."""
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def boilerplate_threshold(n_documents: int, *, fraction: float, floor: int) -> int:
    """Document-frequency cutoff above which a shingle counts as boilerplate.

    Separate and public because the realized value depends on corpus size, and the Stage 1
    report has to state the number that actually ran rather than the fraction it was
    derived from.
    """
    return max(floor, math.ceil(fraction * n_documents))


def pair_text(example: Mapping[str, Any]) -> str:
    """The normalized before/after pair every duplicate comparison is made over."""
    return f"{normalize(str(example['before']))}\n{normalize(str(example['after']))}"


def first_of_near_duplicates(
    signatures: Sequence[frozenset[str]], threshold: float
) -> tuple[list[int], list[frozenset[str]]]:
    """In order, the positions of the signatures within `threshold` of none kept before them,
    and those signatures.

    The same answer as comparing each signature with every one kept, which took 100 minutes on
    Apache's thirteen months, without the comparisons that cannot reach the threshold. Two sets
    at Jaccard t share at least t of the larger, so with both written in one fixed order, rarest
    shingle first, their first common shingle lies in the first (1 - t) of each (prefix filtering:
    Chaudhuri et al., ICDE 2006; Bayardo et al., WWW 2007). Only signatures sharing one there are
    compared, by `jaccard` itself, so the filter can skip a pair but never decide one.
    """
    kept: list[int] = []
    if threshold <= 0:
        # Every pair reaches it, disjoint ones too, so only the first survives.
        return [0][: len(signatures)], list(signatures[:1])
    frequency: Counter[str] = Counter()
    for signature in signatures:
        frequency.update(signature)
    holders: defaultdict[str, list[int]] = defaultdict(list)
    for i, signature in enumerate(signatures):
        # One shingle past the bound, so a float rounded the wrong way cannot hide a pair.
        size = len(signature) - math.floor(threshold * len(signature)) + 1
        prefix = heapq.nsmallest(size, signature, key=lambda s: (frequency[s], s))
        candidates = {j for shingle in prefix for j in holders.get(shingle, ())}
        if any(jaccard(signature, signatures[j]) >= threshold for j in candidates):
            continue
        kept.append(i)
        for shingle in prefix:
            holders[shingle].append(i)
    return kept, [signatures[i] for i in kept]


def dedup(
    examples: Sequence[Mapping[str, Any]],
    *,
    threshold: float = 0.8,
    k: int = 5,
    boilerplate_document_fraction: float = 0.10,
    boilerplate_min_docs: int = 5,
    boilerplate_fraction: float = 0.5,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Remove duplicates, near-duplicates, boilerplate and repeated ids; keep the earliest.

    The boilerplate threshold is a FRACTION of the surviving corpus, not a document count.
    An absolute count silently tightens as the corpus grows: 20 documents is 11.5% document
    frequency at the pilot month's 174 examples and 0.4% at 5,000, where almost every
    common 5-gram clears it and the stage stops removing boilerplate and starts removing
    the corpus. A swept count on the pilot data confirms the cliff is close -- 20, 5 and 3
    documents remove 0, 0 and 6, and 1 removes 54 of 174.

    The floor keeps a small corpus from filtering itself: at 20 examples a 10% threshold
    would be 2 documents, which is inside the destructive band.
    """
    removed: Counter[str] = Counter(
        {"exact": 0, "near_duplicate": 0, "boilerplate": 0, "shared_change_id": 0}
    )
    ordered = sorted(examples, key=lambda e: (str(e.get("created") or ""), str(e["id"])))

    by_hash: dict[str, dict[str, Any]] = {}
    for example in ordered:
        key = hashlib.sha256(pair_text(example).encode()).hexdigest()
        if key in by_hash:
            removed["exact"] += 1
            continue
        by_hash[key] = dict(example)

    unrepeated = list(by_hash.values())
    first, signatures = first_of_near_duplicates(
        [shingles(pair_text(example), k) for example in unrepeated], threshold
    )
    kept = [unrepeated[i] for i in first]
    removed["near_duplicate"] = len(unrepeated) - len(kept)

    document_frequency: Counter[str] = Counter()
    for signature in signatures:
        document_frequency.update(signature)
    max_docs = boilerplate_threshold(
        len(kept), fraction=boilerplate_document_fraction, floor=boilerplate_min_docs
    )
    repeated = {s for s, n in document_frequency.items() if n > max_docs}

    survivors: list[dict[str, Any]] = []
    for example, signature in zip(kept, signatures, strict=True):
        share = len(signature & repeated) / len(signature) if signature else 0.0
        if share >= boilerplate_fraction:
            removed["boilerplate"] += 1
            continue
        survivors.append(example)

    # Last, one example per id. An id is built from the Change-Id, which Gerrit shares across
    # cherry-picks and re-uploads of one logical change, so two changes created weeks apart
    # can produce the same id with different content, surviving every content check above.
    # Qt carries three such pairs. The pipeline pairs arms by id, so a repeated id makes the
    # matched and mismatched arms ambiguous; to_clusters refuses it, but only after
    # evaluation, which is how job 148093 spent four GPU-hours and wrote nothing. Keeping the
    # earliest matches the rest of this stage, and a cherry-pick is not an independent
    # observation of the change it copies. Last so identical copies are still counted as exact.
    seen_ids: set[str] = set()
    unique: list[dict[str, Any]] = []
    for example in survivors:
        if example["id"] in seen_ids:
            removed["shared_change_id"] += 1
            continue
        seen_ids.add(example["id"])
        unique.append(example)
    return unique, dict(removed)
