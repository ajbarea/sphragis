"""Print which stored generation run a job reads: the first decode, or its rescoring.

`partition_run.sbatch` decodes at the registered repetition penalty, 1.0, so its own result is the
run the scoring step reads (issue #332). A run stored before that default decoded at 1.1, and one
stored soon after it records no digest of its adapters; both are read through
`decoder_check.sbatch`'s rescoring instead (`runs.decoded_run`).

    uv run --no-sync python scripts/stored_decode.py $SPHRAGIS_RESULTS/rq1-partition-qt-p4-n1850 1.0

With `--first` it answers whether a rescoring is needed: it prints the first decode and exits 0
when that already is the run, and exits `RESCORE` when `decoder_check.sbatch` has work to do. Any
other exit, a crash included, is no answer, and the job stops on it.
"""

from __future__ import annotations

import argparse

from sphragis.experiment.runs import decoded_run, first_decode

#: `--first`'s exit when the run must be rescored, one no failure of Python or `uv` gives.
RESCORE = 3


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stem", help="the stored run's path without .json")
    parser.add_argument("penalty", type=float)
    parser.add_argument("--first", action="store_true", help="the first decode or nothing")
    args = parser.parse_args()
    try:
        found = (first_decode if args.first else decoded_run)(args.stem, args.penalty)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    if found is None:
        raise SystemExit(RESCORE)
    print(found)


if __name__ == "__main__":
    main()
