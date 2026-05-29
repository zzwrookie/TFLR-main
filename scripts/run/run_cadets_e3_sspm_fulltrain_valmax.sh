#!/usr/bin/env bash
set -euo pipefail

# Serial CADETS_E3 full-train validation-max runner for E2/E3/E4/E5.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DEFAULT_PY="/home/zhanzhongwei/.conda/envs/clad/bin/python"
if [[ -x "${DEFAULT_PY}" ]]; then
    PYTHON_BIN="${PYTHON_BIN:-${DEFAULT_PY}}"
else
    PYTHON_BIN="${PYTHON_BIN:-python}"
fi

cd "${REPO_ROOT}"

export PYTHONUNBUFFERED="${PYTHONUNBUFFERED:-1}"
export CLAD_DB_HOST="${CLAD_DB_HOST:-localhost}"
export CLAD_DB_USER="${CLAD_DB_USER:-postgres}"
export CLAD_DB_PORT="${CLAD_DB_PORT:-5433}"
if [[ -z "${CLAD_DB_PASSWORD+x}" ]]; then
    if [[ -t 0 ]]; then
        read -rsp "CLAD_DB_PASSWORD: " CLAD_DB_PASSWORD
        echo
        export CLAD_DB_PASSWORD
    else
        echo "error: set CLAD_DB_PASSWORD before running non-interactively" >&2
        exit 2
    fi
fi

DATASET="${DATASET:-CADETS_E3}"
RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs/cadets_e3_sspm_fulltrain_valmax}"
EMBEDDER_PATH="${PRETRAINED_RESIDUAL_EMBEDDER_PATH:-}"
if [[ -z "${EMBEDDER_PATH}" ]]; then
    EMBEDDER_PATH="outputs/models/residual_word2vec"
    EMBEDDER_PATH+="/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl"
fi
STOP_ON_FAIL="${STOP_ON_FAIL:-1}"
SKIP_EXISTING="${SKIP_EXISTING:-0}"
DRY_RUN="${DRY_RUN:-0}"
PROGRESS_INTERVAL_EVENTS="${PROGRESS_INTERVAL_EVENTS:-100000}"
SSPM_EPOCHS="${SSPM_EPOCHS:-100}"
SSPM_EARLY_STOP_MIN_DELTA="${SSPM_EARLY_STOP_MIN_DELTA:-0.0001}"
SSPM_EARLY_STOP_PATIENCE="${SSPM_EARLY_STOP_PATIENCE:-5}"
SSPM_UPDATE_GATE_QUANTILE="${SSPM_UPDATE_GATE_QUANTILE:-0.99}"
REAL_DIAG_GAMMA_LR="${REAL_DIAG_GAMMA_LR:-0.001}"
REAL_DIAG_GAMMA_WEIGHT_DECAY="${REAL_DIAG_GAMMA_WEIGHT_DECAY:-0.0}"
REAL_DIAG_GAMMA_GRAD_CLIP="${REAL_DIAG_GAMMA_GRAD_CLIP:-1.0}"
REAL_DIAG_MAX_SENSITIVITY_NODES="${REAL_DIAG_MAX_SENSITIVITY_NODES:-500000}"

mkdir -p "${LOG_DIR}"

if [[ ! -f "${EMBEDDER_PATH}" ]]; then
    echo "error: pretrained residual embedder not found: ${EMBEDDER_PATH}" >&2
    exit 2
fi

is_true() {
    case "${1:-0}" in
        1|true|TRUE|yes|YES|on|ON) return 0 ;;
        *) return 1 ;;
    esac
}

print_command() {
    printf '%q' "$1"
    shift
    for arg in "$@"; do
        printf ' %q' "${arg}"
    done
    printf '\n'
}

run_variant() {
    local label="$1"
    local out_tag="$2"
    local state_model="$3"
    local update_gate_mode="$4"
    local residual_score_mode="$5"
    local residual_calibration="$6"
    local residual_calibration_min_count="$7"
    local train_gamma="$8"
    local result_dir="${RESULT_ROOT}/${out_tag}"
    local log_path="${LOG_DIR}/${out_tag}.log"

    if is_true "${SKIP_EXISTING}" \
        && [[ -s "${result_dir}/eval_causal_semantics_slim.json" ]]; then
        echo "===== SKIP ${label} existing ${result_dir}/eval_causal_semantics_slim.json ====="
        return 0
    fi

    local cmd=(
        "${PYTHON_BIN}" "scripts/tflr_light/causal_semantics_slim.py"
        --dataset "${DATASET}"
        --out_tag "${out_tag}"
        --result_root "${RESULT_ROOT}"
        --max_train_events 0
        --max_ref_events 0
        --max_test_events 0
        --event_threshold_mode validation_max
        --pretrained_residual_embedder_path "${EMBEDDER_PATH}"
        --event_score_mode res_only
        --semantic_embedding_method word2vec
        --word2vec_window 3
        --sspm_target_dim 64
        --sspm_state_dim 64
        --rank 32
        --sspm_context_mode with_action
        --sspm_context_action_mode raw_orthrus10
        --sspm_global_context_mode no_global
        --state_memory_mode bounded
        --sspm_state_memory_policy probationary_lru
        --progress_interval_events "${PROGRESS_INTERVAL_EVENTS}"
        --sspm_epochs "${SSPM_EPOCHS}"
        --sspm_early_stop_min_delta "${SSPM_EARLY_STOP_MIN_DELTA}"
        --sspm_early_stop_patience "${SSPM_EARLY_STOP_PATIENCE}"
        --sspm_state_model "${state_model}"
        --sspm_update_gate_mode "${update_gate_mode}"
        --sspm_update_gate_quantile "${SSPM_UPDATE_GATE_QUANTILE}"
        --sspm_residual_score_mode "${residual_score_mode}"
        --sspm_residual_calibration "${residual_calibration}"
        --print_summary
    )

    if [[ "${residual_calibration}" == "action_diag" ]]; then
        cmd+=(--sspm_residual_calibration_min_count "${residual_calibration_min_count}")
    fi

    if is_true "${train_gamma}"; then
        cmd+=(
            --real_diag_train_gamma
            --real_diag_gamma_lr "${REAL_DIAG_GAMMA_LR}"
            --real_diag_gamma_weight_decay "${REAL_DIAG_GAMMA_WEIGHT_DECAY}"
            --real_diag_gamma_grad_clip "${REAL_DIAG_GAMMA_GRAD_CLIP}"
            --real_diag_sensitivity_mode online_stop_message
            --real_diag_max_sensitivity_nodes "${REAL_DIAG_MAX_SENSITIVITY_NODES}"
        )
    fi

    if is_true "${DRY_RUN}"; then
        echo "===== DRY_RUN ${label} ${out_tag} ====="
        print_command "${cmd[@]}"
        return 0
    fi

    echo "===== START ${label} ${out_tag} $(date) ====="
    set +e
    "${cmd[@]}" 2>&1 | tee "${log_path}"
    local pipeline_status=("${PIPESTATUS[@]}")
    set -e

    local python_status="${pipeline_status[0]:-1}"
    local tee_status="${pipeline_status[1]:-1}"
    local status=0
    if [[ "${python_status}" -ne 0 ]]; then
        status="${python_status}"
    elif [[ "${tee_status}" -ne 0 ]]; then
        status="${tee_status}"
    fi

    if [[ "${status}" -ne 0 ]]; then
        echo "===== FAIL ${label} status=${status} $(date) ====="
        echo "===== FAIL_DETAIL python_status=${python_status} tee_status=${tee_status} ====="
        if is_true "${STOP_ON_FAIL}"; then
            exit "${status}"
        fi
        return "${status}"
    fi

    echo "===== DONE ${label} ${out_tag} $(date) ====="
}

run_variant \
    "E2 / ema_fixed fulltrain valmax" \
    "CADETS_E3_E2_FULLTRAIN_VALMAX" \
    "ema_fixed" \
    "none" \
    "legacy" \
    "none" \
    "100" \
    "0"

run_variant \
    "E3 / real_diag gamma train fulltrain valmax" \
    "CADETS_E3_E3_GAMMA_TRAIN_FULLTRAIN_VALMAX" \
    "real_diag_learnable" \
    "none" \
    "legacy" \
    "none" \
    "100" \
    "1"

run_variant \
    "E4 / s4d fixed fulltrain valmax" \
    "CADETS_E3_E4_FULLTRAIN_VALMAX" \
    "s4d_complex_node" \
    "none" \
    "legacy" \
    "none" \
    "100" \
    "0"

run_variant \
    "E5 / var_calibrated min100 fulltrain valmax" \
    "CADETS_E3_E5_FULLTRAIN_VALMAX_MIN100" \
    "ema_fixed" \
    "quantile" \
    "var_calibrated" \
    "action_diag" \
    "100" \
    "0"
