"""What check 5's plant adds: each planted run against the unplanted run of the same partition.

Check 5 passes when both planted halves read above zero (`planted_check.py`). It does not ask
whether they did so before the plant, on purpose: the unplanted runs are H1's own data
(`neutral.planted_convention`). This reads that question afterwards, on development data. It is
post hoc and exploratory: no rule reads it, and it moves no verdict and no registered plant.

For each run of a `planted-check-<org>-<plant>.json`, on each half, it takes the contrast on s
(own adapter minus sibling, per held-out example) with the plant and without it, on the same
examples, and bootstraps the difference by change at 95%. The unplanted run is the one whose file
name lacks the plant's tag. The plant also rewrites the held-out examples it can, so the
difference is its whole effect, on what is trained and on what is scored.

    uv run --no-sync --no-active python scripts/planted_paired.py \
        --check datasets/results/planted-check-dotnet-code1.0.json \
        --out datasets/results/planted-paired-dotnet-code1.0.json
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from sphragis.experiment.cells import REGISTERED_METRIC
from sphragis.experiment.decomposition import halves
from sphragis.experiment.grid import EvalRun, run_id
from sphragis.experiment.runner import require_unique_ids, to_clusters
from sphragis.measure.stats import cluster_bootstrap
from sphragis.provenance import provenance_header

_PLANT = re.compile(r"-plant(?:code|quotes)?[0-9.]+(?=-)")
SEED = 7


def example_contrasts(run: dict[str, Any], own: str, sibling: str) -> list[dict[str, Any]]:
    """Own minus sibling adapter on each of `own`'s held-out examples."""
    (seed,) = run["seeds"]
    arms = [run["results"][run_id(EvalRun(f"adapter:{n}", own, seed))] for n in (own, sibling)]
    for arm in arms:
        require_unique_ids(arm, label=f"an adapter's arm on {own}")
    mine, other = ({row["id"]: row for row in arm} for arm in arms)
    if mine.keys() != other.keys():
        raise ValueError(f"the two adapters scored different examples of {own}")
    return [
        {
            "id": i,
            "change_id": row["change_id"],
            "contrast": row[REGISTERED_METRIC] - other[i][REGISTERED_METRIC],
        }
        for i, row in mine.items()
    ]


def read_pair(planted: Path, unplanted: Path, org: str) -> dict[str, dict[str, Any]]:
    """Each half's stored reading with and without the plant, and the paired difference."""
    runs = [json.loads(path.read_text()) for path in (planted, unplanted)]
    if any(run["metric"] != REGISTERED_METRIC for run in runs):
        raise ValueError(f"{planted.name} or {unplanted.name} is not read on {REGISTERED_METRIC}")
    if runs[0]["seeds"] != runs[1]["seeds"]:
        raise ValueError(f"{planted.name} and {unplanted.name} differ in training seed")
    first, second = halves(org)
    out = {}
    for own, sibling in ((first, second), (second, first)):
        # `to_clusters` refuses two arms that did not score the same examples.
        clusters = to_clusters(
            *(example_contrasts(run, own, sibling) for run in runs), metric="contrast"
        )
        stored = [
            {k: run["verdict"]["binding"][own][k] for k in ("estimate", "low", "high")}
            for run in runs
        ]
        difference = cluster_bootstrap(clusters, seed=SEED)
        if abs(stored[0]["estimate"] - stored[1]["estimate"] - difference["estimate"]) > 1e-9:
            raise ValueError(f"{planted.name}: the difference on {own} is not the readings' own")
        out[own] = {
            "planted": stored[0],
            "unplanted": stored[1],
            "difference": {k: difference[k] for k in ("estimate", "low", "high")},
        }
    return out


def count(runs: list[dict[str, Any]], half: str) -> dict[str, Any]:
    """How many of a half's runs lie above zero, by reading, and the partitions of interest."""
    rows = [(run["partition"], run["halves"][half]) for run in runs]
    return {
        **{
            f"{name}_above_zero": sum(row[name]["low"] > 0 for _, row in rows)
            for name in ("planted", "unplanted", "difference")
        },
        "planted_not_above_zero_partitions": [p for p, r in rows if r["planted"]["low"] <= 0],
        "unplanted_negative_partitions": [p for p, r in rows if r["unplanted"]["estimate"] < 0],
        "unplanted_max": max(row["unplanted"]["estimate"] for _, row in rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", type=Path, required=True, help="beside the runs it reads")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    check = json.loads(args.check.read_text())
    org = check["org"]
    runs = []
    for run in check["by_run"]:
        unplanted, tags = _PLANT.subn("", run["file"])
        if tags != 1:
            parser.error(f"{run['file']} names no plant")
        folder = args.check.parent
        pair = read_pair(folder / run["file"], folder / unplanted, org)
        runs.append(
            {
                "partition": run["partition"],
                "planted_file": run["file"],
                "unplanted_file": unplanted,
                "halves": pair,
            }
        )
        print(run["file"], {h: r["difference"] for h, r in pair.items()}, flush=True)
    out = {
        "kind": "planted_paired",
        "status": "post hoc, exploratory: read by no rule",
        "org": org,
        "convention": check["convention"],
        "fraction": check["fraction"],
        "metric": REGISTERED_METRIC,
        "bootstrap_seed": SEED,
        "runs": len(runs),
        "by_half": {half: count(runs, half) for half in halves(org)},
        "by_run": runs,
        "provenance": provenance_header(),
    }
    args.out.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out["by_half"], indent=2))


if __name__ == "__main__":
    main()
