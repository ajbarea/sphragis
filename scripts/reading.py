"""Print a result's readings with their labels, so a number is never quoted without one.

Every figure in this study has four coordinates: the estimand (pooled or change-averaged), the
interval rule (the registered crossed one, or the median-seed one it is read beside), the arm,
and the run. A console tail carries the numbers and loses the coordinates, and a number whose
coordinates are guessed is worse than no number: on 2026-09-22 the same placebo contrast was
quoted twice under the wrong rule, from a truncated tail, while the artifact sat on disk.

So this prints them together, always, and `--markdown` emits a table ready to paste. A check 5
artifact (`planted_check.py`, kind `planted_check`) prints one line per run and half: its
partition, verdict and projected pass probability, the half's estimate and interval, and the share
of the half the plant changed. A `planted_paired.py` artifact (kind `planted_paired`) prints the
same lines with the half's reading with the plant, without it, and the difference. Quoting
from here rather than from a job log is meant to be the easy path as well as the correct one.

    uv run --no-sync --no-active python scripts/reading.py \
        datasets/results/rq1-placebo-qt-seeds.json --registered
    uv run --no-sync --no-active python scripts/reading.py <artifact> --rule crossed --markdown
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sphragis.experiment import length
from sphragis.experiment.neutral import plant_unread

#: The rule the study registered. Named here so a caller that wants "the reading we report"
#: does not have to remember which of the four cells that is.
REGISTERED = ("pooled", "crossed")

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("artifact", type=Path, nargs="+")
parser.add_argument("--estimand", choices=("pooled", "change_averaged"), default=None)
parser.add_argument("--rule", choices=("crossed", "median_seed"), default=None)
parser.add_argument(
    "--registered", action="store_true", help=f"only {REGISTERED[0]} + {REGISTERED[1]}"
)
parser.add_argument("--markdown", action="store_true", help="a table rather than lines")


def rows(path: Path, *, estimand: str | None, rule: str | None) -> list[tuple[str, ...]]:
    report = json.loads(path.read_text())
    readings = report.get("readings")
    if not isinstance(readings, dict):
        raise SystemExit(f"{path} carries no `readings` block; it is not a merged seed study")
    out: list[tuple[str, ...]] = []
    for this_estimand, block in readings.items():
        if estimand and this_estimand != estimand:
            continue
        for this_rule, reading in block.items():
            if rule and this_rule != rule:
                continue
            if not isinstance(reading, dict) or "per_org" not in reading:
                continue
            for arm, value in reading["per_org"].items():
                out.append(
                    (
                        path.name,
                        this_estimand,
                        this_rule,
                        arm,
                        f"{value['estimate']:+.4f}",
                        f"[{value['low']:+.4f}, {value['high']:+.4f}]",
                        reading.get("verdict", ""),
                    )
                )
    if not out:
        raise SystemExit(f"{path}: no reading matches estimand={estimand} rule={rule}")
    return out


def planted_rows(path: Path) -> list[tuple[str, ...]]:
    """One row per run and half of a `planted_check.py` artifact, its rule's reading beside it."""
    report = json.loads(path.read_text())
    out: list[tuple[str, ...]] = []
    for run in sorted(report["by_run"], key=lambda r: (r["partition"] is None, r["partition"])):
        for half, value in run["halves"].items():
            share = run.get("plant", {}).get(half, {}).get("realised_fraction")
            out.append(
                (
                    f"p{run['partition']}",
                    run["verdict"],
                    f"{run['projected_pass']:.4f}",
                    half,
                    f"{value['estimate']:+.4f}",
                    f"[{value['low']:+.4f}, {value['high']:+.4f}]",
                    "" if share is None else f"{share:.4f}",
                )
            )
    return out


def planted_summary(path: Path) -> str:
    report = json.loads(path.read_text())
    passed = sum(1 for run in report["by_run"] if run["passed"])
    plant = [report["convention"], report["fraction"]]
    unread = plant_unread(report["by_run"])
    # Shown once a run states one: a verdict whose run does not know its count may include an
    # example too long for the model.
    accept = (length.UNKNOWN, length.UNSTATED)
    left = [length.count(run, where=str(path), accept=accept) for run in report["by_run"]]
    counts = "" if set(left) <= {length.UNSTATED} else ", ".join(map(str, left))
    rule = "meets" if report["rule_met"] else "fails"
    return (
        f"{path.name}: {report['org']}, plant {report['convention']} at f = {report['fraction']}, "
        f"{passed} of {report['runs']} pass on {report['metric']}, projected pass "
        f"min {report['projected_pass_min']:.4f} (floor {report['projected_floor']}), "
        + (f"left out for length by run: {counts}; " if counts else "")
        + (f"{rule} item 4's rule, " if unread is None else f"item 4's rule not read ({unread}), ")
        + (
            "no plant registered yet"
            if report["registered_plant"] is None
            else f"{'' if plant == report['registered_plant'] else 'not '}the registered plant"
        )
    )


def paired_rows(path: Path) -> list[tuple[str, ...]]:
    """One row per run and half of a `planted_paired.py` artifact."""
    return [
        (
            f"p{run['partition']}",
            half,
            *(
                f"{row[k]['estimate']:+.4f} [{row[k]['low']:+.4f}, {row[k]['high']:+.4f}]"
                for k in ("planted", "unplanted", "difference")
            ),
        )
        for run in json.loads(path.read_text())["by_run"]
        for half, row in run["halves"].items()
    ]


def paired_summary(path: Path) -> str:
    report = json.loads(path.read_text())
    return (
        f"{path.name}: {report['org']}, plant {report['convention']} at f = {report['fraction']}, "
        f"{report['metric']}, 95% intervals; {report['status']}"
    )


#: Each check 5 artifact's summary, rows and column heads, by its `kind`.
_CHECK_5 = {
    "planted_check": (
        planted_summary,
        planted_rows,
        ("partition", "verdict", "projected pass", "half", "estimate", "interval", "changed"),
    ),
    "planted_paired": (
        paired_summary,
        paired_rows,
        ("partition", "half", "planted", "unplanted", "difference"),
    ),
}


def main() -> None:
    args = parser.parse_args()
    kinds = [_CHECK_5.get(json.loads(path.read_text()).get("kind")) for path in args.artifact]
    if any(kinds):
        if not all(kinds):
            raise SystemExit("check 5 artifacts are read apart from seed studies; pass one kind")
        for path, kind in zip(args.artifact, kinds, strict=True):
            assert kind is not None
            summary, read, head = kind
            print(summary(path))
            found = read(path)
            if args.markdown:
                print("| " + " | ".join(head) + " |")
                print("|" + "---|" * len(head))
                for row in found:
                    print("| " + " | ".join(row) + " |")
            else:
                for row in found:
                    print("  ".join(row))
        return
    estimand = REGISTERED[0] if args.registered else args.estimand
    rule = REGISTERED[1] if args.registered else args.rule
    found = [row for path in args.artifact for row in rows(path, estimand=estimand, rule=rule)]

    if args.markdown:
        print("| run | estimand | rule | arm | estimate | interval |")
        print("|---|---|---|---|---|---|")
        for run, this_estimand, this_rule, arm, estimate, span, _ in found:
            print(f"| {run} | {this_estimand} | {this_rule} | {arm} | {estimate} | {span} |")
        return
    width = max(len(row[0]) for row in found)
    for run, this_estimand, this_rule, arm, estimate, span, verdict in found:
        mark = "  <- registered" if (this_estimand, this_rule) == REGISTERED else ""
        print(
            f"{run:<{width}}  {this_estimand:<15} {this_rule:<11} {arm:<12} "
            f"{estimate} {span} {verdict}{mark}"
        )


if __name__ == "__main__":
    main()
