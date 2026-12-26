"""The held-out examples of one organization's window that are too long for the model, by id.

A run made since the rule records what it left out for length (`sphragis.experiment.length`). One
decoded before it still holds the example, and its rows carry no code to count, so the examples are
read here from the corpus the partitions were built from, by the same function, with their two
lengths and never their text. `partition_pilot.py` and `planted_check.py` take the listing from
beside the runs they read, as `long-examples-<org>-<window>.json`.

It needs the evaluated model's tokenizer, so the `experiment` extra, and no GPU:

    uv run --no-sync --no-active python scripts/long_examples.py \\
        --root ~/ajsoftworks/sphragis-data-local/github/gerrit --org apache \\
        --out datasets/results/long-examples-apache-dev.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from sphragis.corpus.redact import redact_text
from sphragis.corpus.windowed import read_split
from sphragis.corpus.windows import WINDOWS
from sphragis.experiment import length
from sphragis.experiment.holdout import window_split
from sphragis.experiment.model import MODEL_ID, load_tokenizer, pinned_id
from sphragis.experiment.runner import build_prompt
from sphragis.experiment.training import token_ids
from sphragis.provenance import provenance_header

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, required=True, help="the corpus the partitions came from")
parser.add_argument("--org", required=True)
parser.add_argument(
    "--window",
    default="dev",
    choices=sorted(WINDOWS),
    help="the test window only once it is unsealed, as the runner reads it",
)
parser.add_argument("--out", type=Path, required=True)


def main() -> None:
    args = parser.parse_args()
    try:
        _, rows, read = window_split(args.root, args.org, eval_window=args.window)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    tokenizer = load_tokenizer(MODEL_ID)
    kept, left = length.split(tokenizer, rows)
    held, _, _ = read_split(args.root, args.org)
    counts = (token_ids(tokenizer, row, prompt_builder=build_prompt) for row in kept)
    report = {
        "org": args.org,
        "window": args.window,
        "source": read["source"],
        "tokenizer": pinned_id(MODEL_ID),
        "max_tokens": length.SCORING_MAX_LENGTH,
        "held_out": len(rows),
        "examples": left,
        # How far the next example is from the limit: check 5's planted copies change a few tokens.
        "longest_kept": max(len(prompt) + len(target) for prompt, target in counts),
        # Every window the corpus holds: the rate the test window's own number is expected from.
        "by_window": {
            name: {"examples": len(of), "too_long": len(length.split(tokenizer, of)[1])}
            for name, of in held.items()
            if of
        },
        # Every example read, so a run of another corpus is not read against this listing.
        "universe": sorted(redact_text(row["id"]) for row in rows),
        "provenance": provenance_header(),
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(f"{args.org} {args.window}: {len(rows)} held-out examples, {length.said_of(left)}")
    print(f"longest kept: {report['longest_kept']} of {length.SCORING_MAX_LENGTH} tokens")


if __name__ == "__main__":
    main()
