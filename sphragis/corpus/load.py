"""Reading an organization's corpus: the one place every stage and analysis gets examples from.

A built month (`examples/`) is what the build fetched and filtered; a refined month (`refined/`)
is that month under the data audit's label rules (`sphragis.corpus.refine`). Everything that
measures or trains reads refined examples, and refuses a corpus whose refinement is missing or
no longer matches what it was made from: each built month records the build rules it was built
under, each refined month the built month, raw snapshots and label rules it was made from and
its own content hash, and a month is read only while all of them still match. `built_examples`
exists for the few analyses whose subject is what the rules removed.

Corpora cut from refined months (a placebo's halves, a project's or a client's examples) record
their sources the same way, and are refused once a source has moved or gone stale.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from sphragis.corpus.rules import BUILD_RULES, FETCH_RULES, GITHUB_RULES, RULES_VERSION
from sphragis.corpus.split import read_seal, seal_path, seal_refusal
from sphragis.corpus.storage import read_snapshot_record, refused_snapshot
from sphragis.corpus.windows import TEST_WINDOW_START
from sphragis.durable import read_json_object, write_atomic, write_json_atomic

DERIVED = "derived.json"


def built_dir(root: Path, org: str) -> Path:
    return Path(root) / org / "examples"


def refined_dir(root: Path, org: str) -> Path:
    return Path(root) / org / "refined"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def raw_digest(root: Path, org: str) -> str:
    """One digest over every raw snapshot of an organization: the kinds refine reads."""
    digest = hashlib.sha256()
    for path in sorted((Path(root) / org / "raw").glob("*.ndjson.gz")):
        digest.update(path.name.encode() + b"\0" + sha256(path).encode())
    return digest.hexdigest()


def build_record(built: Path) -> Path:
    """Where the build writes what a month was built from and under which rules."""
    return built.with_name(built.name.removesuffix(".jsonl") + ".source.json")


def write_build_record(
    built: Path,
    snapshot_sha256: str | None,
    *,
    complete: bool,
    fewer_requests: bool = False,
    read_cap: int | None = None,
) -> None:
    """What a month was built from and under which build rules; `complete` once it has landed.

    A month built with `--fewer-requests`, or under `--read-cap`, says so.
    """
    record = {"snapshot_sha256": snapshot_sha256, "build_rules": BUILD_RULES, "complete": complete}
    if fewer_requests:
        record["fewer_requests"] = True
    if read_cap is not None:
        record["read_cap"] = read_cap
    write_json_atomic(build_record(built), record)


def source_record(root: Path, org: str, month_file: str) -> Path:
    return refined_dir(root, org) / month_file.replace(".jsonl", ".source.json")


def write_source_record(root: Path, org: str, built: Path, refined: Path) -> None:
    write_json_atomic(
        source_record(root, org, built.name),
        {
            "examples_sha256": sha256(built),
            "refined_sha256": sha256(refined),
            "raw_digest": raw_digest(root, org),
            "rules": RULES_VERSION,
        },
    )


def _months(root: Path, org: str) -> dict[str, str]:
    return {p.name: sha256(p) for p in sorted(refined_dir(root, org).glob("*.jsonl"))}


def _source(root: Path, org: str) -> dict[str, Any]:
    """What a derived corpus records of one source: where it is and what its months were."""
    return {"root": str(Path(root).resolve()), "org": org, "months": _months(root, org)}


Seen = frozenset[tuple[str, str]]


def _stale_source(source: Mapping[str, Any], seen: Seen) -> str | None:
    """Why a recorded source no longer backs what was cut from it, or None.

    A derived corpus copied to a machine that does not hold its source's root (a cluster) is
    checked against its own record alone. Where the root exists, the source must too, must be
    current, and must not have moved.
    """
    root, org = Path(source["root"]), source["org"]
    if not root.is_dir():
        return None
    if not refined_dir(root, org).is_dir():
        return f"its source {org} is gone from {root}"
    if stale_refinements(root, org, _seen=seen):
        return f"its source {org} is itself stale"
    if _months(root, org) != source.get("months"):
        return f"its source {org} was re-refined since it was cut"
    return None


def mark_derived(root: Path, org: str, *, source_root: Path, source_org: str) -> None:
    """Record that a corpus was cut from another's refined months, as a placebo's halves are.

    The record holds this corpus's own month hashes and its source's, so an edit to either, or a
    re-refinement of the source, makes it stale.
    """
    if (Path(root).resolve(), org) == (Path(source_root).resolve(), source_org):
        raise ValueError(f"{org} cannot be derived from itself")
    out = refined_dir(root, org)
    out.mkdir(parents=True, exist_ok=True)
    write_json_atomic(
        out / DERIVED,
        {
            "rules": RULES_VERSION,
            "months": _months(root, org),
            "source": _source(source_root, source_org),
        },
    )


def _stale_derived(root: Path, org: str, seen: Seen) -> list[str]:
    record_path = refined_dir(root, org) / DERIVED
    if not record_path.exists():
        return [f"{org}: no built months and no derived record"]
    record = read_json_object(record_path)
    if record is None:
        return [f"{org}: unreadable derived record"]
    if record.get("rules") != RULES_VERSION:
        return [f"{org}: derived under other rules"]
    months = _months(root, org)
    if not months:
        return [f"{org}: derived record but no months"]
    if months != record.get("months"):
        return [f"{org}: derived months differ from their record"]
    if "source" not in record:
        return [f"{org}: derived record names no source"]
    reason = _stale_source(record["source"], seen)
    return [f"{org}: {reason}"] if reason else []


def _stale_build(built: Path) -> str | None:
    record_path = build_record(built)
    if not record_path.is_file():
        return f"{built.name}: no build record"
    record = read_json_object(record_path)
    if record is None:
        return f"{built.name}: unreadable build record"
    # Records written before the completion marker carry no `complete` key and were closed.
    if not record.get("complete", True):
        return f"{built.name}: build did not complete"
    if record.get("build_rules") != BUILD_RULES:
        return f"{built.name}: built under other build rules; rebuild it"
    snapshot = built.parent.parent / "raw" / built.name.replace(".jsonl", ".ndjson.gz")
    if snapshot.is_file() and record.get("snapshot_sha256") != sha256(snapshot):
        return f"{built.name}: built from a snapshot since refetched"
    fetch_reason = _stale_fetch(snapshot)
    if fetch_reason:
        return f"{built.name}: {fetch_reason}"
    return None


def _stale_fetch(snapshot: Path) -> str | None:
    """Why a snapshot cannot back its built month, or None: `refused_snapshot`'s reason, or a
    git-route or GitHub snapshot read under rules other than the code's own.

    A REST snapshot, or a git-route one from before `fetch_rules` was recorded, has no rules to
    check. A GitHub record without `github_rules` is refused.
    """
    if not snapshot.is_file():
        return None
    refused = refused_snapshot(snapshot)
    if refused:
        return refused
    record = read_snapshot_record(snapshot)
    if record is not None and record.get("route") == "github":
        # No GitHub month predates the digest, so a record without one fails closed.
        if record.get("github_rules") != GITHUB_RULES:
            return "fetched under other GitHub route rules (github.py changed); refetch it"
        return None
    if record is None or record.get("route") != "notedb":
        return None
    if "fetch_rules" not in record:
        return None
    if record["fetch_rules"] != FETCH_RULES:
        return "fetched under other fetch rules (notedb.py/gerrit_diff.py changed); refetch it"
    return None


def stale_refinements(root: Path, org: str, *, _seen: Seen = frozenset()) -> list[str]:
    """What stops this corpus being read: a reason per stale month, empty when current."""
    key = (str(Path(root).resolve()), org)
    if key in _seen:
        return [f"{org}: derived, through its sources, from itself"]
    if not built_dir(root, org).is_dir():
        return _stale_derived(root, org, _seen | {key})
    built_months = sorted(built_dir(root, org).glob("*.jsonl"))
    if not built_months:
        return [f"{org}: no built months"]
    raw = raw_digest(root, org)
    stale = []
    for built in built_months:
        if reason := _stale_build(built):
            stale.append(reason)
            continue
        record_path = source_record(root, org, built.name)
        refined = refined_dir(root, org) / built.name
        if not record_path.exists() or not refined.exists():
            stale.append(f"{built.name}: not refined")
            continue
        record = read_json_object(record_path)
        if record is None:
            stale.append(f"{built.name}: unreadable refinement record")
        elif record.get("rules") != RULES_VERSION:
            stale.append(f"{built.name}: refined under other rules")
        elif record.get("examples_sha256") != sha256(built):
            stale.append(f"{built.name}: rebuilt since it was refined")
        elif record.get("raw_digest") != raw:
            stale.append(f"{built.name}: raw snapshots changed since it was refined")
        elif record.get("refined_sha256") != sha256(refined):
            stale.append(f"{built.name}: refined file changed since it was written")
    names = {p.name for p in built_months}
    for orphan in sorted(refined_dir(root, org).glob("*.jsonl")):
        if orphan.name not in names:
            stale.append(f"{orphan.name}: refined with no built month")
    return stale


def sealed_corpus(root: Path, org: str) -> tuple[Path, str]:
    """The fetched corpus whose seal governs `org` under `root`.

    A corpus cut from another (a partition's halves) holds its source's examples, so it is under
    the source's seal; a `seal.json` of its own opens nothing. A corpus with built months of its own
    was fetched, whatever a derived record in it says, as
    `stale_refinements` reads it, and is under its own.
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
    try:
        reason = seal_refusal(read_seal(*at))
    except json.JSONDecodeError as error:
        raise ValueError(f"{seal_path(*at)} is not a seal record: {error}") from error
    return None if reason is None else f"{seal_path(*at)}: {reason}"


def in_test_window(row: Mapping[str, Any]) -> bool:
    """Whether an example's change was created in the sealed test window or later."""
    return str(row.get("created", ""))[:10] >= TEST_WINDOW_START


def refuse_sealed(rows: Iterable[Mapping[str, Any]], sources: Iterable[tuple[Path, str]]) -> None:
    """Refuse `rows` if any is a test-window example and a source's seal is still closed.

    Asked here, where every stage and analysis gets its examples, and before any of them counts or
    deduplicates: a reader that asked for itself could forget to.
    """
    if not any(in_test_window(row) for row in rows):
        return
    for root, org in sources:
        try:
            reason = sealed_reason(root, org)
        except ValueError as error:
            raise SystemExit(str(error)) from error
        if reason:
            raise SystemExit(f"{org}: holds test-window examples; it is sealed ({reason})")


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def refined_month_files(root: Path, org: str) -> list[Path]:
    """The refined month files, refusing a refinement that no longer matches its sources, and one
    holding test-window examples while its seal is closed."""
    stale = stale_refinements(root, org)
    if stale:
        raise SystemExit(
            f"{org}: corpus not current under the build and label rules "
            f"({len(stale)}: {stale[:3]}); rebuild or refine it (`python -m sphragis.corpus`)"
        )
    paths = sorted(refined_dir(root, org).glob("*.jsonl"))
    refuse_sealed((row for path in paths for row in _rows(path)), [(Path(root), org)])
    return paths


def refined_examples(root: Path, org: str) -> list[dict[str, Any]]:
    """An organization's refined examples, refused as `refined_month_files` refuses them."""
    return [row for path in refined_month_files(root, org) for row in _rows(path)]


def earlier_examples(root: Path, org: str) -> list[dict[str, Any]]:
    """An organization's refined examples from the months before the test window: what its pilot,
    training and development windows were frozen from.

    The test fetch adds later months, which also list changes created earlier that settled late;
    a reader of the earlier windows alone takes this, so that fetch changes nothing it reads.
    """
    return [
        row
        for path in refined_month_files(root, org)
        if path.name[:7] < TEST_WINDOW_START[:7]
        for row in _rows(path)
        if not in_test_window(row)
    ]


def file_record(path: Path) -> Path:
    return Path(path).with_name(Path(path).name + ".source.json")


def write_derived_file(
    path: Path,
    rows: Iterable[Mapping[str, Any]],
    *,
    sources: Sequence[tuple[Path, str]],
    via: Sequence[Path] = (),
) -> None:
    """Write a corpus file cut from refined examples, with a record of its rules and sources.

    Files handed to a job by path (a project's examples, a client's) carry no directory for
    `stale_refinements` to check, so each carries its own record instead. `via` names derived
    files this one was cut from in turn, which are checked the same way.
    """
    path = Path(path)
    write_atomic(path, ("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)).encode())
    write_json_atomic(
        file_record(path),
        {
            "rules": RULES_VERSION,
            "sha256": sha256(path),
            "sources": [_source(root, org) for root, org in sources],
            "via": [{"path": str(Path(v).resolve()), "sha256": sha256(v)} for v in via],
        },
    )


def stale_derived_file(path: Path) -> str | None:
    """Why a derived corpus file cannot be read, or None when it and its record still match."""
    record_path = file_record(path)
    if not record_path.exists():
        return f"{path}: no record; cut it from refined examples (scripts/project_corpora.py)"
    record = read_json_object(record_path)
    if record is None:
        return f"{path}: unreadable record"
    if record.get("rules") != RULES_VERSION:
        return f"{path}: cut under other rules"
    if record.get("sha256") != sha256(Path(path)):
        return f"{path}: changed since it was cut"
    if not record.get("sources"):
        return f"{path}: its record names no source"
    for source in record["sources"]:
        if reason := _stale_source(source, frozenset()):
            return f"{path}: {reason}"
    for step in record.get("via", []):
        intermediate = Path(step["path"])
        if not intermediate.parent.is_dir():
            continue
        if not intermediate.is_file() or sha256(intermediate) != step["sha256"]:
            return f"{path}: {intermediate.name}, which it was cut from, changed or is gone"
    return None


def derived_sources(path: Path) -> list[tuple[Path, str]]:
    """The sources a derived file was cut from, for a file cut from it in turn."""
    record = read_json_object(file_record(path)) or {}
    return [(Path(source["root"]), source["org"]) for source in record.get("sources", [])]


def derived_file_rows(path: Path, *, legacy: bool = False) -> list[dict[str, Any]]:
    """A derived corpus file's examples, refusing one not cut under the current rules.

    `legacy` reads it regardless, to reproduce a result made before the rules; a caller that
    passes it records that it did.
    """
    if not legacy and (reason := stale_derived_file(path)):
        raise SystemExit(reason)
    rows = _rows(Path(path))
    if not rows:
        raise SystemExit(f"{path}: holds no examples")
    sources = derived_sources(path)
    if not sources and any(in_test_window(row) for row in rows):
        raise SystemExit(f"{path}: holds test-window examples and names no source to ask a seal of")
    refuse_sealed(rows, sources)
    return rows


def training_file_rows(path: Path, *, legacy: bool = False) -> list[dict[str, Any]]:
    """`derived_file_rows` for a caller that trains on some or all of the file.

    Refused when it holds a test-window example, the seal open or not: these callers take a whole
    file, or hold out part of it at random, so the example could be trained on.
    """
    rows = derived_file_rows(path, legacy=legacy)
    if any(in_test_window(row) for row in rows):
        raise SystemExit(f"{path}: holds test-window examples, which would be trained on")
    return rows


def built_examples(root: Path, org: str, *, late: bool = True) -> list[dict[str, Any]]:
    """Examples as built, before the label rules: only for analysing what the rules remove.

    Without `late`, leaves out what a month of the test fetch holds and no window does: a change
    created before the test window, and an example whose id an earlier month holds. A cherry-pick
    can carry the id of an example already scored, with other comments.
    """
    months = [(path, _rows(path)) for path in sorted(built_dir(root, org).glob("*.jsonl"))]
    refuse_sealed([row for _, rows in months for row in rows], [(Path(root), org)])
    if late:
        return [row for _, rows in months for row in rows]
    kept = [r for path, rows in months if path.name[:7] < TEST_WINDOW_START[:7] for r in rows]
    held = {row["id"] for row in kept}
    fetched = [r for path, rows in months if path.name[:7] >= TEST_WINDOW_START[:7] for r in rows]
    return kept + [row for row in fetched if in_test_window(row) and row["id"] not in held]
