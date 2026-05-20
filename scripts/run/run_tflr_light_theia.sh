#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python}"
DATASET_ARG="${1:-${DATASET:-THEIA_E3}}"

case "${DATASET_ARG}" in
  THEIA_E3)
    DEFAULT_OUT_TAG="THEIA_E3_TFLR_LOW_RANK"
    ;;
  *)
    DEFAULT_OUT_TAG="${DATASET_ARG}_TFLR_LOW_RANK"
    ;;
esac

OUT_TAG_ARG="${2:-${OUT_TAG:-${DEFAULT_OUT_TAG}}}"
DEFAULT_SUBJECT_NODE_TABLE="subject_node_table"
EXTRA_ARGS=()
MID_RANK_GATE_ENABLED="${MID_RANK_GATE_ENABLED:-0}"
ADAPTIVE_MEMORY_ENABLED="${ADAPTIVE_MEMORY_ENABLED:-1}"
ADAPTIVE_MEMORY_CALIBRATION_MODE="${ADAPTIVE_MEMORY_CALIBRATION_MODE:-tail}"
ADAPTIVE_MEMORY_CALIBRATION_KNOTS="${ADAPTIVE_MEMORY_CALIBRATION_KNOTS:-256}"
COMPACT_MALICIOUS_CHAIN_ENABLED="${COMPACT_MALICIOUS_CHAIN_ENABLED:-1}"
EVIDENCE_BAND_GATE_ENABLED="${EVIDENCE_BAND_GATE_ENABLED:-0}"
if [[ "${INCLUDE_BIGRAMS:-0}" == "1" || "${INCLUDE_BIGRAMS:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--include_bigrams)
fi
if [[ "${UNDIRECTED_PROPAGATION:-0}" == "1" || "${UNDIRECTED_PROPAGATION:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--undirected_propagation)
fi
if [[ "${CHAIN_ENABLED:-0}" == "1" || "${CHAIN_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--compact_chain_enabled)
fi
if [[ "${CHAIN_PROFILE_ENABLED:-0}" == "1" || "${CHAIN_PROFILE_ENABLED:-false}" == "true" || "${COMPACT_MALICIOUS_CHAIN_ENABLED:-0}" == "1" || "${COMPACT_MALICIOUS_CHAIN_ENABLED:-false}" == "true" || "${ADAPTIVE_MEMORY_ENABLED:-0}" == "1" || "${ADAPTIVE_MEMORY_ENABLED:-false}" == "true" || "${EVIDENCE_BAND_GATE_ENABLED:-0}" == "1" || "${EVIDENCE_BAND_GATE_ENABLED:-false}" == "true" || "${MID_RANK_GATE_ENABLED:-0}" == "1" || "${MID_RANK_GATE_ENABLED:-false}" == "true" || "${LOCAL_CLOSURE_ENABLED:-0}" == "1" || "${LOCAL_CLOSURE_ENABLED:-false}" == "true" || "${SNC_ENABLED:-0}" == "1" || "${SNC_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--chain_profile_enabled)
fi
if [[ "${CHAIN_PROFILE_REQUIRE_TRANSITION:-0}" == "1" || "${CHAIN_PROFILE_REQUIRE_TRANSITION:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--chain_profile_require_transition)
fi
if [[ "${NODE_RERANK_ENABLED:-0}" == "1" || "${NODE_RERANK_ENABLED:-false}" == "true" || "${NODE_HARD_GATE_ENABLED:-0}" == "1" || "${NODE_HARD_GATE_ENABLED:-false}" == "true" || "${EVIDENCE_BAND_GATE_ENABLED:-0}" == "1" || "${EVIDENCE_BAND_GATE_ENABLED:-false}" == "true" || "${MID_RANK_GATE_ENABLED:-0}" == "1" || "${MID_RANK_GATE_ENABLED:-false}" == "true" || "${LOCAL_CLOSURE_ENABLED:-0}" == "1" || "${LOCAL_CLOSURE_ENABLED:-false}" == "true" || "${SNC_ENABLED:-0}" == "1" || "${SNC_ENABLED:-false}" == "true" || "${COMPACT_MALICIOUS_CHAIN_ENABLED:-0}" == "1" || "${COMPACT_MALICIOUS_CHAIN_ENABLED:-false}" == "true" || "${NODE_RANK_MODE:-score}" == "intrinsic_first" ]]; then
  EXTRA_ARGS+=(--node_rerank_enabled)
fi
if [[ "${NODE_HARD_GATE_ENABLED:-0}" == "1" || "${NODE_HARD_GATE_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--node_hard_gate_enabled)
fi
if [[ "${NODE_POSTPROCESS_CACHE_ENABLED:-0}" == "1" || "${NODE_POSTPROCESS_CACHE_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--node_postprocess_cache_enabled)
  if [[ -n "${NODE_POSTPROCESS_CACHE_PATH:-}" ]]; then
    EXTRA_ARGS+=(--node_postprocess_cache_path "${NODE_POSTPROCESS_CACHE_PATH}")
  fi
fi
if [[ "${DIRECT_LOWRANK_ENABLED:-0}" == "1" || "${DIRECT_LOWRANK_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--direct_lowrank_enabled)
fi
if [[ "${ONLINE_NODE_ALERTS_ENABLED:-0}" == "1" || "${ONLINE_NODE_ALERTS_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--online_node_alerts_enabled)
  if [[ -n "${ONLINE_NODE_ALERTS_PATH:-}" ]]; then
    EXTRA_ARGS+=(--online_node_alerts_path "${ONLINE_NODE_ALERTS_PATH}")
  fi
fi
if [[ "${COMPACT_MALICIOUS_CHAIN_ENABLED:-0}" == "1" || "${COMPACT_MALICIOUS_CHAIN_ENABLED:-false}" == "true" || "${LOCAL_CLOSURE_ENABLED:-0}" == "1" || "${LOCAL_CLOSURE_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--compact_malicious_chain_enabled)
fi
if [[ "${ADAPTIVE_MEMORY_ENABLED:-0}" == "1" || "${ADAPTIVE_MEMORY_ENABLED:-false}" == "true" || "${EVIDENCE_BAND_GATE_ENABLED:-0}" == "1" || "${EVIDENCE_BAND_GATE_ENABLED:-false}" == "true" || "${MID_RANK_GATE_ENABLED:-0}" == "1" || "${MID_RANK_GATE_ENABLED:-false}" == "true" || "${LOCAL_CLOSURE_ENABLED:-0}" == "1" || "${LOCAL_CLOSURE_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--adaptive_memory_enabled)
fi
if [[ "${EVIDENCE_BAND_GATE_ENABLED:-0}" == "1" || "${EVIDENCE_BAND_GATE_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--evidence_band_gate_enabled)
fi
if [[ "${MID_RANK_GATE_ENABLED:-0}" == "1" || "${MID_RANK_GATE_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--mid_rank_gate_enabled)
fi
if [[ "${LOCAL_CLOSURE_ENABLED:-0}" == "1" || "${LOCAL_CLOSURE_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--local_closure_enabled)
fi
if [[ "${SNC_ENABLED:-0}" == "1" || "${SNC_ENABLED:-false}" == "true" ]]; then
  EXTRA_ARGS+=(--snc_enabled)
fi

export CLAD_DB_HOST="${CLAD_DB_HOST:-localhost}"
export CLAD_DB_USER="${CLAD_DB_USER:-postgres}"
: "${CLAD_DB_PASSWORD:?Set CLAD_DB_PASSWORD in the environment before running.}"
export CLAD_DB_PASSWORD
export CLAD_DB_PORT="${CLAD_DB_PORT:-5433}"
export CLAD_SUBJECT_NODE_TABLE="${CLAD_SUBJECT_NODE_TABLE:-${DEFAULT_SUBJECT_NODE_TABLE}}"
export CLAD_EVENT_PAYLOAD_STYLE="${CLAD_EVENT_PAYLOAD_STYLE:-semantic_compact}"
export CLAD_PROCESS_SUMMARY_MAX_TOKENS="${CLAD_PROCESS_SUMMARY_MAX_TOKENS:-8}"
export CLAD_FILE_SUMMARY_MAX_TOKENS="${CLAD_FILE_SUMMARY_MAX_TOKENS:-4}"
export CLAD_NETFLOW_SUMMARY_MAX_TOKENS="${CLAD_NETFLOW_SUMMARY_MAX_TOKENS:-2}"
export CLAD_UNKNOWN_SUMMARY_MAX_TOKENS="${CLAD_UNKNOWN_SUMMARY_MAX_TOKENS:-4}"

"${PYTHON_BIN}" "${REPO_ROOT}/scripts/tflr_light/run_tflr_light_db_lowrank.py" \
  --dataset "${DATASET_ARG}" \
  --out_tag "${OUT_TAG_ARG}" \
  --latent_dim "${LATENT_DIM:-32}" \
  --rank "${LOW_RANK:-8}" \
  --max_tokens "${MAX_TOKENS:-12}" \
  --vector_cache_size "${VECTOR_CACHE_SIZE:-200000}" \
  --semantic_buckets "${SEMANTIC_BUCKETS:-131072}" \
  --identity_buckets "${IDENTITY_BUCKETS:-131072}" \
  --fetch_size "${FETCH_SIZE:-200000}" \
  --max_train_samples "${MAX_TRAIN_SAMPLES:-300000}" \
  --max_train_events "${MAX_TRAIN_EVENTS:-0}" \
  --max_ref_events "${MAX_REF_EVENTS:-0}" \
  --max_test_events "${MAX_TEST_EVENTS:-0}" \
  --ridge_lambda "${RIDGE_LAMBDA:-0.01}" \
  --direct_lowrank_iters "${DIRECT_LOWRANK_ITERS:-5}" \
  --direct_lowrank_l2 "${DIRECT_LOWRANK_L2:-0.01}" \
  --weights "${NODE_WEIGHTS:-2.0,1.0,0.0,0.0,0.0,0.5,1.5,1.0,0.5,1.0,0.15,0.15,0.5,1.0}" \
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
  --chain_profile_buckets "${CHAIN_PROFILE_BUCKETS:-65536}" \
  --chain_profile_score_weight "${CHAIN_PROFILE_SCORE_WEIGHT:-0.5}" \
  --chain_profile_clip "${CHAIN_PROFILE_CLIP:-8.0}" \
  --chain_profile_score_mode "${CHAIN_PROFILE_SCORE_MODE:-z}" \
  --chain_profile_calibration_knots "${CHAIN_PROFILE_CALIBRATION_KNOTS:-256}" \
  --chain_profile_memory_slots "${CHAIN_PROFILE_MEMORY_SLOTS:-1}" \
  --chain_profile_association_weight "${CHAIN_PROFILE_ASSOCIATION_WEIGHT:-0.0}" \
  --compact_malicious_chain_weight "${COMPACT_MALICIOUS_CHAIN_WEIGHT:-1.20}" \
  --adaptive_memory_buckets "${ADAPTIVE_MEMORY_BUCKETS:-1024}" \
  --adaptive_memory_min_count "${ADAPTIVE_MEMORY_MIN_COUNT:-3}" \
  --adaptive_memory_fit_alpha "${ADAPTIVE_MEMORY_FIT_ALPHA:-0.05}" \
  --adaptive_memory_update_alpha "${ADAPTIVE_MEMORY_UPDATE_ALPHA:-0.02}" \
  --adaptive_memory_weight "${ADAPTIVE_MEMORY_WEIGHT:-0.60}" \
  --adaptive_memory_clip "${ADAPTIVE_MEMORY_CLIP:-8.0}" \
  --adaptive_memory_calibration_mode "${ADAPTIVE_MEMORY_CALIBRATION_MODE:-tail}" \
  --adaptive_memory_calibration_knots "${ADAPTIVE_MEMORY_CALIBRATION_KNOTS:-256}" \
  --adaptive_memory_update_tail_max "${ADAPTIVE_MEMORY_UPDATE_TAIL_MAX:-0.35}" \
  --adaptive_memory_update_assoc_z_max "${ADAPTIVE_MEMORY_UPDATE_ASSOC_Z_MAX:-0.50}" \
  --adaptive_memory_quarantine_tail_min "${ADAPTIVE_MEMORY_QUARANTINE_TAIL_MIN:-1.0}" \
  --adaptive_memory_quarantine_assoc_z_min "${ADAPTIVE_MEMORY_QUARANTINE_ASSOC_Z_MIN:-3.0}" \
  --node_rerank_weight "${NODE_RERANK_WEIGHT:-0.75}" \
  --node_rerank_penalty_weight "${NODE_RERANK_PENALTY_WEIGHT:-0.85}" \
  --node_rerank_margin "${NODE_RERANK_MARGIN:-1.0}" \
  --node_rerank_clip "${NODE_RERANK_CLIP:-8.0}" \
  --node_rerank_calibration_mode "${NODE_RERANK_CALIBRATION_MODE:-tail}" \
  --node_rerank_calibration_knots "${NODE_RERANK_CALIBRATION_KNOTS:-256}" \
  --node_rerank_high_activity_weight "${NODE_RERANK_HIGH_ACTIVITY_WEIGHT:-0.20}" \
  --node_rerank_high_activity_margin "${NODE_RERANK_HIGH_ACTIVITY_MARGIN:-0.5}" \
  --node_rerank_high_activity_cap "${NODE_RERANK_HIGH_ACTIVITY_CAP:-2.0}" \
  --node_rerank_mode "${NODE_RERANK_MODE:-additive}" \
  --node_rerank_feature_weights "${NODE_RERANK_FEATURE_WEIGHTS:-0.60,0.10,0.10,0.80,0.90,0.15,0.30,0.90,0.50,1.00,1.20}" \
  --online_node_alert_threshold "${ONLINE_NODE_ALERT_THRESHOLD:--1.0}" \
  --online_node_alert_threshold_quantile "${ONLINE_NODE_ALERT_THRESHOLD_QUANTILE:-0.999}" \
  --online_node_risk_decay_sec "${ONLINE_NODE_RISK_DECAY_SEC:-3600}" \
  --risk_decay "${RISK_DECAY:--1.0}" \
  --active_node_budget "${ACTIVE_NODE_BUDGET:-0}" \
  --edge_sketch_size "${EDGE_SKETCH_SIZE:-0}" \
  --chain_sketch_size "${CHAIN_SKETCH_SIZE:-0}" \
  --memory_prototype_count "${MEMORY_PROTOTYPE_COUNT:-0}" \
  --node_state_ttl_sec "${NODE_STATE_TTL_SEC:-0}" \
  --online_node_activity_weight "${ONLINE_NODE_ACTIVITY_WEIGHT:-0.20}" \
  --online_node_activity_margin "${ONLINE_NODE_ACTIVITY_MARGIN:-0.50}" \
  --online_node_activity_cap "${ONLINE_NODE_ACTIVITY_CAP:-2.0}" \
  --node_rank_mode "${NODE_RANK_MODE:-score}" \
  --node_intrinsic_support_weight "${NODE_INTRINSIC_SUPPORT_WEIGHT:-0.80}" \
  --node_intrinsic_tie_weight "${NODE_INTRINSIC_TIE_WEIGHT:-0.05}" \
  --node_intrinsic_tie_cap "${NODE_INTRINSIC_TIE_CAP:-1.0}" \
  --node_hard_gate_min_support_z "${NODE_HARD_GATE_MIN_SUPPORT_Z:-1.0}" \
  --node_hard_gate_min_families "${NODE_HARD_GATE_MIN_FAMILIES:-2}" \
  --node_hard_gate_prop_z "${NODE_HARD_GATE_PROP_Z:-0.5}" \
  --node_hard_gate_penalty_weight "${NODE_HARD_GATE_PENALTY_WEIGHT:-1.0}" \
  --node_hard_gate_cap_margin "${NODE_HARD_GATE_CAP_MARGIN:-0.25}" \
  --evidence_band_calibration_mode "${EVIDENCE_BAND_CALIBRATION_MODE:-tail}" \
  --evidence_band_candidate_local "${EVIDENCE_BAND_CANDIDATE_LOCAL:-1.0}" \
  --evidence_band_candidate_activity "${EVIDENCE_BAND_CANDIDATE_ACTIVITY:-2.0}" \
  --evidence_band_candidate_relation "${EVIDENCE_BAND_CANDIDATE_RELATION:-1.0}" \
  --evidence_band_min_local "${EVIDENCE_BAND_MIN_LOCAL:-0.75}" \
  --evidence_band_min_relation "${EVIDENCE_BAND_MIN_RELATION:-0.75}" \
  --evidence_band_min_assoc "${EVIDENCE_BAND_MIN_ASSOC:-0.75}" \
  --evidence_band_min_semantic "${EVIDENCE_BAND_MIN_SEMANTIC:-0.75}" \
  --evidence_band_min_role "${EVIDENCE_BAND_MIN_ROLE:-0.50}" \
  --evidence_band_min_adaptive "${EVIDENCE_BAND_MIN_ADAPTIVE:-0.50}" \
  --evidence_band_min_families "${EVIDENCE_BAND_MIN_FAMILIES:-3}" \
  --evidence_band_weight "${EVIDENCE_BAND_WEIGHT:-0.45}" \
  --evidence_band_boost_cap "${EVIDENCE_BAND_BOOST_CAP:-0.85}" \
  --evidence_band_penalty_weight "${EVIDENCE_BAND_PENALTY_WEIGHT:-0.55}" \
  --evidence_band_penalty_cap "${EVIDENCE_BAND_PENALTY_CAP:-2.5}" \
  --evidence_band_activity_weight "${EVIDENCE_BAND_ACTIVITY_WEIGHT:-0.35}" \
  --evidence_band_activity_margin "${EVIDENCE_BAND_ACTIVITY_MARGIN:-0.75}" \
  --evidence_band_update_min_count "${EVIDENCE_BAND_UPDATE_MIN_COUNT:-8.0}" \
  --evidence_band_update_weight "${EVIDENCE_BAND_UPDATE_WEIGHT:-0.20}" \
  --evidence_band_update_cap "${EVIDENCE_BAND_UPDATE_CAP:-2.0}" \
  --evidence_band_prop_weight "${EVIDENCE_BAND_PROP_WEIGHT:-0.15}" \
  --evidence_band_prop_cap "${EVIDENCE_BAND_PROP_CAP:-1.0}" \
  --mid_rank_gate_protect_topk "${MID_RANK_GATE_PROTECT_TOPK:-2000}" \
  --mid_rank_gate_end_topk "${MID_RANK_GATE_END_TOPK:-4000}" \
  --mid_rank_gate_min_assoc_z "${MID_RANK_GATE_MIN_ASSOC_Z:-1.0}" \
  --mid_rank_gate_min_relation_z "${MID_RANK_GATE_MIN_RELATION_Z:-1.0}" \
  --mid_rank_gate_min_adaptive_z "${MID_RANK_GATE_MIN_ADAPTIVE_Z:-1.0}" \
  --mid_rank_gate_require_quarantine "${MID_RANK_GATE_REQUIRE_QUARANTINE:-1}" \
  --mid_rank_gate_penalty_weight "${MID_RANK_GATE_PENALTY_WEIGHT:-0.80}" \
  --mid_rank_gate_penalty_cap "${MID_RANK_GATE_PENALTY_CAP:-4.0}" \
  --mid_rank_gate_benign_update_min_count "${MID_RANK_GATE_BENIGN_UPDATE_MIN_COUNT:-8.0}" \
  --mid_rank_gate_benign_update_weight "${MID_RANK_GATE_BENIGN_UPDATE_WEIGHT:-0.20}" \
  --mid_rank_gate_benign_update_cap "${MID_RANK_GATE_BENIGN_UPDATE_CAP:-2.0}" \
  --local_closure_protect_topk "${LOCAL_CLOSURE_PROTECT_TOPK:-1800}" \
  --local_closure_end_topk "${LOCAL_CLOSURE_END_TOPK:-20000}" \
  --local_closure_min_score_z "${LOCAL_CLOSURE_MIN_SCORE_Z:-1.0}" \
  --local_closure_min_families "${LOCAL_CLOSURE_MIN_FAMILIES:-6}" \
  --local_closure_min_assoc_z "${LOCAL_CLOSURE_MIN_ASSOC_Z:-1.0}" \
  --local_closure_min_role_z "${LOCAL_CLOSURE_MIN_ROLE_Z:-1.0}" \
  --local_closure_min_adaptive_z "${LOCAL_CLOSURE_MIN_ADAPTIVE_Z:-1.0}" \
  --local_closure_weight "${LOCAL_CLOSURE_WEIGHT:-0.55}" \
  --local_closure_boost_cap "${LOCAL_CLOSURE_BOOST_CAP:-1.0}" \
  --local_closure_penalty_weight "${LOCAL_CLOSURE_PENALTY_WEIGHT:-0.25}" \
  --local_closure_penalty_cap "${LOCAL_CLOSURE_PENALTY_CAP:-2.0}" \
  --local_closure_prop_penalty_weight "${LOCAL_CLOSURE_PROP_PENALTY_WEIGHT:-0.15}" \
  --local_closure_prop_penalty_cap "${LOCAL_CLOSURE_PROP_PENALTY_CAP:-1.0}" \
  --local_closure_update_min_count "${LOCAL_CLOSURE_UPDATE_MIN_COUNT:-8.0}" \
  --local_closure_update_weight "${LOCAL_CLOSURE_UPDATE_WEIGHT:-0.25}" \
  --local_closure_update_cap "${LOCAL_CLOSURE_UPDATE_CAP:-2.0}" \
  --local_closure_require_quarantine "${LOCAL_CLOSURE_REQUIRE_QUARANTINE:-1}" \
  --snc_decay_sec "${SNC_DECAY_SEC:-3600}" \
  --snc_update_min_support "${SNC_UPDATE_MIN_SUPPORT:-0.75}" \
  --snc_update_min_assoc_z "${SNC_UPDATE_MIN_ASSOC_Z:-0.75}" \
  --snc_calibration_mode "${SNC_CALIBRATION_MODE:-tail}" \
  --snc_calibration_knots "${SNC_CALIBRATION_KNOTS:-256}" \
  --snc_clip "${SNC_CLIP:-8.0}" \
  --snc_weight "${SNC_WEIGHT:-0.25}" \
  --snc_boost_cap "${SNC_BOOST_CAP:-0.75}" \
  --snc_penalty_weight "${SNC_PENALTY_WEIGHT:-0.15}" \
  --snc_penalty_cap "${SNC_PENALTY_CAP:-0.75}" \
  --snc_candidate_start_topk "${SNC_CANDIDATE_START_TOPK:-1000}" \
  --snc_candidate_end_topk "${SNC_CANDIDATE_END_TOPK:-5000}" \
  --snc_min_cluster_z "${SNC_MIN_CLUSTER_Z:-1.0}" \
  --snc_min_object_z "${SNC_MIN_OBJECT_Z:-0.5}" \
  --snc_min_diversity_z "${SNC_MIN_DIVERSITY_Z:-0.5}" \
  --snc_high_count_penalty_min "${SNC_HIGH_COUNT_PENALTY_MIN:-512.0}" \
  --snc_benign_update_penalty_min "${SNC_BENIGN_UPDATE_PENALTY_MIN:-8.0}" \
  --snc_benign_update_weight "${SNC_BENIGN_UPDATE_WEIGHT:-0.20}" \
  --topk_values "${TOPK_VALUES:-100,200,300,400,433,500,700,900,1000,1200,1500,1800,2000,2200,2500,3000,3500,4000,5000,7000,10000,15000,18000,20000,22000,24000,26000,28000,29000,29500,30000,50000}" \
  "${EXTRA_ARGS[@]}"
