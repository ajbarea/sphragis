#!/bin/bash
#SBATCH --job-name=sphragis-partition-run
#SBATCH --account=fl-mlm
#SBATCH --partition=tigris
#SBATCH --gres=gpu:gh200:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=96G
#SBATCH --time=06:00:00
#SBATCH --output=logs/sphragis-partition-run-%j.log
#SBATCH --mail-type=END,FAIL
#SBATCH --mail-user=ajb6289@rit.edu

# One run of H1 over repeated partitions: the organization deduplicated once, its projects
# assigned in partition seed PARTITION_SEED's order, both halves trained at the fixed size
# TRAIN_SIZE with training seed SEEDS, each scored on both halves. Which partition seed run k
# uses is the k-th entry of the committed admissible list, not a choice made here. Sized as the
# placebo gate it mirrors.
set -euo pipefail

cd "${SPHRAGIS_CHECKOUT:-$HOME/ajsoftworks/sphragis}"
source sphragis/experiment/cluster-env.sh

ORG="${ORG:?set ORG to the organization to partition}"
PARTITION_SEED="${PARTITION_SEED:?set PARTITION_SEED from the admissible list}"
# The admissible list's size_floor (training_size.py's N); partition_pilot.py refuses a run
# trained at any other size.
TRAIN_SIZE="${TRAIN_SIZE:?set TRAIN_SIZE to the admissible list's size_floor}"
SEEDS="${SEEDS:?set SEEDS to the run's position in the admissible list}"
# Optional: outcome-neutral check 5, PLANT=1.0 PLANT_CONVENTION=code (registered 2026-11-16):
# each half's own code-level convention in this fraction of the refinements it can change
# (placebo_corpus.py --plant), tagged -plantcode<fraction>. PLANT_CONVENTION=quotes is the
# exchange rate's Python-only plant (-plantquotes<fraction>); unset, the end-of-line marker
# (-plant<fraction>), Qt's check 5 at PLANT=0.5 (cells.registered_plant, 2026-11-17).
PLANT="${PLANT:-}"
# EVAL_WINDOW=test, once the seal opens, evaluates on the test window: tagged -test, from a corpus
# root of its own.
tag_result_suffix SEEDS TRAIN_SIZE PLANT EVAL_WINDOW
ROOT="$SPHRAGIS_DATA/corpus-partition-$ORG-p$PARTITION_SEED$RESULT_SUFFIX"
# LORA_RANK=256 is the rerun the Stage 1 report registers ("Rank 256"): tagged -r256 after the
# corpus root, so it reads the registered run's corpus and writes its own results and adapters.
tag_result_suffix LORA_RANK

claim_result OUT "$SPHRAGIS_RESULTS/rq1-partition-$ORG-p$PARTITION_SEED$RESULT_SUFFIX.json"

uv run --no-sync python scripts/placebo_corpus.py \
  --root "${CORPUS_WINDOWS:-$SPHRAGIS_DATA/corpus-windows}" --org "$ORG" --out-root "$ROOT" \
  --dedup-org --partition-seed "$PARTITION_SEED" ${PLANT:+--plant "$PLANT" --plant-convention "${PLANT_CONVENTION:-marker}"}
uv run --no-sync python scripts/rq1_pilot.py \
  --root "$ROOT" --org "$ORG-a" --org "$ORG-b" \
  --seeds "$SEEDS" \
  --equalize-train --train-size "$TRAIN_SIZE" \
  ${LORA_RANK:+--lora-rank "$LORA_RANK"} \
  --eval-window "${EVAL_WINDOW:-dev}" \
  --adapters "$SPHRAGIS_ADAPTERS/sphragis-adapters-partition-$ORG-p$PARTITION_SEED$RESULT_SUFFIX" \
  --out "$OUT"
