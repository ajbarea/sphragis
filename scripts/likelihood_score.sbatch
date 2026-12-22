#!/bin/bash
#SBATCH --job-name=sphragis-likelihood
#SBATCH --account=fl-mlm
#SBATCH --partition=tigris
#SBATCH --gres=gpu:gh200:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=96G
#SBATCH --time=03:00:00
#SBATCH --output=logs/sphragis-likelihood-%j.log
#SBATCH --mail-type=END,FAIL
#SBATCH --mail-user=ajb6289@rit.edu

# One stored H1 partition or placebo run scored by the log-probability of each held-out reference, its
# adapters and examples reused (scripts/likelihood_score.py): no training, no generation. Takes
# the stored run's ORG, PARTITION_SEED, SEEDS and TRAIN_SIZE, and PLANT for a planted run, and
# reads the run decoded at REPETITION_PENALTY (the registered 1.0 by default) for the exact
# match its rows carry.
set -euo pipefail

cd "${SPHRAGIS_CHECKOUT:-$HOME/ajsoftworks/sphragis}"
source sphragis/experiment/cluster-env.sh

ORG="${ORG:?set ORG to the organization}"
repetition_penalty
# KIND=partition (default): an H1 partition run, named as partition_run.sbatch names it.
# KIND=placebo: a placebo_gate.sbatch run (the continuous H1 simulation reads none), under its RUN_TAG.
case "${KIND:-partition}" in
  partition)
    PARTITION_SEED="${PARTITION_SEED:?set PARTITION_SEED of the stored run}"
    TRAIN_SIZE="${TRAIN_SIZE:?set TRAIN_SIZE of the stored run}"
    SEEDS="${SEEDS:?set SEEDS of the stored run}"
    PLANT="${PLANT:-}"
    # PLANT_CONVENTION=quotes or code names that plant (-plantquotes<f>, -plantcode<f>;
    # tag_result_suffix).
    NAME="partition-$ORG-p$PARTITION_SEED"
    ;;
  placebo)
    if [ "${SEEDS:-1}" != 1 ] || [ -n "${TRAIN_SIZE:-}${PLANT:-}${PLANT_CONVENTION:-}${EVAL_WINDOW:-}" ]; then
      echo "KIND=placebo scores a single-seed run without a size, plant or evaluation window" >&2
      exit 1
    fi
    SEEDS=1 TRAIN_SIZE="" PLANT=""
    NAME="placebo-$ORG"
    ;;
  *) echo "KIND must be partition or placebo, not $KIND" >&2; exit 1 ;;
esac
tag_result_suffix SEEDS TRAIN_SIZE PLANT EVAL_WINDOW
# LORA_RANK=256 scores the registered rerun's runs (-r256); the scored run records its rank.
tag_result_suffix LORA_RANK
# FOREIGN_SOURCE scores foreign_arms.sbatch's run of the same partition, whose arms were saved
# beside its halves' adapters.
SCORED="$RESULT_SUFFIX${FOREIGN_SOURCE:+-foreign$FOREIGN_SOURCE}"

# The scored run is decoder_check.sbatch's output (or foreign_arms.sbatch's), not the stored run
# itself: chain partition_run -> decoder_check [-> foreign_arms] -> likelihood_score, each
# afterok on the one before.
RUN="$SPHRAGIS_RESULTS/rq1-$NAME$SCORED-rp$REPETITION_PENALTY.json"
if [ ! -s "$RUN" ]; then
  echo "no $RUN: run decoder_check.sbatch with the same variables first (then foreign_arms.sbatch, for FOREIGN_SOURCE)" >&2
  exit 1
fi
claim_result OUT "$SPHRAGIS_RESULTS/likelihood-$NAME$RESULT_SUFFIX${FOREIGN_SOURCE:+-foreign$FOREIGN_SOURCE}-rp$REPETITION_PENALTY.json"
uv run --no-sync python scripts/likelihood_score.py \
  --run "$RUN" \
  --adapters "$SPHRAGIS_ADAPTERS/sphragis-adapters-$NAME$RESULT_SUFFIX" \
  --seeds "$SEEDS" ${TRAIN_SIZE:+--train-size "$TRAIN_SIZE"} \
  --out "$OUT"
