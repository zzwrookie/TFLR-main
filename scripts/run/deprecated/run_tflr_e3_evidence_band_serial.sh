#!/usr/bin/env bash
set -euo pipefail

# Deprecated 2026-05-07:
# EVIDENCE_BAND_FULL failed to become the unified E3 method. This runner is
# kept only for historical ablation reproduction and is not a main entry point.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DATASETS="${DATASETS:-CLEARSCOPE_E3 CADETS_E3 THEIA_E3}"
OUT_SUFFIX="${OUT_SUFFIX:-TFLR_EVIDENCE_BAND_FULL}"
LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs}"
STOP_ON_FAIL="${STOP_ON_FAIL:-1}"

mkdir -p "${LOG_DIR}"

export PYTHON_BIN="${PYTHON_BIN:-python}"
export EVIDENCE_BAND_GATE_ENABLED="${EVIDENCE_BAND_GATE_ENABLED:-1}"
export MID_RANK_GATE_ENABLED="${MID_RANK_GATE_ENABLED:-0}"
export LOCAL_CLOSURE_ENABLED="${LOCAL_CLOSURE_ENABLED:-0}"
export SNC_ENABLED="${SNC_ENABLED:-0}"
export ADAPTIVE_MEMORY_ENABLED="${ADAPTIVE_MEMORY_ENABLED:-1}"
export COMPACT_MALICIOUS_CHAIN_ENABLED="${COMPACT_MALICIOUS_CHAIN_ENABLED:-1}"
export NODE_RANK_MODE="${NODE_RANK_MODE:-intrinsic_first}"
export TOPK_VALUES="${TOPK_VALUES:-100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,12000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,35000,40000,50000}"

echo "[TFLR-E3-Serial] datasets=${DATASETS}"
echo "[TFLR-E3-Serial] out_suffix=${OUT_SUFFIX}"
echo "[TFLR-E3-Serial] log_dir=${LOG_DIR}"
echo "[TFLR-E3-Serial] python=${PYTHON_BIN}"
echo "[TFLR-E3-Serial] unified_config: evidence_band=${EVIDENCE_BAND_GATE_ENABLED} mid_rank=${MID_RANK_GATE_ENABLED} local_closure=${LOCAL_CLOSURE_ENABLED} snc=${SNC_ENABLED} adaptive=${ADAPTIVE_MEMORY_ENABLED} compact_malicious_chain=${COMPACT_MALICIOUS_CHAIN_ENABLED} rank_mode=${NODE_RANK_MODE}"

failures=0
for dataset in ${DATASETS}; do
  out_tag="${dataset}_${OUT_SUFFIX}"
  log_name="$(printf '%s' "${out_tag}" | tr '[:upper:]' '[:lower:]').log"
  log_path="${LOG_DIR}/${log_name}"
  echo "[TFLR-E3-Serial] start dataset=${dataset} out_tag=${out_tag} log=${log_path}"
  start_epoch="$(date +%s)"
  if bash "${REPO_ROOT}/scripts/run/run_tflr_light_theia.sh" "${dataset}" "${out_tag}" > "${log_path}" 2>&1; then
    end_epoch="$(date +%s)"
    echo "[TFLR-E3-Serial] done dataset=${dataset} seconds=$((end_epoch - start_epoch))"
    tail -n 20 "${log_path}" || true
  else
    status=$?
    end_epoch="$(date +%s)"
    failures=$((failures + 1))
    echo "[TFLR-E3-Serial] FAILED dataset=${dataset} status=${status} seconds=$((end_epoch - start_epoch)) log=${log_path}" >&2
    tail -n 80 "${log_path}" >&2 || true
    if [[ "${STOP_ON_FAIL}" == "1" || "${STOP_ON_FAIL}" == "true" ]]; then
      exit "${status}"
    fi
  fi
done

if [[ "${failures}" -gt 0 ]]; then
  echo "[TFLR-E3-Serial] completed with failures=${failures}" >&2
  exit 1
fi

echo "[TFLR-E3-Serial] all datasets completed"
