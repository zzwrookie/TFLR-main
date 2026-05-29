#!/usr/bin/env bash
set -euo pipefail

# Serial CADETS_E3 Phase3D stream-train checkpoint fanout OFSM runner.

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

DRY_RUN="${DRY_RUN:-0}"
STAGE="${STAGE:-all}"
DATASET="${DATASET:-CADETS_E3}"
RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
CHECKPOINT_ROOT="${SSPM_BASE_CHECKPOINT_ROOT:-${REPO_ROOT}/outputs/models/sspm_phase3d}"
RESIDUAL_EMBED_CACHE_PATH="${RESIDUAL_EMBED_CACHE_PATH:-}"
LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs/cadets_e3_ofsm_ablation_full}"
RUN_ONLY="${RUN_ONLY:-ALL}"
RSS_PROFILE_MODE="${RSS_PROFILE_MODE:-deploy_light}"
SSPM_TRAIN_DATA_MODE="${SSPM_TRAIN_DATA_MODE:-stream_event}"
STOP_ON_FAIL="${STOP_ON_FAIL:-1}"
SKIP_EXISTING="${SKIP_EXISTING:-0}"
PROGRESS_INTERVAL_EVENTS="${PROGRESS_INTERVAL_EVENTS:-100000}"
SSPM_EPOCHS="${SSPM_EPOCHS:-80}"
SSPM_EARLY_STOP_MIN_DELTA="${SSPM_EARLY_STOP_MIN_DELTA:-0.0002}"
SSPM_EARLY_STOP_PATIENCE="${SSPM_EARLY_STOP_PATIENCE:-5}"
SSPM_TRAIN_BATCH_EVENTS="${SSPM_TRAIN_BATCH_EVENTS:-8192}"
REAL_DIAG_GAMMA_LR="${REAL_DIAG_GAMMA_LR:-0.001}"
REAL_DIAG_GAMMA_WEIGHT_DECAY="${REAL_DIAG_GAMMA_WEIGHT_DECAY:-0.0}"
REAL_DIAG_GAMMA_GRAD_CLIP="${REAL_DIAG_GAMMA_GRAD_CLIP:-1.0}"
REAL_DIAG_MAX_SENSITIVITY_NODES="${REAL_DIAG_MAX_SENSITIVITY_NODES:-500000}"
SSPM_UPDATE_GATE_Q_MIN="${SSPM_UPDATE_GATE_Q_MIN:-0.05}"
SSPM_UPDATE_GATE_ETA="${SSPM_UPDATE_GATE_ETA:-1.0}"

EMBEDDER_PATH="${PRETRAINED_RESIDUAL_EMBEDDER_PATH:-}"
if [[ -z "${EMBEDDER_PATH}" ]]; then
    EMBEDDER_PATH="outputs/models/residual_word2vec"
    EMBEDDER_PATH+="/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl"
fi
if [[ -z "${RESIDUAL_EMBED_CACHE_PATH}" ]]; then
    RESIDUAL_EMBED_CACHE_PATH="outputs/cache/residual_embeddings"
    RESIDUAL_EMBED_CACHE_PATH+="/${DATASET}_latent64_word2vec_cache.sqlite"
fi

mkdir -p "${RESULT_ROOT}" "${CHECKPOINT_ROOT}" "${LOG_DIR}"
mkdir -p "$(dirname "${RESIDUAL_EMBED_CACHE_PATH}")"

is_true() {
    case "${1:-0}" in
        1|true|TRUE|yes|YES|on|ON) return 0 ;;
        *) return 1 ;;
    esac
}

if [[ -z "${CLAD_DB_PASSWORD+x}" ]] && ! is_true "${DRY_RUN}"; then
    if [[ -t 0 ]]; then
        read -rsp "CLAD_DB_PASSWORD: " CLAD_DB_PASSWORD
        echo
        export CLAD_DB_PASSWORD
    else
        echo "error: set CLAD_DB_PASSWORD before running non-interactively" >&2
        exit 2
    fi
fi

if [[ ! -f "${EMBEDDER_PATH}" ]]; then
    echo "error: pretrained residual embedder not found: ${EMBEDDER_PATH}" >&2
    exit 2
fi
if [[ ! -w "${RESULT_ROOT}" ]]; then
    echo "error: result root is not writable: ${RESULT_ROOT}" >&2
    exit 2
fi
if [[ ! -w "$(dirname "${RESIDUAL_EMBED_CACHE_PATH}")" ]]; then
    echo "error: residual embed cache directory is not writable" >&2
    exit 2
fi
if [[ "${RSS_PROFILE_MODE}" != "deploy_light" ]]; then
    echo "error: Phase3D full run requires RSS_PROFILE_MODE=deploy_light" >&2
    exit 2
fi
if [[ "${SSPM_TRAIN_DATA_MODE}" != "stream_event" ]]; then
    echo "error: Phase3D full run requires SSPM_TRAIN_DATA_MODE=stream_event" >&2
    exit 2
fi
case "${STAGE}" in
    train_base|infer_ablation|all) ;;
    *)
        echo "error: unknown STAGE=${STAGE}" >&2
        exit 2
        ;;
esac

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

base_checkpoint_path() {
    local family="$1"
    printf '%s/%s_%s.pkl' "${CHECKPOINT_ROOT}" "${DATASET}" "${family}"
}

common_args=(
    --dataset "${DATASET}"
    --result_root "${RESULT_ROOT}"
    --max_train_events 0
    --max_ref_events 0
    --max_test_events 0
    --event_score_mode res_only
    --event_threshold_mode validation_max
    --pretrained_residual_embedder_path "${EMBEDDER_PATH}"
    --residual_embed_cache_mode auto
    --residual_embed_cache_path "${RESIDUAL_EMBED_CACHE_PATH}"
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
    --sspm_early_stop_min_delta "${SSPM_EARLY_STOP_MIN_DELTA}"
    --sspm_early_stop_patience "${SSPM_EARLY_STOP_PATIENCE}"
    --sspm_train_batch_events "${SSPM_TRAIN_BATCH_EVENTS}"
    --sspm_update_gate_q_min "${SSPM_UPDATE_GATE_Q_MIN}"
    --sspm_update_gate_eta "${SSPM_UPDATE_GATE_ETA}"
    --sspm_state_merge_scope same_type
    --sspm_state_merge_trunc_ratio 0.50
    --sspm_state_merge_use_rfft true
    --sspm_state_merge_use_real_only true
    --sspm_state_merge_normalize l2
    --sspm_state_merge_eps 1e-8
    --sspm_state_merge_random_prob 0.02
    --sspm_state_merge_random_seed 0
    --rss_profile_mode "${RSS_PROFILE_MODE}"
    --write_raw_alerts false
    --write_analysis_outputs false
    --sspm_state_merge_write_diagnostics false
    --print_summary
)

run_command() {
    local key="$1"
    local label="$2"
    local out_tag="$3"
    shift 3
    local result_dir="${RESULT_ROOT}/${out_tag}"
    local log_path="${LOG_DIR}/${out_tag}.log"
    local cmd=("${PYTHON_BIN}" "scripts/tflr_light/causal_semantics_slim.py" "$@")

    if is_true "${SKIP_EXISTING}" && [[ -s "${result_dir}/eval_causal_semantics_slim.json" ]]; then
        echo "===== SKIP ${key} existing ${result_dir}/eval_causal_semantics_slim.json ====="
        return 0
    fi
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
        echo "===== FAIL_DETAIL python_status=${python_status} tee_status=${tee_status} ====="
        if is_true "${STOP_ON_FAIL}"; then
            exit "${status}"
        fi
        return "${status}"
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
    local out_tag="${DATASET}_${family}_BASE_FULL"
    local checkpoint_path
    checkpoint_path="$(base_checkpoint_path "${family}_BASE_FULL")"
    local args=(
        "${common_args[@]}"
        --out_tag "${out_tag}"
        --sspm_train_mode train_and_save
        --sspm_train_data_mode "${SSPM_TRAIN_DATA_MODE}"
        --sspm_checkpoint_path "${checkpoint_path}"
        --sspm_base_checkpoint_root "${CHECKPOINT_ROOT}"
        --sspm_epochs "${SSPM_EPOCHS}"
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
    run_command "${family}_BASE_FULL" "${family} base train" "${out_tag}" "${args[@]}"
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
    checkpoint_path="$(base_checkpoint_path "${family}_BASE_FULL")"
    if [[ ! -f "${checkpoint_path}" ]] && ! is_true "${DRY_RUN}"; then
        echo "error: required checkpoint not found for ${key}: ${checkpoint_path}" >&2
        exit 2
    fi
    local args=(
        "${common_args[@]}"
        --out_tag "${out_tag}"
        --sspm_train_mode load_and_infer
        --sspm_train_data_mode "${SSPM_TRAIN_DATA_MODE}"
        --sspm_checkpoint_path "${checkpoint_path}"
        --sspm_base_checkpoint_root "${CHECKPOINT_ROOT}"
        --sspm_epochs "${SSPM_EPOCHS}"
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
    run_command "${key}" "${family} inference" "${out_tag}" "${args[@]}"
}

overall_status=0

if [[ "${STAGE}" == "train_base" || "${STAGE}" == "all" ]]; then
    run_base E2 ema_fixed none legacy none 0 || overall_status=1
    run_base E3 real_diag_learnable none legacy none 1 || overall_status=1
    run_base E4 s4d_complex_node none legacy none 0 || overall_status=1
    run_base E5 ema_fixed quantile var_calibrated action_diag 0 || overall_status=1
fi

if [[ "${STAGE}" == "infer_ablation" || "${STAGE}" == "all" ]]; then
    run_infer E2_NONE E2 "${DATASET}_E2_NONE" \
        ema_fixed none 0.98 none legacy none || overall_status=1
    run_infer E2_OFSM_TIME_DOMAIN_T098 E2 "${DATASET}_E2_OFSM_TIME_DOMAIN_T098" \
        ema_fixed online_time_domain 0.98 none legacy none || overall_status=1
    run_infer E2_OFSM_RANDOM E2 "${DATASET}_E2_OFSM_RANDOM" \
        ema_fixed random 0.98 none legacy none || overall_status=1
    run_infer E2_OFSM_FOURIER_T085 E2 "${DATASET}_E2_OFSM_FOURIER_T085" \
        ema_fixed online_fourier 0.85 none legacy none || overall_status=1
    run_infer E2_OFSM_FOURIER_T090 E2 "${DATASET}_E2_OFSM_FOURIER_T090" \
        ema_fixed online_fourier 0.90 none legacy none || overall_status=1
    run_infer E2_OFSM_FOURIER_T095 E2 "${DATASET}_E2_OFSM_FOURIER_T095" \
        ema_fixed online_fourier 0.95 none legacy none || overall_status=1
    run_infer E2_OFSM_FOURIER_T098 E2 "${DATASET}_E2_OFSM_FOURIER_T098" \
        ema_fixed online_fourier 0.98 none legacy none || overall_status=1
    run_infer E3_NONE E3 "${DATASET}_E3_NONE" \
        real_diag_learnable none 0.98 none legacy none || overall_status=1
    run_infer E3_OFSM_FOURIER_T098 E3 "${DATASET}_E3_OFSM_FOURIER_T098" \
        real_diag_learnable online_fourier 0.98 none legacy none || overall_status=1
    run_infer E4_NONE E4 "${DATASET}_E4_NONE" \
        s4d_complex_node none 0.98 none legacy none || overall_status=1
    run_infer E4_OFSM_FOURIER_T098 E4 "${DATASET}_E4_OFSM_FOURIER_T098" \
        s4d_complex_node online_fourier 0.98 none legacy none || overall_status=1
    run_infer E5_NONE E5 "${DATASET}_E5_NONE" \
        ema_fixed none 0.98 quantile var_calibrated action_diag || overall_status=1
    run_infer E5_OFSM_FOURIER_T098 E5 "${DATASET}_E5_OFSM_FOURIER_T098" \
        ema_fixed online_fourier 0.98 quantile var_calibrated action_diag || overall_status=1
fi

if [[ "${RUN_ONLY}" != "ALL" && "${overall_status}" -eq 0 ]]; then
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

exit "${overall_status}"
