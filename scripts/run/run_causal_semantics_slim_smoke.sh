#!/usr/bin/env bash
set -euo pipefail

# Smoke runner for the slim causal semantics mainline.
# Default mode is synthetic and does not require a database.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DEFAULT_PY="/home/zhanzhongwei/.conda/envs/clad/bin/python"
if [[ -x "${DEFAULT_PY}" ]]; then
    PYTHON_BIN="${PYTHON_BIN:-${DEFAULT_PY}}"
else
    PYTHON_BIN="${PYTHON_BIN:-python}"
fi

RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
SMOKE_MODE="${SMOKE_MODE:-synthetic}"
OUT_SUFFIX="${OUT_SUFFIX:-CAUSAL_SEMANTICS_SLIM_SMOKE}"
OUT_TAG="${OUT_TAG:-${OUT_SUFFIX}}"
DATASETS="${DATASETS:-CLEARSCOPE_E3}"
FETCH_SIZE="${FETCH_SIZE:-1000}"
MAX_TRAIN_EVENTS="${MAX_TRAIN_EVENTS:-1000}"
MAX_REF_EVENTS="${MAX_REF_EVENTS:-1000}"
MAX_TEST_EVENTS="${MAX_TEST_EVENTS:-1000}"
EXPECTED_EVENT_ALERT_BUDGET="${EXPECTED_EVENT_ALERT_BUDGET:-100}"
EXPECTED_ALERT_HORIZON_EVENTS="${EXPECTED_ALERT_HORIZON_EVENTS:-1200000}"
PROGRESS_INTERVAL_EVENTS="${PROGRESS_INTERVAL_EVENTS:-1000}"
DB_STREAM_MODE="${DB_STREAM_MODE:-auto}"
SLIM_SPLIT_OVERRIDE="${SLIM_SPLIT_OVERRIDE:-1}"
EVENT_SCORE_MODE="${EVENT_SCORE_MODE:-res_only}"
NODE_POOL_SCORE_MODE="${NODE_POOL_SCORE_MODE:-base_conf}"
NODE_POOL_TOPK_VALUES="${NODE_POOL_TOPK_VALUES:-100,500,1000,3000}"
COMPAT_IN_MEMORY_OUTPUTS="${COMPAT_IN_MEMORY_OUTPUTS:-0}"
PRECOMPUTE_CACHE_MODE="${PRECOMPUTE_CACHE_MODE:-off}"
PRECOMPUTE_CACHE_DIR="${PRECOMPUTE_CACHE_DIR:-${REPO_ROOT}/outputs/cache/causal_semantics_slim}"
PROCESS_SEMANTICS_CONFIG="${PROCESS_SEMANTICS_CONFIG:-configs/process_semantics.yaml}"
PROCESS_SEMANTIC_AUDIT="${PROCESS_SEMANTIC_AUDIT:-0}"
WRITE_LEGACY_EVAL_ALIAS="${WRITE_LEGACY_EVAL_ALIAS:-0}"
VERBOSE="${VERBOSE:-0}"

is_true() {
    case "${1:-0}" in
        1|true|TRUE|yes|YES|on|ON) return 0 ;;
        *) return 1 ;;
    esac
}

EXTRA_ARGS=(
    --expected_event_alert_budget "${EXPECTED_EVENT_ALERT_BUDGET}"
    --expected_alert_horizon_events "${EXPECTED_ALERT_HORIZON_EVENTS}"
    --progress_interval_events "${PROGRESS_INTERVAL_EVENTS}"
    --db_stream_mode "${DB_STREAM_MODE}"
    --event_score_mode "${EVENT_SCORE_MODE}"
    --node_pool_score_mode "${NODE_POOL_SCORE_MODE}"
    --node_pool_topk_values "${NODE_POOL_TOPK_VALUES}"
    --precompute_cache_mode "${PRECOMPUTE_CACHE_MODE}"
    --precompute_cache_dir "${PRECOMPUTE_CACHE_DIR}"
    --process_semantics_config "${PROCESS_SEMANTICS_CONFIG}"
)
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

if [[ "${SMOKE_MODE}" == "synthetic" ]]; then
    "${PYTHON_BIN}" "${REPO_ROOT}/scripts/tflr_light/causal_semantics_slim.py" \
        --synthetic_smoke \
        --out_tag "${OUT_TAG}" \
        --result_root "${RESULT_ROOT}" \
        "${EXTRA_ARGS[@]}" \
        --print_summary
    exit 0
fi

export CLAD_DB_HOST="${CLAD_DB_HOST:-localhost}"
export CLAD_DB_USER="${CLAD_DB_USER:-postgres}"
export CLAD_DB_PORT="${CLAD_DB_PORT:-5433}"
: "${CLAD_DB_PASSWORD:?Set CLAD_DB_PASSWORD in the environment before DB smoke.}"

for DATASET in ${DATASETS}; do
    DATASET_OUT_TAG="${DATASET}_${OUT_TAG}"
    "${PYTHON_BIN}" "${REPO_ROOT}/scripts/tflr_light/causal_semantics_slim.py" \
        --dataset "${DATASET}" \
        --out_tag "${DATASET_OUT_TAG}" \
        --result_root "${RESULT_ROOT}" \
        --fetch_size "${FETCH_SIZE}" \
        --max_train_events "${MAX_TRAIN_EVENTS}" \
        --max_ref_events "${MAX_REF_EVENTS}" \
        --max_test_events "${MAX_TEST_EVENTS}" \
        "${EXTRA_ARGS[@]}" \
        --print_summary
done
