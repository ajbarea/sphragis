"""Print which stored generation run a job reads: the first decode, or its rescoring.

`partition_run.sbatch` decodes at the registered repetition penalty, 1.0, so its own result is the
run the scoring step reads (issue #332). A run stored before that default decoded at 1.1, and is
read through `decoder_check.sbatch`'s rescoring instead (`runs.decoded_run`).

    uv run --no-sync python scripts/stored_decode.py $SPHRAGIS_RESULTS/rq1-partition-qt-p4-n1850 1.0

With `--first` it answers whether a rescoring is needed: it prints the first decode and exits 0
when that already is the run, and exits 1 when `decoder_check.sbatch` has work to do.
"""

from __future__ import annotations

import argparse

from sphragis.experiment.runs import decoded_run, first_decode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stem", help="the stored run's path without .json")
    parser.add_argument("penalty", type=float)
    parser.add_argument("--first", action="store_true", help="the first decode or nothing")
    args = parser.parse_args()
    if args.first:
        first = first_decode(args.stem, args.penalty)
        if first is None:
            raise SystemExit(f"{args.stem}.json does not record repetition penalty {args.penalty}")
        print(first)
        return
    try:
        print(decoded_run(args.stem, args.penalty))
    except ValueError as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
