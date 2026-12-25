"""Write the record that withdraws an organization whose check 5 fails on every plant.

An organization with no registered plant takes the plants of `cells.PLANT_ORDER` in turn, each on
its first ten admissible partitions, and is withdrawn as an apparatus failure when none meets the
rule (research log, 2026-11-17). This turns its `planted_check.py` artifacts, one per plant, into
the recorded battery the gates withdraw it by (`decomposition.replication_gate`'s and
`confirmatory_gate`'s `withdrawn`). `neutral.withdrawing_failures`, the function the gates read it
with, checks it before it is written, so a plant that passed, a plant not read, or another
organization's artifact writes nothing. An organization with a registered plant is withdrawn by
its own planted run instead, which `partition_pilot.py --planted` records.

    uv run --no-sync --no-active python scripts/planted_withdrawal.py --org dotnet \
        --admissible datasets/results/admissible-partitions-dotnet.json \
        --out datasets/results/planted-withdrawal-dotnet.json \
        datasets/results/planted-check-dotnet-code1.0.json \
        datasets/results/planted-check-dotnet-marker0.5.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from sphragis.experiment.cells import REGISTERED_RANK
from sphragis.experiment.neutral import REGISTERED_RUNS, withdrawing_failures
from sphragis.provenance import provenance_header


def withdrawal(
    org: str, readings: dict[str, dict[str, Any]], admissible: dict[str, Any]
) -> dict[str, Any]:
    """`org`'s battery from its `planted_check.py` artifacts by file name, one failed check each."""
    if admissible.get("org") != org:
        raise ValueError(f"the admissible partitions are of {admissible.get('org')!r}, not {org}")
    battery = {
        "org": org,
        "lora_rank": REGISTERED_RANK,
        "apparatus_holds": False,
        "checks": [
            {
                "name": f"planted_convention:{org}|{a.get('convention')}{a.get('fraction')}",
                "passed": a.get("rule_met"),
                "evidence": {"file": name, **{k: v for k, v in a.items() if k != "provenance"}},
            }
            for name, a in readings.items()
        ],
    }
    if not withdrawing_failures(battery, org=org):
        raise ValueError(f"{org}: no plant failed")
    first = sorted(admissible["admissible"][:REGISTERED_RUNS])
    for name, artifact in readings.items():
        read = sorted(run["partition"] for run in artifact["by_run"])
        if read != first:
            raise ValueError(f"{name} reads partitions {read}, not the first admissible {first}")
    return battery


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", required=True)
    parser.add_argument("--admissible", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("plants", type=Path, nargs="+", help="one planted_check.py artifact each")
    args = parser.parse_args()
    if len({path.name for path in args.plants}) != len(args.plants):
        parser.error("two artifacts share a file name, which the record tells them apart by")
    try:
        battery = withdrawal(
            args.org,
            {path.name: json.loads(path.read_text()) for path in args.plants},
            json.loads(args.admissible.read_text()),
        )
    except ValueError as error:
        raise SystemExit(f"not withdrawn: {error}") from error
    args.out.write_text(json.dumps({**battery, "provenance": provenance_header()}, indent=2) + "\n")
    print(f"{args.org}: withdrawn, check 5 failed on {', '.join(p.name for p in args.plants)}")


if __name__ == "__main__":
    main()
