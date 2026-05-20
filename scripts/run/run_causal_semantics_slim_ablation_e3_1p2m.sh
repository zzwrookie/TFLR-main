#!/usr/bin/env bash
set -euo pipefail

# Serial E3 1.2M-event ablation runner for causal_semantics_slim.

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

DATASETS="${DATASETS:-CLEARSCOPE_E3 CADETS_E3 THEIA_E3}"
EVENT_SCORE_MODES="${EVENT_SCORE_MODES:-sem_only res_only sem_res}"
NODE_POOL_SCORE_MODES="${NODE_POOL_SCORE_MODES:-base base_conf base_conf_repeat base_conf_chain}"
RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs/causal_semantics_slim_ablation_1p2m}"
STOP_ON_FAIL="${STOP_ON_FAIL:-1}"
SKIP_EXISTING="${SKIP_EXISTING:-0}"
FETCH_SIZE="${FETCH_SIZE:-100000}"
MAX_TRAIN_EVENTS="${MAX_TRAIN_EVENTS:-200000}"
MAX_REF_EVENTS="${MAX_REF_EVENTS:-62748}"
MAX_TEST_EVENTS="${MAX_TEST_EVENTS:-1200000}"
EXPECTED_EVENT_ALERT_BUDGET="${EXPECTED_EVENT_ALERT_BUDGET:-1000}"
EXPECTED_ALERT_HORIZON_EVENTS="${EXPECTED_ALERT_HORIZON_EVENTS:-1200000}"
EVENT_THRESHOLD_MODES="${EVENT_THRESHOLD_MODES:-budget}"
EVENT_THRESHOLD_QUANTILE="${EVENT_THRESHOLD_QUANTILE:-0.999}"
PROGRESS_INTERVAL_EVENTS="${PROGRESS_INTERVAL_EVENTS:-100000}"
DB_STREAM_MODE="${DB_STREAM_MODE:-auto}"
PRECOMPUTE_CACHE_MODE="${PRECOMPUTE_CACHE_MODE:-auto}"
PRECOMPUTE_CACHE_DIR="${PRECOMPUTE_CACHE_DIR:-${REPO_ROOT}/outputs/cache/causal_semantics_slim}"
DEFAULT_NODE_POOL_TOPK_VALUES="100,200,500,1000,1500,3000"
DEFAULT_NODE_POOL_TOPK_VALUES+=",5000,10000,20000,30000"
NODE_POOL_TOPK_VALUES="${NODE_POOL_TOPK_VALUES:-${DEFAULT_NODE_POOL_TOPK_VALUES}}"
SLIM_SPLIT_OVERRIDE="${SLIM_SPLIT_OVERRIDE:-1}"
COMPAT_IN_MEMORY_OUTPUTS="${COMPAT_IN_MEMORY_OUTPUTS:-0}"
PROCESS_SEMANTICS_CONFIG="${PROCESS_SEMANTICS_CONFIG:-configs/process_semantics.yaml}"
PROCESS_SEMANTIC_AUDIT="${PROCESS_SEMANTIC_AUDIT:-0}"
WRITE_LEGACY_EVAL_ALIAS="${WRITE_LEGACY_EVAL_ALIAS:-0}"
VERBOSE="${VERBOSE:-0}"

mkdir -p "${LOG_DIR}"

is_true() {
    case "${1:-0}" in
        1|true|TRUE|yes|YES|on|ON) return 0 ;;
        *) return 1 ;;
    esac
}

has_valid_json() {
    local path="$1"

    [[ -s "${path}" ]] || return 1
    python - "${path}" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], "r", encoding="utf-8") as handle:
        json.load(handle)
except (OSError, UnicodeDecodeError, json.JSONDecodeError):
    raise SystemExit(1)
PY
}

run_one() {
    local dataset="$1"
    local event_mode="$2"
    local node_mode="$3"
    local threshold_mode="$4"
    local out_tag
    local result_dir
    local log_path
    local status
    local python_status
    local tee_status
    local pipeline_status=()
    local extra_args=()

    out_tag="${dataset}_CAUSAL_SEMANTICS_SLIM_${event_mode}_${node_mode}_${threshold_mode}"
    out_tag="${out_tag}_BUDGET1000_1P2M"
    result_dir="${RESULT_ROOT}/${out_tag}"
    log_path="${LOG_DIR}/${out_tag}.log"

    if is_true "${SLIM_SPLIT_OVERRIDE}"; then
        extra_args+=(--slim_split_override)
    fi
    if is_true "${COMPAT_IN_MEMORY_OUTPUTS}"; then
        extra_args+=(--compat_in_memory_outputs)
    fi
    if is_true "${PROCESS_SEMANTIC_AUDIT}"; then
        extra_args+=(--process_semantic_audit)
    fi
    if is_true "${WRITE_LEGACY_EVAL_ALIAS}"; then
        extra_args+=(--write_legacy_eval_alias)
    fi
    if is_true "${VERBOSE}"; then
        extra_args+=(--verbose)
    fi
    if is_true "${SKIP_EXISTING}" \
        && has_valid_json "${result_dir}/eval_causal_semantics_slim.json"; then
        echo "===== SKIP ${out_tag} existing eval_causal_semantics_slim.json ====="
        return 0
    fi

    echo "===== START ${out_tag} $(date) ====="
    set +e
    "${PYTHON_BIN}" "${REPO_ROOT}/scripts/tflr_light/causal_semantics_slim.py" \
        --dataset "${dataset}" \
        --out_tag "${out_tag}" \
        --result_root "${RESULT_ROOT}" \
        --fetch_size "${FETCH_SIZE}" \
        --max_train_events "${MAX_TRAIN_EVENTS}" \
        --max_ref_events "${MAX_REF_EVENTS}" \
        --max_test_events "${MAX_TEST_EVENTS}" \
        --expected_event_alert_budget "${EXPECTED_EVENT_ALERT_BUDGET}" \
        --expected_alert_horizon_events "${EXPECTED_ALERT_HORIZON_EVENTS}" \
        --event_threshold_mode "${threshold_mode}" \
        --event_threshold_quantile "${EVENT_THRESHOLD_QUANTILE}" \
        --progress_interval_events "${PROGRESS_INTERVAL_EVENTS}" \
        --db_stream_mode "${DB_STREAM_MODE}" \
        --event_score_mode "${event_mode}" \
        --node_pool_score_mode "${node_mode}" \
        --node_pool_topk_values "${NODE_POOL_TOPK_VALUES}" \
        --precompute_cache_mode "${PRECOMPUTE_CACHE_MODE}" \
        --precompute_cache_dir "${PRECOMPUTE_CACHE_DIR}" \
        --process_semantics_config "${PROCESS_SEMANTICS_CONFIG}" \
        "${extra_args[@]}" \
        --print_summary \
        2>&1 | tee "${log_path}"
    pipeline_status=("${PIPESTATUS[@]}")
    set -e
    python_status="${pipeline_status[0]:-1}"
    tee_status="${pipeline_status[1]:-1}"
    status=0
    if [[ "${python_status}" -ne 0 ]]; then
        status="${python_status}"
    elif [[ "${tee_status}" -ne 0 ]]; then
        status="${tee_status}"
    fi

    if [[ "${status}" -ne 0 ]]; then
        echo "===== FAIL ${out_tag} status=${status} $(date) ====="
        echo "===== FAIL_DETAIL python_status=${python_status} tee_status=${tee_status} ====="
        return "${status}"
    fi
    echo "===== DONE ${out_tag} $(date) ====="
}

main() {
    local overall_status=0
    local dataset
    local event_mode
    local node_mode
    local threshold_mode
    local dataset_list
    local event_mode_list
    local node_mode_list
    local threshold_mode_list

    read -r -a dataset_list <<< "${DATASETS}"
    read -r -a event_mode_list <<< "${EVENT_SCORE_MODES}"
    read -r -a node_mode_list <<< "${NODE_POOL_SCORE_MODES}"
    read -r -a threshold_mode_list <<< "${EVENT_THRESHOLD_MODES}"

    for dataset in "${dataset_list[@]}"; do
        for event_mode in "${event_mode_list[@]}"; do
            for node_mode in "${node_mode_list[@]}"; do
                for threshold_mode in "${threshold_mode_list[@]}"; do
                    if ! run_one "${dataset}" "${event_mode}" "${node_mode}" "${threshold_mode}"; then
                        overall_status=1
                        if is_true "${STOP_ON_FAIL}"; then
                            exit 1
                        fi
                    fi
                done
            done
        done
    done

    return "${overall_status}"
}

main "$@"
