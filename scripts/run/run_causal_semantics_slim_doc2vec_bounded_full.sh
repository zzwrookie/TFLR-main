#!/usr/bin/env bash
set -euo pipefail

# CADETS/THEIA full-stream runner for the Doc2Vec residual-only bounded SSPM branch.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DEFAULT_PY="/home/zhanzhongwei/.conda/envs/clad/bin/python"
if [[ -x "${DEFAULT_PY}" ]]; then
    PYTHON_BIN="${PYTHON_BIN:-${DEFAULT_PY}}"
else
    PYTHON_BIN="${PYTHON_BIN:-python}"
fi

export PYTHONUNBUFFERED="${PYTHONUNBUFFERED:-1}"
export CLAD_DB_HOST="${CLAD_DB_HOST:-localhost}"
export CLAD_DB_USER="${CLAD_DB_USER:-postgres}"
export CLAD_DB_PORT="${CLAD_DB_PORT:-5433}"
: "${CLAD_DB_PASSWORD:?Set CLAD_DB_PASSWORD in the environment before running.}"

DATASETS="${DATASETS:-CADETS_E3 THEIA_E3}"
OUT_SUFFIX="${OUT_SUFFIX:-DOC2VEC_RES_ONLY_NOACTION_BOUNDED_FULL}"
RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs/causal_semantics_slim_doc2vec_bounded_full}"
STOP_ON_FAIL="${STOP_ON_FAIL:-1}"
SKIP_EXISTING="${SKIP_EXISTING:-0}"
FETCH_SIZE="${FETCH_SIZE:-100000}"
MAX_TRAIN_EVENTS="${MAX_TRAIN_EVENTS:-0}"
MAX_REF_EVENTS="${MAX_REF_EVENTS:-0}"
MAX_TEST_EVENTS="${MAX_TEST_EVENTS:-0}"
EXPECTED_EVENT_ALERT_BUDGET="${EXPECTED_EVENT_ALERT_BUDGET:-1000}"
EXPECTED_ALERT_HORIZON_EVENTS="${EXPECTED_ALERT_HORIZON_EVENTS:-1200000}"
EVENT_THRESHOLD_MODE="${EVENT_THRESHOLD_MODE:-budget}"
EVENT_THRESHOLD_QUANTILE="${EVENT_THRESHOLD_QUANTILE:-0.999}"
PROGRESS_INTERVAL_EVENTS="${PROGRESS_INTERVAL_EVENTS:-100000}"
DB_STREAM_MODE="${DB_STREAM_MODE:-auto}"
SLIM_SPLIT_OVERRIDE="${SLIM_SPLIT_OVERRIDE:-1}"
EVENT_SCORE_MODE="${EVENT_SCORE_MODE:-res_only}"
SEMANTIC_EMBEDDING_METHOD="${SEMANTIC_EMBEDDING_METHOD:-doc2vec}"
THEIA_NETFLOW_POLICY="${THEIA_NETFLOW_POLICY:-fixed}"
NODE_POOL_SCORE_MODE="${NODE_POOL_SCORE_MODE:-pool_base}"
NODE_POOL_TOPK_VALUES="${NODE_POOL_TOPK_VALUES:-100,200,500,1000,1500,3000,5000,10000,20000,30000}"
COMPAT_IN_MEMORY_OUTPUTS="${COMPAT_IN_MEMORY_OUTPUTS:-0}"
LATENT_DIM="${LATENT_DIM:-64}"
RANK="${RANK:-8}"
SSPM_BATCH_SIZE="${SSPM_BATCH_SIZE:-1024}"
SSPM_LEARNING_RATE="${SSPM_LEARNING_RATE:-0.005}"
SSPM_L2="${SSPM_L2:-0.0001}"
SSPM_EPOCHS="${SSPM_EPOCHS:-100}"
SSPM_EARLY_STOP_MIN_DELTA="${SSPM_EARLY_STOP_MIN_DELTA:-0.0001}"
SSPM_EARLY_STOP_PATIENCE="${SSPM_EARLY_STOP_PATIENCE:-5}"
SSPM_CONTEXT_MODE="${SSPM_CONTEXT_MODE:-no_action}"
SSPM_GLOBAL_CONTEXT_MODE="${SSPM_GLOBAL_CONTEXT_MODE:-no_global}"
ACTION_COUNT="${ACTION_COUNT:-13}"
STATE_MEMORY_MODE="${STATE_MEMORY_MODE:-bounded}"
MAX_EXACT_STATES="${MAX_EXACT_STATES:-100000}"
MIN_INACTIVE_EVENTS="${MIN_INACTIVE_EVENTS:-1000000}"
PROTOTYPE_COUNT="${PROTOTYPE_COUNT:-512}"
PROTOTYPE_UPDATE_ALPHA="${PROTOTYPE_UPDATE_ALPHA:-0.05}"
DOC2VEC_WINDOW="${DOC2VEC_WINDOW:-5}"
DOC2VEC_MIN_COUNT="${DOC2VEC_MIN_COUNT:-1}"
DOC2VEC_DM="${DOC2VEC_DM:-1}"
DOC2VEC_NEGATIVE="${DOC2VEC_NEGATIVE:-5}"
DOC2VEC_EPOCHS="${DOC2VEC_EPOCHS:-20}"
DOC2VEC_WORKERS="${DOC2VEC_WORKERS:-4}"
DOC2VEC_SEED="${DOC2VEC_SEED:-0}"
DOC2VEC_INFER_EPOCHS="${DOC2VEC_INFER_EPOCHS:-20}"
DOC2VEC_INFER_ALPHA="${DOC2VEC_INFER_ALPHA:-0.025}"
CONFIRMED_WEIGHT="${CONFIRMED_WEIGHT:-0.5}"
MAX_RECENT_EVENTS_PER_NODE="${MAX_RECENT_EVENTS_PER_NODE:-32}"
ONLINE_CONFIRM_WINDOW_EVENTS="${ONLINE_CONFIRM_WINDOW_EVENTS:-50000}"
ONLINE_CONFIRM_WINDOW_SECONDS="${ONLINE_CONFIRM_WINDOW_SECONDS:-300}"
PRECOMPUTE_CACHE_MODE="${PRECOMPUTE_CACHE_MODE:-auto}"
PRECOMPUTE_CACHE_DIR="${PRECOMPUTE_CACHE_DIR:-${REPO_ROOT}/outputs/cache/causal_semantics_slim}"
PROCESS_SEMANTICS_CONFIG="${PROCESS_SEMANTICS_CONFIG:-configs/process_semantics.yaml}"
PROCESS_SEMANTIC_AUDIT="${PROCESS_SEMANTIC_AUDIT:-0}"
WRITE_LEGACY_EVAL_ALIAS="${WRITE_LEGACY_EVAL_ALIAS:-0}"
VERBOSE="${VERBOSE:-0}"

mkdir -p "${LOG_DIR}"
overall_status=0

is_true() {
    case "${1:-0}" in
        1|true|TRUE|yes|YES|on|ON) return 0 ;;
        *) return 1 ;;
    esac
}

for DATASET in ${DATASETS}; do
    OUT_TAG="${DATASET}_${OUT_SUFFIX}"
    RESULT_DIR="${RESULT_ROOT}/${OUT_TAG}"
    LOG_PATH="${LOG_DIR}/${OUT_TAG}.log"
    EXTRA_ARGS=()
    if is_true "${SLIM_SPLIT_OVERRIDE}"; then
        EXTRA_ARGS+=(--slim_split_override)
    fi
    if is_true "${COMPAT_IN_MEMORY_OUTPUTS}"; then
        EXTRA_ARGS+=(--compat_in_memory_outputs)
    fi
    if is_true "${PROCESS_SEMANTIC_AUDIT}"; then
        EXTRA_ARGS+=(--process_semantic_audit)
    fi
    if is_true "${WRITE_LEGACY_EVAL_ALIAS}"; then
        EXTRA_ARGS+=(--write_legacy_eval_alias)
    fi
    if is_true "${VERBOSE}"; then
        EXTRA_ARGS+=(--verbose)
    fi
    if is_true "${SKIP_EXISTING}" && [[ -s "${RESULT_DIR}/eval_causal_semantics_slim.json" ]]; then
        echo "===== SKIP ${DATASET} existing ${RESULT_DIR}/eval_causal_semantics_slim.json ====="
        continue
    fi
    echo "===== START ${DATASET} ${OUT_TAG} $(date) ====="
    set +e
    "${PYTHON_BIN}" "${REPO_ROOT}/scripts/tflr_light/causal_semantics_slim.py" \
        --dataset "${DATASET}" \
        --out_tag "${OUT_TAG}" \
        --result_root "${RESULT_ROOT}" \
        --fetch_size "${FETCH_SIZE}" \
        --max_train_events "${MAX_TRAIN_EVENTS}" \
        --max_ref_events "${MAX_REF_EVENTS}" \
        --max_test_events "${MAX_TEST_EVENTS}" \
        --expected_event_alert_budget "${EXPECTED_EVENT_ALERT_BUDGET}" \
        --expected_alert_horizon_events "${EXPECTED_ALERT_HORIZON_EVENTS}" \
        --event_threshold_mode "${EVENT_THRESHOLD_MODE}" \
        --event_threshold_quantile "${EVENT_THRESHOLD_QUANTILE}" \
        --progress_interval_events "${PROGRESS_INTERVAL_EVENTS}" \
        --db_stream_mode "${DB_STREAM_MODE}" \
        --event_score_mode "${EVENT_SCORE_MODE}" \
        --semantic_embedding_method "${SEMANTIC_EMBEDDING_METHOD}" \
        --theia_netflow_policy "${THEIA_NETFLOW_POLICY}" \
        --node_pool_score_mode "${NODE_POOL_SCORE_MODE}" \
        --node_pool_topk_values "${NODE_POOL_TOPK_VALUES}" \
        --latent_dim "${LATENT_DIM}" \
        --rank "${RANK}" \
        --sspm_batch_size "${SSPM_BATCH_SIZE}" \
        --sspm_learning_rate "${SSPM_LEARNING_RATE}" \
        --sspm_l2 "${SSPM_L2}" \
        --sspm_epochs "${SSPM_EPOCHS}" \
        --sspm_early_stop_min_delta "${SSPM_EARLY_STOP_MIN_DELTA}" \
        --sspm_early_stop_patience "${SSPM_EARLY_STOP_PATIENCE}" \
        --sspm_context_mode "${SSPM_CONTEXT_MODE}" \
        --sspm_global_context_mode "${SSPM_GLOBAL_CONTEXT_MODE}" \
        --action_count "${ACTION_COUNT}" \
        --state_memory_mode "${STATE_MEMORY_MODE}" \
        --max_exact_states "${MAX_EXACT_STATES}" \
        --min_inactive_events "${MIN_INACTIVE_EVENTS}" \
        --prototype_count "${PROTOTYPE_COUNT}" \
        --prototype_update_alpha "${PROTOTYPE_UPDATE_ALPHA}" \
        --doc2vec_window "${DOC2VEC_WINDOW}" \
        --doc2vec_min_count "${DOC2VEC_MIN_COUNT}" \
        --doc2vec_dm "${DOC2VEC_DM}" \
        --doc2vec_negative "${DOC2VEC_NEGATIVE}" \
        --doc2vec_epochs "${DOC2VEC_EPOCHS}" \
        --doc2vec_workers "${DOC2VEC_WORKERS}" \
        --doc2vec_seed "${DOC2VEC_SEED}" \
        --doc2vec_infer_epochs "${DOC2VEC_INFER_EPOCHS}" \
        --doc2vec_infer_alpha "${DOC2VEC_INFER_ALPHA}" \
        --confirmed_weight "${CONFIRMED_WEIGHT}" \
        --max_recent_events_per_node "${MAX_RECENT_EVENTS_PER_NODE}" \
        --online_confirm_window_events "${ONLINE_CONFIRM_WINDOW_EVENTS}" \
        --online_confirm_window_seconds "${ONLINE_CONFIRM_WINDOW_SECONDS}" \
        --precompute_cache_mode "${PRECOMPUTE_CACHE_MODE}" \
        --precompute_cache_dir "${PRECOMPUTE_CACHE_DIR}" \
        --process_semantics_config "${PROCESS_SEMANTICS_CONFIG}" \
        "${EXTRA_ARGS[@]}" \
        --print_summary \
        2>&1 | tee "${LOG_PATH}"
    pipeline_status=("${PIPESTATUS[@]}")
    set -e
    python_status="${pipeline_status[0]:-1}"
    tee_status="${pipeline_status[1]:-1}"
    STATUS=0
    if [[ "${python_status}" -ne 0 ]]; then
        STATUS="${python_status}"
    elif [[ "${tee_status}" -ne 0 ]]; then
        STATUS="${tee_status}"
    fi
    if [[ "${STATUS}" -ne 0 ]]; then
        echo "===== FAIL ${DATASET} status=${STATUS} $(date) ====="
        echo "===== FAIL_DETAIL python_status=${python_status} tee_status=${tee_status} ====="
        overall_status=1
        if is_true "${STOP_ON_FAIL}"; then
            exit "${STATUS}"
        fi
    fi
    echo "===== DONE ${DATASET} ${OUT_TAG} $(date) ====="
done
exit "${overall_status}"
