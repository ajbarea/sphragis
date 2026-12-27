"""What check 5's plant adds: each planted run against the unplanted run of the same partition.

Check 5 passes when both planted halves read above zero (`planted_check.py`). It does not ask
whether they did so before the plant, on purpose: the unplanted runs are H1's own data
(`neutral.planted_convention`). This reads that question afterwards, on development data. It is
post hoc and exploratory: no rule reads it, and it moves no verdict and no registered plant.

For each run of a `planted-check-<org>-<plant>.json`, on each half, it takes the contrast on s
(own adapter minus sibling, per held-out example) with the plant and without it, on the same
examples, and bootstraps the difference by change at 95%. The unplanted run is the one whose file
name lacks the plant's tag.

The difference is the joint effect of both halves' plants, not a half's own habit detected: it
rises as well when the sibling, trained on the other habit, scores the half lower. So each
adapter's own change from the unplanted run is read beside it, with the same bootstrap. The plant
also rewrites the held-out examples it can, and an adapter's change on those mixes the habit with
the changed text; `rescored` counts the examples whose base-model score moved. Every interval
resamples changes, for the one pair of adapters a partition trained.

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


def example_scores(run: dict[str, Any], own: str, sibling: str) -> list[dict[str, Any]]:
    """Each of `own`'s held-out examples: its score by arm, and own minus sibling adapter."""
    (seed,) = run["seeds"]
    keys = {
        "own": EvalRun(f"adapter:{own}", own, seed),
        "sibling": EvalRun(f"adapter:{sibling}", own, seed),
        "base": EvalRun("base", own, None),
    }
    arms = {}
    for name, key in keys.items():
        rows = run["results"][run_id(key)]
        require_unique_ids(rows, label=f"the {name} arm on {own}")
        arms[name] = {row["id"]: row for row in rows}
    if any(arm.keys() != arms["own"].keys() for arm in arms.values()):
        raise ValueError(f"the arms scored different examples of {own}")
    out = []
    for i, row in arms["own"].items():
        scores = {name: arm[i][REGISTERED_METRIC] for name, arm in arms.items()}
        contrast = scores["own"] - scores["sibling"]
        out.append({"id": i, "change_id": row["change_id"], **scores, "contrast": contrast})
    return out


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
        with_plant, without = (example_scores(run, own, sibling) for run in runs)
        # `to_clusters` refuses two arms that did not score the same examples.
        change = {
            name: cluster_bootstrap(to_clusters(with_plant, without, metric=name), seed=SEED)
            for name in ("contrast", "own", "sibling")
        }
        base = {row["id"]: row["base"] for row in without}
        stored = [
            {k: run["verdict"]["binding"][own][k] for k in ("estimate", "low", "high")}
            for run in runs
        ]
        difference = change["contrast"]
        if abs(stored[0]["estimate"] - stored[1]["estimate"] - difference["estimate"]) > 1e-9:
            raise ValueError(f"{planted.name}: the difference on {own} is not the readings' own")
        out[own] = {
            "planted": stored[0],
            "unplanted": stored[1],
            **{
                label: {k: change[name][k] for k in ("estimate", "low", "high")}
                for label, name in (
                    ("difference", "contrast"),
                    ("own_change", "own"),
                    ("sibling_change", "sibling"),
                )
            },
            "held_out": len(with_plant),
            "rescored": sum(row["base"] != base[row["id"]] for row in with_plant),
        }
    return out


def count(runs: list[dict[str, Any]], half: str) -> dict[str, Any]:
    """How many of a half's runs lie above zero, by reading, and the partitions of interest."""
    rows = [(run["partition"], run["halves"][half]) for run in runs]
    return {
        **{
            f"{name}_above_zero": sum(row[name]["low"] > 0 for _, row in rows)
            for name in ("planted", "unplanted", "difference", "own_change")
        },
        **{
            f"{name}_below_zero": sum(row[name]["high"] < 0 for _, row in rows)
            for name in ("unplanted", "own_change", "sibling_change")
        },
        "planted_not_above_zero_partitions": [p for p, r in rows if r["planted"]["low"] <= 0],
        "unplanted_estimate_negative_partitions": [
            p for p, r in rows if r["unplanted"]["estimate"] < 0
        ],
        "rescored_range": [f(row["rescored"] for _, row in rows) for f in (min, max)],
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
        print(run["file"], pair, flush=True)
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
