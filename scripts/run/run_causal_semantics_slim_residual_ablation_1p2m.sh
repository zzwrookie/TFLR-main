#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
BASE_RUNNER="${REPO_ROOT}/scripts/run/run_causal_semantics_slim_e3_1p2m.sh"

SUITE="${SUITE:-CLEARSCOPE_SOURCE}"

run_case() {
    local datasets="$1"
    local suffix="$2"
    local event_score_mode="$3"
    local context_mode="$4"
    local embedding_method="$5"
    local threshold_mode="$6"
    DATASETS="${datasets}" \
    OUT_SUFFIX="${suffix}" \
    EVENT_SCORE_MODE="${event_score_mode}" \
    SSPM_CONTEXT_MODE="${context_mode}" \
    SEMANTIC_EMBEDDING_METHOD="${embedding_method}" \
    EVENT_THRESHOLD_MODE="${threshold_mode}" \
    THEIA_NETFLOW_POLICY="${THEIA_NETFLOW_POLICY:-fixed}" \
    SSPM_EPOCHS="${SSPM_EPOCHS:-100}" \
    "${BASE_RUNNER}"
}

case "${SUITE}" in
    CLEARSCOPE_SOURCE)
        run_case "CLEARSCOPE_E3" "RESABL_SEM_ONLY_1P2M" "sem_only" "with_action" "hash_sketch" "budget"
        run_case "CLEARSCOPE_E3" "RESABL_RES_ONLY_1P2M" "res_only" "with_action" "hash_sketch" "budget"
        run_case "CLEARSCOPE_E3" "RESABL_SEM_RES_1P2M" "sem_res" "with_action" "hash_sketch" "budget"
        ;;
    CONTEXT_RES_ONLY)
        run_case "CLEARSCOPE_E3 CADETS_E3 THEIA_E3" \
            "RESABL_RES_ONLY_WITH_ACTION_1P2M" "res_only" "with_action" "hash_sketch" "budget"
        run_case "CLEARSCOPE_E3 CADETS_E3 THEIA_E3" \
            "RESABL_RES_ONLY_NO_ACTION_1P2M" "res_only" "no_action" "hash_sketch" "budget"
        ;;
    EMBED_RES_ONLY)
        run_case "CLEARSCOPE_E3 CADETS_E3 THEIA_E3" \
            "RESABL_RES_ONLY_HASH_1P2M" "res_only" "with_action" "hash_sketch" "budget"
        run_case "CLEARSCOPE_E3 CADETS_E3 THEIA_E3" \
            "RESABL_RES_ONLY_W2V_1P2M" "res_only" "with_action" "word2vec" "budget"
        ;;
    THRESHOLD_RES_ONLY)
        run_case "CADETS_E3 THEIA_E3" \
            "RESABL_RES_ONLY_BUDGET_1P2M" "res_only" "with_action" "hash_sketch" "budget"
        run_case "CADETS_E3 THEIA_E3" \
            "RESABL_RES_ONLY_ADAPTIVE_RATE_1P2M" "res_only" "with_action" "hash_sketch" "adaptive_rate"
        ;;
    *)
        echo "Unknown SUITE=${SUITE}" >&2
        exit 2
        ;;
esac
