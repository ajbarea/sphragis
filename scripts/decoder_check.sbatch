#!/bin/bash
#SBATCH --job-name=sphragis-decoder-check
#SBATCH --account=fl-mlm
#SBATCH --partition=tigris
#SBATCH --gres=gpu:gh200:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=96G
#SBATCH --time=03:00:00
#SBATCH --output=logs/sphragis-decoder-check-%j.log
#SBATCH --mail-type=END,FAIL
#SBATCH --mail-user=ajb6289@rit.edu

# One stored H1 partition or placebo run rescored with an explicit repetition penalty, its
# adapters and corpus reused, so the decoder is the only thing that changes. The checkpoint's generation
# config sets 1.1, which every run stored before 2026-10-08 decoded with; fp32 reproduces those
# runs exactly, so the stored result is the 1.1 arm. A run that records 1.0, and the digests of the
# adapters it trained, is already the registered decode, and rescoring it at 1.0 would write the
# same predictions again, so this job then stops without decoding (already_decoded; issue #332).
set -euo pipefail

cd "${SPHRAGIS_CHECKOUT:-$HOME/ajsoftworks/sphragis}"
source sphragis/experiment/cluster-env.sh

ORG="${ORG:?set ORG to the organization}"
repetition_penalty
# KIND=partition (default): an H1 partition run, named as partition_run.sbatch names it.
# KIND=placebo: a placebo_gate.sbatch run, which the exact-match H1 simulation reads; it was
# trained without a fixed size, under its RUN_TAG (e.g. v3), from PLACEBO_ROOT.
case "${KIND:-partition}" in
  partition)
    PARTITION_SEED="${PARTITION_SEED:?set PARTITION_SEED of the stored run}"
    TRAIN_SIZE="${TRAIN_SIZE:?set TRAIN_SIZE of the stored run}"
    SEEDS="${SEEDS:?set SEEDS of the stored run}"
    # A planted run (partition_run.sbatch's PLANT) is named and stored with its fraction.
    PLANT="${PLANT:-}"
    # PLANT_CONVENTION=quotes or code names that plant (-plantquotes<f>, -plantcode<f>;
    # tag_result_suffix).
    PLACEBO_ROOT=""
    NAME="partition-$ORG-p$PARTITION_SEED"
    ;;
  placebo)
    PLACEBO_ROOT="${PLACEBO_ROOT:?set PLACEBO_ROOT to the corpus root the stored run read}"
    if [ "${SEEDS:-1}" != 1 ] || [ -n "${TRAIN_SIZE:-}${PLANT:-}${PLANT_CONVENTION:-}${EVAL_WINDOW:-}" ]; then
      echo "KIND=placebo rescores a single-seed run without a size, plant or evaluation window" >&2
      exit 1
    fi
    SEEDS=1 TRAIN_SIZE="" PLANT=""
    NAME="placebo-$ORG"
    ;;
  *) echo "KIND must be partition or placebo, not $KIND" >&2; exit 1 ;;
esac
tag_result_suffix SEEDS TRAIN_SIZE PLANT EVAL_WINDOW
ROOT="${PLACEBO_ROOT:-$SPHRAGIS_DATA/corpus-$NAME$RESULT_SUFFIX}"
# LORA_RANK=256 is the rerun the Stage 1 report registers ("Rank 256"): tagged -r256 after the
# corpus root, so it reads the registered run's corpus and writes its own results and adapters.
tag_result_suffix LORA_RANK
SIZE=(--seeds "$SEEDS" ${TRAIN_SIZE:+--train-size "$TRAIN_SIZE"})

STORED="$SPHRAGIS_RESULTS/rq1-$NAME$RESULT_SUFFIX.json"
if already_decoded "${STORED%.json}"; then
  echo "already decoded at $REPETITION_PENALTY: nothing to rescore, likelihood_score.sbatch reads it"
  exit 0
fi
claim_result OUT "$SPHRAGIS_RESULTS/rq1-$NAME$RESULT_SUFFIX-rp$REPETITION_PENALTY.json"

uv run --no-sync python scripts/rq1_pilot.py \
  --root "$ROOT" --org "$ORG-a" --org "$ORG-b" \
  "${SIZE[@]}" --equalize-train \
  ${LORA_RANK:+--lora-rank "$LORA_RANK"} \
  --eval-window "${EVAL_WINDOW:-dev}" \
  --adapters "$SPHRAGIS_ADAPTERS/sphragis-adapters-$NAME$RESULT_SUFFIX" \
  --reuse-from "$STORED" \
  --repetition-penalty "$REPETITION_PENALTY" \
  --out "$OUT"
