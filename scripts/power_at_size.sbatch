#!/bin/bash
#SBATCH --job-name=sphragis-power-at-size
#SBATCH --account=fl-mlm
#SBATCH --partition=tigris
#SBATCH --cpus-per-task=64
#SBATCH --mem=64G
#SBATCH --time=08:00:00
#SBATCH --output=logs/sphragis-power-at-size-%j.log
#SBATCH --mail-type=END,FAIL
#SBATCH --mail-user=ajb6289@rit.edu

# Power at the registered bound on a test window below its projected size ("Fetch horizon").
# CPU only: the partition simulation's trials at the lift each Holm level registered, and its
# bisection for the smallest effect detected at this size. Every input is read from the test report
# and the simulation it was read under.
#
# Walltime from two measured simulations at one spread point, which do more: Qt against Chromium at
# K = 40 and 1,925 chains, 18 and 19 lifts of 1,000 trials and the null's trials, took 2 h 8 min and
# 2 h 35 min on 64 cores (jobs 1002822 and 1002823, 2026-11-14). 8 hours allows for slower cores.
set -euo pipefail

cd "${SPHRAGIS_CHECKOUT:-$HOME/ajsoftworks/sphragis}"
source sphragis/experiment/cluster-env.sh

ORG="${ORG:-openstack}"
# SIMULATION: the partition-sensitivity file the report was read under, which names the result;
# PILOT: the pilot it calibrated on, which a likelihood simulation's pool is rebuilt from.
SIMULATION="${SIMULATION:?set SIMULATION to the simulation the report was read under}"
# CHAINS=1: a simulation by relation chain (OpenStack, Wikimedia, Qt), from the frozen chain file it
# drew. The script refuses a simulation by chain without it, and one by change with it.
CHAIN_ARGS=()
case "${CHAINS:-0}" in
  1) CHAIN_ARGS=(--chains "datasets/results/relation-chains-$ORG.json") ;;
  0) ;;
  *) echo "CHAINS must be 0 or 1, not $CHAINS" >&2; exit 1 ;;
esac
SIMULATION_NAME="$(basename "$SIMULATION" .json)"
claim_result OUT "$SPHRAGIS_RESULTS/power-at-size-${SIMULATION_NAME#partition-sensitivity-}$RESULT_SUFFIX.json"
uv run --no-sync python scripts/power_at_size.py \
  --report "${REPORT:?set REPORT to the test-window report of ORG}" \
  --simulation "$SIMULATION" \
  --pilot "${PILOT:?set PILOT to the pilot the simulation calibrated on}" \
  ${PLACEBO:+--placebo "$PLACEBO"} \
  --corpus "${CORPUS_WINDOWS:?set CORPUS_WINDOWS to the corpus root}" \
  --admissible "datasets/results/admissible-partitions-$ORG.json" \
  ${CHAIN_ARGS[@]+"${CHAIN_ARGS[@]}"} \
  --workers "$(nproc)" \
  --out "$OUT"
