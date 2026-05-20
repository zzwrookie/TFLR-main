#!/usr/bin/env bash
set -euo pipefail

# Deprecated 2026-05-12:
# SNC_UNIFIED_FULL produced a useful CLEARSCOPE low-rank diagnostic but
# regressed CADETS/THEIA and is not a deployment or unified-mainline runner.
# Keep this only for historical ablation reproduction.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

export PYTHON_BIN="${PYTHON_BIN:-python}"
export SNC_ENABLED="${SNC_ENABLED:-1}"
export MID_RANK_GATE_ENABLED="${MID_RANK_GATE_ENABLED:-1}"
export ADAPTIVE_MEMORY_ENABLED="${ADAPTIVE_MEMORY_ENABLED:-1}"
export COMPACT_MALICIOUS_CHAIN_ENABLED="${COMPACT_MALICIOUS_CHAIN_ENABLED:-1}"
export NODE_RANK_MODE="${NODE_RANK_MODE:-intrinsic_first}"
export TOPK_VALUES="${TOPK_VALUES:-100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,12000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,35000,40000,50000}"

# TFLR-SNC unified, dataset-independent defaults. These are not selected from
# test labels or test rankings; full outputs must be checked for non-regression
# before promoting SNC to the documented best method.
export SNC_DECAY_SEC="${SNC_DECAY_SEC:-3600}"
export SNC_UPDATE_MIN_SUPPORT="${SNC_UPDATE_MIN_SUPPORT:-0.75}"
export SNC_UPDATE_MIN_ASSOC_Z="${SNC_UPDATE_MIN_ASSOC_Z:-0.75}"
export SNC_CALIBRATION_MODE="${SNC_CALIBRATION_MODE:-tail}"
export SNC_CALIBRATION_KNOTS="${SNC_CALIBRATION_KNOTS:-256}"
export SNC_CLIP="${SNC_CLIP:-8.0}"
export SNC_WEIGHT="${SNC_WEIGHT:-0.25}"
export SNC_BOOST_CAP="${SNC_BOOST_CAP:-0.75}"
export SNC_PENALTY_WEIGHT="${SNC_PENALTY_WEIGHT:-0.15}"
export SNC_PENALTY_CAP="${SNC_PENALTY_CAP:-0.75}"
export SNC_CANDIDATE_START_TOPK="${SNC_CANDIDATE_START_TOPK:-1000}"
export SNC_CANDIDATE_END_TOPK="${SNC_CANDIDATE_END_TOPK:-5000}"
export SNC_MIN_CLUSTER_Z="${SNC_MIN_CLUSTER_Z:-1.0}"
export SNC_MIN_OBJECT_Z="${SNC_MIN_OBJECT_Z:-0.5}"
export SNC_MIN_DIVERSITY_Z="${SNC_MIN_DIVERSITY_Z:-0.5}"
export SNC_HIGH_COUNT_PENALTY_MIN="${SNC_HIGH_COUNT_PENALTY_MIN:-512.0}"
export SNC_BENIGN_UPDATE_PENALTY_MIN="${SNC_BENIGN_UPDATE_PENALTY_MIN:-8.0}"
export SNC_BENIGN_UPDATE_WEIGHT="${SNC_BENIGN_UPDATE_WEIGHT:-0.20}"

mkdir -p "${REPO_ROOT}/logs"

run_one() {
  local dataset="$1"
  local tag="$2"
  echo "[$(date -u '+%Y-%m-%d %H:%M:%S UTC')] start ${dataset} -> ${tag}"
  bash "${REPO_ROOT}/scripts/run/run_tflr_light_theia.sh" "${dataset}" "${tag}"
  echo "[$(date -u '+%Y-%m-%d %H:%M:%S UTC')] done ${dataset} -> ${tag}"
}

run_one "CLEARSCOPE_E3" "CLEARSCOPE_E3_TFLR_SNC_UNIFIED_FULL"
run_one "CADETS_E3" "CADETS_E3_TFLR_SNC_UNIFIED_FULL"
run_one "THEIA_E3" "THEIA_E3_TFLR_SNC_UNIFIED_FULL"

echo "[$(date -u '+%Y-%m-%d %H:%M:%S UTC')] all SNC unified runs finished"
