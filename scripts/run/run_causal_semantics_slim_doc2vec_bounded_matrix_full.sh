#!/usr/bin/env bash
set -euo pipefail

# Sequential CADETS/THEIA full matrix for Doc2Vec residual-only bounded SSPM.
# The single-run wrapper does the actual model invocation; this script only
# enumerates global-context and node-pool ablations.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
SINGLE_RUNNER="${SCRIPT_DIR}/run_causal_semantics_slim_doc2vec_bounded_full.sh"

DATASETS="${DATASETS:-CADETS_E3 THEIA_E3}"
RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs/causal_semantics_slim_doc2vec_bounded_matrix_full}"
GLOBAL_CONTEXT_MODES="${GLOBAL_CONTEXT_MODES:-no_global with_global}"
NODE_POOL_SCORE_MODES="${NODE_POOL_SCORE_MODES:-pool_base pool_base_adaptive pool_base_assoc pool_base_chain pool_base_adaptive_assoc_chain}"
WAIT_FOR_PID="${WAIT_FOR_PID:-}"
WAIT_INTERVAL_SECONDS="${WAIT_INTERVAL_SECONDS:-60}"
SKIP_EXISTING="${SKIP_EXISTING:-1}"
STOP_ON_FAIL="${STOP_ON_FAIL:-1}"
BASE_OUT_SUFFIX="${BASE_OUT_SUFFIX:-DOC2VEC_RES_ONLY_NOACTION_BOUNDED_FULL}"

mkdir -p "${LOG_DIR}"

is_true() {
    case "${1:-0}" in
        1|true|TRUE|yes|YES|on|ON) return 0 ;;
        *) return 1 ;;
    esac
}

if [[ -n "${WAIT_FOR_PID}" ]]; then
    echo "===== WAIT_FOR_PID ${WAIT_FOR_PID} $(date) ====="
    while kill -0 "${WAIT_FOR_PID}" 2>/dev/null; do
        sleep "${WAIT_INTERVAL_SECONDS}"
    done
    echo "===== WAIT_DONE ${WAIT_FOR_PID} $(date) ====="
fi

overall_status=0

for GLOBAL_MODE in ${GLOBAL_CONTEXT_MODES}; do
    for POOL_MODE in ${NODE_POOL_SCORE_MODES}; do
        OUT_SUFFIX="${BASE_OUT_SUFFIX}_${GLOBAL_MODE}_${POOL_MODE}"
        MATRIX_LOG="${LOG_DIR}/${OUT_SUFFIX}.master.log"
        all_existing=1
        for DATASET in ${DATASETS}; do
            RESULT_JSON="${RESULT_ROOT}/${DATASET}_${OUT_SUFFIX}/eval_causal_semantics_slim.json"
            if [[ ! -s "${RESULT_JSON}" ]]; then
                all_existing=0
                break
            fi
        done
        if is_true "${SKIP_EXISTING}" && [[ "${all_existing}" -eq 1 ]]; then
            echo "===== MATRIX_SKIP ${OUT_SUFFIX} existing all datasets ====="
            continue
        fi
        echo "===== MATRIX_START ${OUT_SUFFIX} $(date) ====="
        set +e
        DATASETS="${DATASETS}" \
        OUT_SUFFIX="${OUT_SUFFIX}" \
        RESULT_ROOT="${RESULT_ROOT}" \
        LOG_DIR="${LOG_DIR}/${OUT_SUFFIX}" \
        SSPM_GLOBAL_CONTEXT_MODE="${GLOBAL_MODE}" \
        NODE_POOL_SCORE_MODE="${POOL_MODE}" \
        SKIP_EXISTING="${SKIP_EXISTING}" \
        STOP_ON_FAIL="${STOP_ON_FAIL}" \
        bash "${SINGLE_RUNNER}" 2>&1 | tee "${MATRIX_LOG}"
        pipeline_status=("${PIPESTATUS[@]}")
        set -e
        runner_status="${pipeline_status[0]:-1}"
        tee_status="${pipeline_status[1]:-1}"
        status=0
        if [[ "${runner_status}" -ne 0 ]]; then
            status="${runner_status}"
        elif [[ "${tee_status}" -ne 0 ]]; then
            status="${tee_status}"
        fi
        if [[ "${status}" -ne 0 ]]; then
            echo "===== MATRIX_FAIL ${OUT_SUFFIX} status=${status} $(date) ====="
            overall_status=1
            if is_true "${STOP_ON_FAIL}"; then
                exit "${status}"
            fi
        fi
        echo "===== MATRIX_DONE ${OUT_SUFFIX} $(date) ====="
    done
done

exit "${overall_status}"
