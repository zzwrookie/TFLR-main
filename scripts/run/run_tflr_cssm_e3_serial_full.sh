#!/usr/bin/env bash
set -euo pipefail

# Serial full E3 validation for the unified TFLR-CSSM entry point.
# This script runs one dataset at a time and keeps per-dataset logs.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DEFAULT_PYTHON="/home/zhanzhongwei/.conda/envs/clad/bin/python"
if [[ -x "${DEFAULT_PYTHON}" ]]; then
  PYTHON_BIN="${PYTHON_BIN:-${DEFAULT_PYTHON}}"
else
  PYTHON_BIN="${PYTHON_BIN:-python}"
fi
export PYTHONUNBUFFERED="${PYTHONUNBUFFERED:-1}"

DATASETS="${DATASETS:-CLEARSCOPE_E3 CADETS_E3 THEIA_E3}"
OUT_SUFFIX="${OUT_SUFFIX:-TFLR_CSSM_TAIL_RANK8_FULL}"
LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs/cssm_e3_full}"
STOP_ON_FAIL="${STOP_ON_FAIL:-1}"
SKIP_EXISTING="${SKIP_EXISTING:-0}"
mkdir -p "${LOG_DIR}"

export CLAD_DB_HOST="${CLAD_DB_HOST:-localhost}"
export CLAD_DB_USER="${CLAD_DB_USER:-postgres}"
: "${CLAD_DB_PASSWORD:?Set CLAD_DB_PASSWORD in the environment before running.}"
export CLAD_DB_PASSWORD
export CLAD_DB_PORT="${CLAD_DB_PORT:-5433}"
export CLAD_SUBJECT_NODE_TABLE="${CLAD_SUBJECT_NODE_TABLE:-subject_node_table}"
export CLAD_EVENT_PAYLOAD_STYLE="${CLAD_EVENT_PAYLOAD_STYLE:-semantic_compact}"
export CLAD_PROCESS_SUMMARY_MAX_TOKENS="${CLAD_PROCESS_SUMMARY_MAX_TOKENS:-8}"
export CLAD_FILE_SUMMARY_MAX_TOKENS="${CLAD_FILE_SUMMARY_MAX_TOKENS:-4}"
export CLAD_NETFLOW_SUMMARY_MAX_TOKENS="${CLAD_NETFLOW_SUMMARY_MAX_TOKENS:-2}"
export CLAD_UNKNOWN_SUMMARY_MAX_TOKENS="${CLAD_UNKNOWN_SUMMARY_MAX_TOKENS:-4}"

is_true() {
  case "${1:-0}" in
    1|true|TRUE|yes|YES|on|ON) return 0 ;;
    *) return 1 ;;
  esac
}

run_one_dataset() {
  local dataset="$1"
  local out_tag="${dataset}_${OUT_SUFFIX}"
  local result_dir="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}/${out_tag}"
  local log_path="${LOG_DIR}/${out_tag}.log"
  local result_args=()
  local extra_args=()

  if [[ -n "${RESULT_ROOT:-}" ]]; then
    result_args+=(--result_dir "${result_dir}")
  fi
  if is_true "${SKIP_EXISTING}" && [[ -s "${result_dir}/eval_tflr_lowrank.json" ]]; then
    echo "[skip] ${dataset}: existing ${result_dir}/eval_tflr_lowrank.json"
    return 0
  fi
  if is_true "${INCLUDE_BIGRAMS:-0}"; then
    extra_args+=(--include_bigrams)
  fi
  if is_true "${UNDIRECTED_PROPAGATION:-0}"; then
    extra_args+=(--undirected_propagation)
  fi
  if is_true "${NODE_POSTPROCESS_CACHE_ENABLED:-0}"; then
    extra_args+=(--node_postprocess_cache_enabled)
  fi
  if [[ -n "${NODE_POSTPROCESS_CACHE_PATH:-}" ]]; then
    extra_args+=(--node_postprocess_cache_path "${NODE_POSTPROCESS_CACHE_PATH}")
  fi
  if is_true "${PRECOMPUTE_CACHE_ENABLED:-0}"; then
    extra_args+=(--precompute_cache_enabled)
  fi
  if [[ -n "${PRECOMPUTE_CACHE_MODE:-}" ]]; then
    extra_args+=(--precompute_cache_mode "${PRECOMPUTE_CACHE_MODE}")
  fi
  if [[ -n "${PRECOMPUTE_CACHE_PATH:-}" ]]; then
    extra_args+=(--precompute_cache_path "${PRECOMPUTE_CACHE_PATH}")
  fi
  if is_true "${PRECOMPUTE_CACHE_STRICT:-0}"; then
    extra_args+=(--precompute_cache_strict)
  fi

  echo "================================================================"
  echo "[start] dataset=${dataset}"
  echo "[start] out_tag=${out_tag}"
  echo "[start] log=${log_path}"
  echo "[start] result_dir=${result_dir}"
  echo "[start] time=$(date '+%Y-%m-%d %H:%M:%S %Z')"

  set +e
  "${PYTHON_BIN}" "${REPO_ROOT}/scripts/tflr_light/run_tflr_cssm_unified.py" \
    --dataset "${dataset}" \
    --out_tag "${out_tag}" \
    "${result_args[@]}" \
    --rank "${LOW_RANK:-8}" \
    --fetch_size "${FETCH_SIZE:-200000}" \
    --max_train_events "${MAX_TRAIN_EVENTS:-0}" \
    --max_ref_events "${MAX_REF_EVENTS:-0}" \
    --max_test_events "${MAX_TEST_EVENTS:-0}" \
    --weights "${NODE_WEIGHTS:-2.0,1.0,0.0,0.0,0.0,0.5,1.5,1.0,0.5,1.0,0.15,0.15,0.5,1.0}" \
    --score_clip "${SCORE_CLIP:-12.0}" \
    --event_threshold_quantile "${EVENT_THRESHOLD_QUANTILE:-0.999}" \
    --prop_threshold_quantile "${PROP_THRESHOLD_QUANTILE:-0.999}" \
    --prop_decay_sec "${PROP_DECAY_SEC:-3600}" \
    --prop_boost "${PROP_BOOST:-0.95}" \
    --prop_update_threshold_ratio "${PROP_UPDATE_THRESHOLD_RATIO:-1.0}" \
    --node_count_weight "${NODE_COUNT_WEIGHT:-0.75}" \
    --node_sum_weight "${NODE_SUM_WEIGHT:-0.15}" \
    --node_soft_cap "${NODE_SOFT_CAP:-8.0}" \
    --backtrack_hops "${BACKTRACK_HOPS:-0}" \
    --backtrack_boost "${BACKTRACK_BOOST:-0.85}" \
    --backtrack_decay_sec "${BACKTRACK_DECAY_SEC:-3600}" \
    --backtrack_min_score_ratio "${BACKTRACK_MIN_SCORE_RATIO:-1.0}" \
    --global_decay_sec "${GLOBAL_DECAY_SEC:-1800}" \
    --global_boost "${GLOBAL_BOOST:-0.0}" \
    --compact_chain_slots "${COMPACT_CHAIN_SLOTS:-3}" \
    --compact_chain_decay_sec "${COMPACT_CHAIN_DECAY_SEC:-3600}" \
    --compact_chain_update_ratio "${COMPACT_CHAIN_UPDATE_RATIO:-0.9}" \
    --compact_chain_min_diversity "${COMPACT_CHAIN_MIN_DIVERSITY:-2}" \
    --compact_chain_support_cap "${COMPACT_CHAIN_SUPPORT_CAP:-8.0}" \
    --compact_chain_support_weight "${COMPACT_CHAIN_SUPPORT_WEIGHT:-0.35}" \
    --compact_chain_diversity_weight "${COMPACT_CHAIN_DIVERSITY_WEIGHT:-0.45}" \
    --compact_chain_neighbor_weight "${COMPACT_CHAIN_NEIGHBOR_WEIGHT:-0.65}" \
    --compact_chain_score_weight "${COMPACT_CHAIN_SCORE_WEIGHT:-1.0}" \
    --compact_chain_bonus_cap "${COMPACT_CHAIN_BONUS_CAP:-3.0}" \
    --chain_profile_score_weight "${CHAIN_PROFILE_SCORE_WEIGHT:-0.5}" \
    --chain_profile_clip "${CHAIN_PROFILE_CLIP:-8.0}" \
    --chain_profile_score_mode "${CHAIN_PROFILE_SCORE_MODE:-z}" \
    --chain_profile_memory_slots "${CHAIN_PROFILE_MEMORY_SLOTS:-1}" \
    --chain_profile_association_weight "${CHAIN_PROFILE_ASSOCIATION_WEIGHT:-0.0}" \
    --compact_malicious_chain_weight "${COMPACT_MALICIOUS_CHAIN_WEIGHT:-1.20}" \
    --causal_episode_min_event_tail "${CAUSAL_EPISODE_MIN_EVENT_TAIL:-1.0}" \
    --causal_episode_min_chain "${CAUSAL_EPISODE_MIN_CHAIN:-1.0}" \
    --causal_episode_min_assoc "${CAUSAL_EPISODE_MIN_ASSOC:-1.0}" \
    --causal_episode_min_families "${CAUSAL_EPISODE_MIN_FAMILIES:-2}" \
    --adaptive_memory_min_count "${ADAPTIVE_MEMORY_MIN_COUNT:-3}" \
    --adaptive_memory_fit_alpha "${ADAPTIVE_MEMORY_FIT_ALPHA:-0.05}" \
    --adaptive_memory_update_alpha "${ADAPTIVE_MEMORY_UPDATE_ALPHA:-0.02}" \
    --adaptive_memory_weight "${ADAPTIVE_MEMORY_WEIGHT:-0.60}" \
    --adaptive_memory_clip "${ADAPTIVE_MEMORY_CLIP:-8.0}" \
    --adaptive_memory_calibration_mode "${ADAPTIVE_MEMORY_CALIBRATION_MODE:-tail}" \
    --adaptive_memory_update_tail_max "${ADAPTIVE_MEMORY_UPDATE_TAIL_MAX:-0.35}" \
    --adaptive_memory_update_assoc_z_max "${ADAPTIVE_MEMORY_UPDATE_ASSOC_Z_MAX:-0.50}" \
    --adaptive_memory_quarantine_tail_min "${ADAPTIVE_MEMORY_QUARANTINE_TAIL_MIN:-1.0}" \
    --adaptive_memory_quarantine_assoc_z_min "${ADAPTIVE_MEMORY_QUARANTINE_ASSOC_Z_MIN:-3.0}" \
    --node_rerank_weight "${NODE_RERANK_WEIGHT:-0.75}" \
    --node_rerank_penalty_weight "${NODE_RERANK_PENALTY_WEIGHT:-0.85}" \
    --node_rerank_margin "${NODE_RERANK_MARGIN:-1.0}" \
    --node_rerank_clip "${NODE_RERANK_CLIP:-8.0}" \
    --node_rerank_calibration_mode "${NODE_RERANK_CALIBRATION_MODE:-tail}" \
    --node_rerank_high_activity_weight "${NODE_RERANK_HIGH_ACTIVITY_WEIGHT:-0.20}" \
    --node_rerank_high_activity_margin "${NODE_RERANK_HIGH_ACTIVITY_MARGIN:-0.5}" \
    --node_rerank_high_activity_cap "${NODE_RERANK_HIGH_ACTIVITY_CAP:-2.0}" \
    --node_rerank_mode "${NODE_RERANK_MODE:-additive}" \
    --node_rerank_feature_weights "${NODE_RERANK_FEATURE_WEIGHTS:-0.60,0.10,0.10,0.80,0.90,0.15,0.30,0.90,0.50,1.00,1.20}" \
    --online_node_alert_threshold "${ONLINE_NODE_ALERT_THRESHOLD:--1.0}" \
    --online_node_alert_threshold_quantile "${ONLINE_NODE_ALERT_THRESHOLD_QUANTILE:-0.999}" \
    --online_node_risk_decay_sec "${ONLINE_NODE_RISK_DECAY_SEC:-3600}" \
    --risk_decay "${RISK_DECAY:--1.0}" \
    --active_node_budget "${ACTIVE_NODE_BUDGET:-200000}" \
    --node_state_ttl_sec "${NODE_STATE_TTL_SEC:-86400}" \
    --online_node_activity_weight "${ONLINE_NODE_ACTIVITY_WEIGHT:-0.20}" \
    --online_node_activity_margin "${ONLINE_NODE_ACTIVITY_MARGIN:-0.50}" \
    --online_node_activity_cap "${ONLINE_NODE_ACTIVITY_CAP:-2.0}" \
    --node_rank_mode "${NODE_RANK_MODE:-intrinsic_first}" \
    --node_intrinsic_support_weight "${NODE_INTRINSIC_SUPPORT_WEIGHT:-0.80}" \
    --node_intrinsic_tie_weight "${NODE_INTRINSIC_TIE_WEIGHT:-0.05}" \
    --node_intrinsic_tie_cap "${NODE_INTRINSIC_TIE_CAP:-1.0}" \
    --profiling_interval_events "${PROFILING_INTERVAL_EVENTS:-0}" \
    --topk_values "${TOPK_VALUES:-100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,12000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,35000,40000,50000}" \
    "${extra_args[@]}" \
    2>&1 | tee "${log_path}"
  local status="${PIPESTATUS[0]}"
  set -e
  if [[ "${status}" -ne 0 ]]; then
    echo "[fail] dataset=${dataset} status=${status} time=$(date '+%Y-%m-%d %H:%M:%S %Z')"
    return "${status}"
  fi

  echo "[done] dataset=${dataset} time=$(date '+%Y-%m-%d %H:%M:%S %Z')"
}

echo "[config] python=${PYTHON_BIN}"
echo "[config] datasets=${DATASETS}"
echo "[config] out_suffix=${OUT_SUFFIX}"
echo "[config] log_dir=${LOG_DIR}"
echo "[config] stop_on_fail=${STOP_ON_FAIL} skip_existing=${SKIP_EXISTING}"

for dataset in ${DATASETS}; do
  set +e
  run_one_dataset "${dataset}"
  status="$?"
  set -e
  if [[ "${status}" -eq 0 ]]; then
    continue
  fi
  echo "[error] dataset=${dataset} failed with status=${status}"
  if is_true "${STOP_ON_FAIL}"; then
    exit "${status}"
  fi
done

echo "[all_done] time=$(date '+%Y-%m-%d %H:%M:%S %Z')"
