#!/usr/bin/env bash
set -euo pipefail

# CADETS_E3 Phase3E node/action semantic runner.
# This cycle allows precompute, explicitly approved train_base, and approved infer_ablation.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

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

DATASET="${DATASET:-CADETS_E3}"
STAGE="${STAGE:-precompute}"
RUN_ONLY="${RUN_ONLY:-ALL}"
DRY_RUN="${DRY_RUN:-0}"
RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
PHASE3E_CACHE_ROOT="${PHASE3E_CACHE_ROOT:-${REPO_ROOT}/outputs/cache/phase3e}"
LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs/cadets_e3_phase3e_node_action_semantic}"
RSS_PROFILE_MODE="${RSS_PROFILE_MODE:-deploy_light}"
SSPM_INFER_FAST_PATH="${SSPM_INFER_FAST_PATH:-false}"
SSPM_INFER_CHUNK_EVENTS="${SSPM_INFER_CHUNK_EVENTS:-8192}"
SSPM_TARGET_MODE="${SSPM_TARGET_MODE:-node_action_semantic_mean}"
NODE_WORD2VEC_SOURCE="${NODE_WORD2VEC_SOURCE:-residual_pretrained}"
SSPM_TRAIN_BACKEND="${SSPM_TRAIN_BACKEND:-torch}"
SSPM_INFER_BACKEND="${SSPM_INFER_BACKEND:-numpy}"
EVENT_THRESHOLD_MODE="${EVENT_THRESHOLD_MODE:-quantile}"
EVENT_THRESHOLD_QUANTILE="${EVENT_THRESHOLD_QUANTILE:-0.999}"
MAX_TRAIN_EVENTS="${MAX_TRAIN_EVENTS:-0}"
MAX_REF_EVENTS="${MAX_REF_EVENTS:-0}"
MAX_TEST_EVENTS="${MAX_TEST_EVENTS:-0}"
SSPM_TORCH_BATCH_EVENTS="${SSPM_TORCH_BATCH_EVENTS:-8192}"
SSPM_TORCH_DEVICE="${SSPM_TORCH_DEVICE:-auto}"
PHASE3E_MIN_FREE_KB="${PHASE3E_MIN_FREE_KB:-15000000}"
OUT_TAG="${OUT_TAG:-${DATASET}_PHASE3E_NODE_ACTION_SEMANTIC_PRECOMPUTE}"
CHECKPOINT_ROOT="${SSPM_BASE_CHECKPOINT_ROOT:-${REPO_ROOT}/outputs/models/sspm_phase3e}"
SSPM_EPOCHS="${SSPM_EPOCHS:-80}"
SSPM_EARLY_STOP_MIN_DELTA="${SSPM_EARLY_STOP_MIN_DELTA:-0.0002}"
SSPM_EARLY_STOP_PATIENCE="${SSPM_EARLY_STOP_PATIENCE:-5}"
SSPM_LEARNING_RATE="${SSPM_LEARNING_RATE:-0.005}"
SSPM_TORCH_LR="${SSPM_TORCH_LR:-${SSPM_LEARNING_RATE}}"
SSPM_TORCH_WEIGHT_DECAY="${SSPM_TORCH_WEIGHT_DECAY:-0.0}"
REAL_DIAG_GAMMA_LR="${REAL_DIAG_GAMMA_LR:-0.001}"
REAL_DIAG_GAMMA_WEIGHT_DECAY="${REAL_DIAG_GAMMA_WEIGHT_DECAY:-0.0}"
REAL_DIAG_GAMMA_GRAD_CLIP="${REAL_DIAG_GAMMA_GRAD_CLIP:-1.0}"
REAL_DIAG_MAX_SENSITIVITY_NODES="${REAL_DIAG_MAX_SENSITIVITY_NODES:-500000}"
PRETRAINED_DEFAULT="outputs/models/residual_word2vec"
PRETRAINED_DEFAULT+="/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl"
EMBEDDER_PATH="${PRETRAINED_RESIDUAL_EMBEDDER_PATH:-${PRETRAINED_DEFAULT}}"
TORCH_CHECK_SCRIPT="${TORCH_CHECK_SCRIPT:-scripts/run/check_phase3e_torch_cuda.sh}"

DEFAULT_NODE_CACHE_DIR="${PHASE3E_CACHE_ROOT}/node_embeddings/${DATASET}_latent64"
DEFAULT_ACTION_CACHE_DIR="${PHASE3E_CACHE_ROOT}/action_embeddings/${DATASET}_latent64"
NODE_EMBEDDING_CACHE_DIR="${NODE_EMBEDDING_CACHE_DIR:-${DEFAULT_NODE_CACHE_DIR}}"
ACTION_EMBEDDING_CACHE_DIR="${ACTION_EMBEDDING_CACHE_DIR:-${DEFAULT_ACTION_CACHE_DIR}}"
EVENT_INDEX_CACHE_DIR="${EVENT_INDEX_CACHE_DIR:-${PHASE3E_CACHE_ROOT}/event_indices/${DATASET}}"
X_CONTEXT_CACHE_DIR="${X_CONTEXT_CACHE_DIR:-${PHASE3E_CACHE_ROOT}/x_context/${DATASET}}"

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

capture_command_if_requested() {
    if [[ -z "${RUNNER_ARG_CAPTURE+x}" ]]; then
        return 0
    fi
    printf '__CALL__\n' >> "${RUNNER_ARG_CAPTURE}"
    for arg in "$@"; do
        printf '%s\n' "${arg}" >> "${RUNNER_ARG_CAPTURE}"
    done
}

variant_enabled() {
    local key="$1"
    [[ "${RUN_ONLY}" == "ALL" || "${RUN_ONLY}" == "${key}" ]]
}

require_writable_dir() {
    local path="$1"
    local label="$2"
    mkdir -p "${path}"
    if [[ ! -d "${path}" || ! -w "${path}" ]]; then
        echo "error: ${label} is not writable: ${path}" >&2
        exit 2
    fi
}

run_torch_check() {
    "${TORCH_CHECK_SCRIPT}"
}

check_disk_free() {
    local available_kb
    available_kb="$(df -Pk "${REPO_ROOT}" | awk 'NR==2 {print $4}')"
    if [[ -z "${available_kb}" || ! "${available_kb}" =~ ^[0-9]+$ ]]; then
        echo "error: unable to determine disk space for Phase3E precompute" >&2
        exit 2
    fi
    if (( available_kb < PHASE3E_MIN_FREE_KB )); then
        echo "error: insufficient disk for Phase3E precompute: " \
            "available_kb=${available_kb} required_kb=${PHASE3E_MIN_FREE_KB}" >&2
        exit 2
    fi
}

preflight() {
    echo "[phase3e preflight] start" >&2
    if [[ ! -f "${EMBEDDER_PATH}" ]]; then
        echo "error: pretrained residual Word2Vec not found: ${EMBEDDER_PATH}" >&2
        exit 2
    fi
    echo "[phase3e preflight] embedder ok" >&2
    if [[ "${SSPM_TARGET_MODE}" != "node_action_semantic_mean" ]]; then
        echo "error: Phase3E runner requires SSPM_TARGET_MODE=node_action_semantic_mean" >&2
        exit 2
    fi
    if [[ "${NODE_WORD2VEC_SOURCE}" != "residual_pretrained" ]]; then
        echo "error: Phase3E v1 runner requires NODE_WORD2VEC_SOURCE=residual_pretrained" >&2
        exit 2
    fi
    if [[ "${SSPM_TRAIN_BACKEND}" != "torch" ]]; then
        echo "error: Phase3E precompute runner requires SSPM_TRAIN_BACKEND=torch" >&2
        exit 2
    fi
    if [[ "${SSPM_INFER_BACKEND}" != "numpy" ]]; then
        echo "error: Phase3E deploy inference requires SSPM_INFER_BACKEND=numpy" >&2
        exit 2
    fi
    if [[ "${RSS_PROFILE_MODE}" != "deploy_light" && "${RSS_PROFILE_MODE}" != "online_minimal" ]]; then
        echo "error: Phase3E runner requires RSS_PROFILE_MODE=deploy_light or online_minimal" >&2
        exit 2
    fi
    if is_true "${SSPM_INFER_FAST_PATH}" && [[ "${RSS_PROFILE_MODE}" != "online_minimal" ]]; then
        echo "error: SSPM_INFER_FAST_PATH requires RSS_PROFILE_MODE=online_minimal" >&2
        exit 2
    fi
    if [[ ! -x "${TORCH_CHECK_SCRIPT}" ]]; then
        echo "error: Phase3E torch CUDA check script is unavailable: ${TORCH_CHECK_SCRIPT}" >&2
        exit 2
    fi
    if ! is_true "${DRY_RUN}"; then
        if [[ -z "${CLAD_DB_PASSWORD+x}" ]]; then
            echo "error: set CLAD_DB_PASSWORD before running real Phase3E precompute" >&2
            exit 2
        fi
        if [[ -z "${CLAD_DB_PASSWORD}" ]]; then
            echo "error: set CLAD_DB_PASSWORD before running real Phase3E precompute" >&2
            exit 2
        fi
    fi
    echo "[phase3e preflight] config/env ok" >&2

    if is_true "${DRY_RUN}"; then
        echo "[phase3e preflight] writable dir checks skipped for dry-run" >&2
        echo "[phase3e preflight] disk check skipped for dry-run" >&2
    else
        require_writable_dir "${RESULT_ROOT}" "result root"
        require_writable_dir "${CHECKPOINT_ROOT}" "checkpoint root"
        require_writable_dir "${LOG_DIR}" "log directory"
        require_writable_dir "${NODE_EMBEDDING_CACHE_DIR}" "node embedding cache directory"
        require_writable_dir "${ACTION_EMBEDDING_CACHE_DIR}" "action embedding cache directory"
        require_writable_dir "${EVENT_INDEX_CACHE_DIR}" "event index cache directory"
        require_writable_dir "${X_CONTEXT_CACHE_DIR}" "X_context cache directory"
        echo "[phase3e preflight] writable dirs ok" >&2
        if [[ "${STAGE}" == "precompute" ]]; then
            check_disk_free
            echo "[phase3e preflight] disk ok" >&2
        else
            echo "[phase3e preflight] precompute disk floor skipped for STAGE=${STAGE}" >&2
        fi
    fi
    if is_true "${DRY_RUN}"; then
        echo "[phase3e preflight] torch check skipped for dry-run" >&2
    else
        run_torch_check
        echo "[phase3e preflight] torch ok" >&2
    fi
}

case "${STAGE}" in
    precompute|train_base|infer_ablation|all) ;;
    *)
        echo "error: unknown STAGE=${STAGE}" >&2
        exit 2
        ;;
esac

case "${STAGE}" in
    all)
        echo "error: STAGE=all is not allowed in this approval cycle" >&2
        exit 2
        ;;
esac

common_args=(
    --dataset "${DATASET}"
    --result_root "${RESULT_ROOT}"
    --max_train_events "${MAX_TRAIN_EVENTS}"
    --max_ref_events "${MAX_REF_EVENTS}"
    --max_test_events "${MAX_TEST_EVENTS}"
    --event_score_mode res_only
    --event_threshold_mode "${EVENT_THRESHOLD_MODE}"
    --event_threshold_quantile "${EVENT_THRESHOLD_QUANTILE}"
    --pretrained_residual_embedder_path "${EMBEDDER_PATH}"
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
    --sspm_target_mode "${SSPM_TARGET_MODE}"
    --node_word2vec_source "${NODE_WORD2VEC_SOURCE}"
    --node_embedding_cache_dir "${NODE_EMBEDDING_CACHE_DIR}"
    --action_embedding_cache_dir "${ACTION_EMBEDDING_CACHE_DIR}"
    --event_index_cache_mode auto
    --event_index_cache_dir "${EVENT_INDEX_CACHE_DIR}"
    --x_context_cache_dir "${X_CONTEXT_CACHE_DIR}"
    --x_context_memmap_enabled
    --sspm_train_backend "${SSPM_TRAIN_BACKEND}"
    --sspm_infer_backend "${SSPM_INFER_BACKEND}"
    --sspm_torch_batch_events "${SSPM_TORCH_BATCH_EVENTS}"
    --sspm_torch_lr "${SSPM_TORCH_LR}"
    --sspm_torch_weight_decay "${SSPM_TORCH_WEIGHT_DECAY}"
    --sspm_torch_device "${SSPM_TORCH_DEVICE}"
    --sspm_learning_rate "${SSPM_LEARNING_RATE}"
    --sspm_epochs "${SSPM_EPOCHS}"
    --sspm_early_stop_min_delta "${SSPM_EARLY_STOP_MIN_DELTA}"
    --sspm_early_stop_patience "${SSPM_EARLY_STOP_PATIENCE}"
    --sspm_base_checkpoint_root "${CHECKPOINT_ROOT}"
    --rss_profile_mode "${RSS_PROFILE_MODE}"
    --write_raw_alerts false
    --write_analysis_outputs false
    --sspm_state_merge_write_diagnostics false
    --print_summary
)

if is_true "${SSPM_INFER_FAST_PATH}"; then
    common_args+=(
        --sspm_infer_fast_path true
        --sspm_infer_chunk_events "${SSPM_INFER_CHUNK_EVENTS}"
    )
fi

base_checkpoint_path() {
    local family="$1"
    printf '%s/%s_%s.pkl' "${CHECKPOINT_ROOT}" "${DATASET}" "${family}"
}

run_command() {
    local key="$1"
    local label="$2"
    local out_tag="$3"
    shift 3
    local log_path="${LOG_DIR}/${out_tag}.log"
    local cmd=("${PYTHON_BIN}" scripts/tflr_light/causal_semantics_slim.py "$@")
    if is_true "${DRY_RUN}"; then
        echo "===== DRY_RUN ${key} ${label} ${out_tag} ====="
        print_command "${cmd[@]}"
        capture_command_if_requested "${cmd[@]}"
        return 0
    fi
    echo "===== START ${key} ${label} ${out_tag} $(date) ====="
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
        echo "===== FAIL ${key} status=${status} $(date) ====="
        exit "${status}"
    fi
    echo "===== DONE ${key} ${out_tag} $(date) ====="
}

run_base() {
    local family="$1"
    local state_model="$2"
    local update_gate_mode="$3"
    local residual_score_mode="$4"
    local residual_calibration="$5"
    local train_gamma="$6"
    local out_tag="${DATASET}_${family}_PHASE3E_BASE_FULL"
    local checkpoint_path
    checkpoint_path="$(base_checkpoint_path "${family}_PHASE3E_BASE_FULL")"
    local args=(
        "${common_args[@]}"
        --out_tag "${out_tag}"
        --sspm_train_mode train_and_save
        --sspm_train_data_mode phase3e_memmap
        --sspm_checkpoint_path "${checkpoint_path}"
        --sspm_state_model "${state_model}"
        --sspm_update_gate_mode "${update_gate_mode}"
        --sspm_residual_score_mode "${residual_score_mode}"
        --sspm_residual_calibration "${residual_calibration}"
        --sspm_state_merge_mode none
        --sspm_state_merge_threshold 0.98
    )
    if [[ "${update_gate_mode}" == "quantile" ]]; then
        args+=(--sspm_update_gate_threshold_mode validation_max)
    else
        args+=(--sspm_update_gate_threshold_mode quantile)
    fi
    if [[ "${residual_calibration}" == "action_diag" ]]; then
        args+=(--sspm_residual_calibration_min_count 100)
    fi
    if is_true "${train_gamma}"; then
        args+=(
            --real_diag_train_gamma
            --real_diag_gamma_lr "${REAL_DIAG_GAMMA_LR}"
            --real_diag_gamma_weight_decay "${REAL_DIAG_GAMMA_WEIGHT_DECAY}"
            --real_diag_gamma_grad_clip "${REAL_DIAG_GAMMA_GRAD_CLIP}"
            --real_diag_sensitivity_mode online_stop_message
            --real_diag_max_sensitivity_nodes "${REAL_DIAG_MAX_SENSITIVITY_NODES}"
        )
    fi
    run_command "${family}_BASE_FULL" "${family} Phase3E base train" "${out_tag}" "${args[@]}"
}

run_infer() {
    local key="$1"
    local family="$2"
    local out_tag="$3"
    local state_model="$4"
    local merge_mode="$5"
    local merge_threshold="$6"
    local update_gate_mode="$7"
    local residual_score_mode="$8"
    local residual_calibration="$9"
    if ! variant_enabled "${key}"; then
        return 0
    fi
    local checkpoint_path
    checkpoint_path="$(base_checkpoint_path "${family}_PHASE3E_BASE_FULL")"
    if [[ ! -f "${checkpoint_path}" ]] && ! is_true "${DRY_RUN}"; then
        echo "error: required Phase3E checkpoint not found for ${key}: ${checkpoint_path}" >&2
        exit 2
    fi
    local args=(
        "${common_args[@]}"
        --out_tag "${out_tag}"
        --sspm_train_mode load_and_infer
        --sspm_train_data_mode phase3e_memmap
        --sspm_checkpoint_path "${checkpoint_path}"
        --sspm_state_model "${state_model}"
        --sspm_update_gate_mode "${update_gate_mode}"
        --sspm_residual_score_mode "${residual_score_mode}"
        --sspm_residual_calibration "${residual_calibration}"
        --sspm_state_merge_mode "${merge_mode}"
        --sspm_state_merge_threshold "${merge_threshold}"
    )
    if [[ "${update_gate_mode}" == "quantile" ]]; then
        args+=(--sspm_update_gate_threshold_mode validation_max)
    else
        args+=(--sspm_update_gate_threshold_mode quantile)
    fi
    if [[ "${residual_calibration}" == "action_diag" ]]; then
        args+=(--sspm_residual_calibration_min_count 100)
    fi
    run_command "${key}" "${family} Phase3E inference" "${out_tag}" "${args[@]}"
}

echo "STAGE=${STAGE}"
preflight

if [[ "${STAGE}" == "precompute" ]]; then
    cmd=(
        "${PYTHON_BIN}"
        scripts/tflr_light/causal_semantics_slim.py
        "${common_args[@]}"
        --out_tag "${OUT_TAG}"
        --phase3e_precompute_only
    )
    if is_true "${DRY_RUN}"; then
        print_command "${cmd[@]}"
        capture_command_if_requested "${cmd[@]}"
        exit 0
    fi
    "${cmd[@]}"
elif [[ "${STAGE}" == "train_base" ]]; then
    run_base E2 ema_fixed none legacy none 0
    run_base E3 real_diag_learnable none legacy none 1
    run_base E4 s4d_complex_node none legacy none 0
    run_base E5 ema_fixed quantile var_calibrated action_diag 0
elif [[ "${STAGE}" == "infer_ablation" ]]; then
    run_infer E2_NONE E2 "${DATASET}_PHASE3E_E2_NONE" \
        ema_fixed none 0.98 none legacy none
    run_infer E2_OFSM_TIME_DOMAIN_T098 E2 "${DATASET}_PHASE3E_E2_OFSM_TIME_DOMAIN_T098" \
        ema_fixed online_time_domain 0.98 none legacy none
    run_infer E2_OFSM_RANDOM E2 "${DATASET}_PHASE3E_E2_OFSM_RANDOM" \
        ema_fixed random 0.98 none legacy none
    run_infer E2_OFSM_FOURIER_T085 E2 "${DATASET}_PHASE3E_E2_OFSM_FOURIER_T085" \
        ema_fixed online_fourier 0.85 none legacy none
    run_infer E2_OFSM_FOURIER_T090 E2 "${DATASET}_PHASE3E_E2_OFSM_FOURIER_T090" \
        ema_fixed online_fourier 0.90 none legacy none
    run_infer E2_OFSM_FOURIER_T095 E2 "${DATASET}_PHASE3E_E2_OFSM_FOURIER_T095" \
        ema_fixed online_fourier 0.95 none legacy none
    run_infer E2_OFSM_FOURIER_T098 E2 "${DATASET}_PHASE3E_E2_OFSM_FOURIER_T098" \
        ema_fixed online_fourier 0.98 none legacy none
    run_infer E3_NONE E3 "${DATASET}_PHASE3E_E3_NONE" \
        real_diag_learnable none 0.98 none legacy none
    run_infer E3_OFSM_FOURIER_T098 E3 "${DATASET}_PHASE3E_E3_OFSM_FOURIER_T098" \
        real_diag_learnable online_fourier 0.98 none legacy none
    run_infer E4_NONE E4 "${DATASET}_PHASE3E_E4_NONE" \
        s4d_complex_node none 0.98 none legacy none
    run_infer E4_OFSM_FOURIER_T098 E4 "${DATASET}_PHASE3E_E4_OFSM_FOURIER_T098" \
        s4d_complex_node online_fourier 0.98 none legacy none
    run_infer E5_NONE E5 "${DATASET}_PHASE3E_E5_NONE" \
        ema_fixed none 0.98 quantile var_calibrated action_diag
    run_infer E5_OFSM_FOURIER_T098 E5 "${DATASET}_PHASE3E_E5_OFSM_FOURIER_T098" \
        ema_fixed online_fourier 0.98 quantile var_calibrated action_diag
fi

if [[ "${RUN_ONLY}" != "ALL" && "${STAGE}" == "infer_ablation" ]]; then
    case "${RUN_ONLY}" in
        E2_NONE|E2_OFSM_TIME_DOMAIN_T098|E2_OFSM_RANDOM|E2_OFSM_FOURIER_T085|\
E2_OFSM_FOURIER_T090|E2_OFSM_FOURIER_T095|E2_OFSM_FOURIER_T098|E3_NONE|\
E3_OFSM_FOURIER_T098|E4_NONE|E4_OFSM_FOURIER_T098|E5_NONE|E5_OFSM_FOURIER_T098)
            ;;
        *)
            echo "error: unknown RUN_ONLY=${RUN_ONLY}" >&2
            exit 2
            ;;
    esac
fi
