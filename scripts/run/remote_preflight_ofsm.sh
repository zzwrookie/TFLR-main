#!/usr/bin/env bash
set -euo pipefail

# Preflight checks for OFSM checkpoint-fanout deployment. Never prints secrets.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

DEFAULT_PY="/home/zhanzhongwei/.conda/envs/clad/bin/python"
if [[ -x "${DEFAULT_PY}" ]]; then
    PYTHON_BIN="${PYTHON_BIN:-${DEFAULT_PY}}"
else
    PYTHON_BIN="${PYTHON_BIN:-python}"
fi

DATASET="${DATASET:-CADETS_E3}"
RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
RSS_PROFILE_MODE="${RSS_PROFILE_MODE:-deploy_light}"
SSPM_TRAIN_DATA_MODE="${SSPM_TRAIN_DATA_MODE:-stream_event}"
SSPM_BASE_CHECKPOINT_ROOT="${SSPM_BASE_CHECKPOINT_ROOT:-${REPO_ROOT}/outputs/models/sspm_phase3d}"
RESIDUAL_EMBED_CACHE_PATH="${RESIDUAL_EMBED_CACHE_PATH:-}"
PHASE3E_CACHE_ROOT="${PHASE3E_CACHE_ROOT:-${REPO_ROOT}/outputs/cache/phase3e}"
DRY_RUN="${DRY_RUN:-0}"
EMBEDDER_PATH="${PRETRAINED_RESIDUAL_EMBEDDER_PATH:-}"
if [[ -z "${EMBEDDER_PATH}" ]]; then
    EMBEDDER_PATH="outputs/models/residual_word2vec"
    EMBEDDER_PATH+="/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl"
fi
if [[ -z "${RESIDUAL_EMBED_CACHE_PATH}" ]]; then
    RESIDUAL_EMBED_CACHE_PATH="outputs/cache/residual_embeddings"
    RESIDUAL_EMBED_CACHE_PATH+="/${DATASET}_latent64_word2vec_cache.sqlite"
fi

is_true() {
    case "${1:-0}" in
        1|true|TRUE|yes|YES|on|ON) return 0 ;;
        *) return 1 ;;
    esac
}

echo "[preflight] dataset=${DATASET}"
"${PYTHON_BIN}" --version
"${PYTHON_BIN}" -c "import numpy,pandas,psycopg2,yaml; print('deps-ok')"

PHASE3E_PATHS=(
    scripts/run/run_cadets_e3_phase3e_node_action_semantic_full.sh
    scripts/run/check_phase3e_torch_cuda.sh
    tflr_light/phase3e_word2vec.py
    tflr_light/phase3e_semantic_tables.py
    tflr_light/phase3e_event_index.py
    tflr_light/phase3e_x_context.py
    tflr_light/phase3e_torch_train.py
)
PHASE3E_ARTIFACT_REFS=(
    "${PHASE3E_CACHE_ROOT}/node_embeddings/${DATASET}_latent64/node_embeddings.npy"
    "${PHASE3E_CACHE_ROOT}/action_embeddings/${DATASET}_latent64/action_embeddings.npy"
    "${PHASE3E_CACHE_ROOT}/event_indices/${DATASET}/event_index_train.memmap"
    "${PHASE3E_CACHE_ROOT}/event_indices/${DATASET}/event_index_validation.memmap"
    "${PHASE3E_CACHE_ROOT}/event_indices/${DATASET}/event_index_test.memmap"
    "${PHASE3E_CACHE_ROOT}/x_context/${DATASET}/X_context_ema_fixed.memmap"
    "${PHASE3E_CACHE_ROOT}/x_context/${DATASET}/X_context_s4d_complex_node.memmap"
)
for path in "${PHASE3E_PATHS[@]}"; do
    if [[ ! -e "${path}" ]]; then
        echo "error: missing Phase3E package path: ${path}" >&2
        exit 2
    fi
done
printf '[preflight] phase3e_artifact_ref=%s\n' "${PHASE3E_ARTIFACT_REFS[@]}"

if [[ ! -f "${EMBEDDER_PATH}" ]]; then
    echo "error: pretrained residual embedder not found: ${EMBEDDER_PATH}" >&2
    exit 2
fi
mkdir -p "${RESULT_ROOT}"
mkdir -p "${SSPM_BASE_CHECKPOINT_ROOT}" "$(dirname "${RESIDUAL_EMBED_CACHE_PATH}")"
if [[ ! -w "${RESULT_ROOT}" ]]; then
    echo "error: result root is not writable: ${RESULT_ROOT}" >&2
    exit 2
fi
if [[ ! -w "${SSPM_BASE_CHECKPOINT_ROOT}" ]]; then
    echo "error: checkpoint root is not writable: ${SSPM_BASE_CHECKPOINT_ROOT}" >&2
    exit 2
fi
if [[ ! -w "$(dirname "${RESIDUAL_EMBED_CACHE_PATH}")" ]]; then
    echo "error: residual embed cache directory is not writable" >&2
    exit 2
fi
if [[ "${RSS_PROFILE_MODE}" != "deploy_light" ]]; then
    echo "error: RSS_PROFILE_MODE must be deploy_light for Phase3D" >&2
    exit 2
fi
if [[ "${SSPM_TRAIN_DATA_MODE}" != "stream_event" ]]; then
    echo "error: SSPM_TRAIN_DATA_MODE must be stream_event for Phase3D" >&2
    exit 2
fi

if is_true "${DRY_RUN}"; then
    echo "[preflight] dry-run: DB connection check skipped"
else
    : "${CLAD_DB_HOST:?set CLAD_DB_HOST}"
    : "${CLAD_DB_USER:?set CLAD_DB_USER}"
    : "${CLAD_DB_PORT:?set CLAD_DB_PORT}"
    : "${CLAD_DB_PASSWORD:?set CLAD_DB_PASSWORD}"
    "${PYTHON_BIN}" - <<'PY'
import os
import psycopg2

conn = psycopg2.connect(
    host=os.environ["CLAD_DB_HOST"],
    user=os.environ["CLAD_DB_USER"],
    password=os.environ["CLAD_DB_PASSWORD"],
    port=int(os.environ["CLAD_DB_PORT"]),
    dbname="postgres",
)
conn.close()
print("db-ok")
PY
fi

RUN_ONLY=E5_NONE STAGE=infer_ablation DRY_RUN=1 RSS_PROFILE_MODE=deploy_light \
SSPM_TRAIN_DATA_MODE=stream_event \
    bash scripts/run/run_cadets_e3_ofsm_ablation_full.sh >/dev/null
echo "[preflight] runner dry-run ok"

STAGE=precompute DRY_RUN=1 PHASE3E_CACHE_ROOT="${PHASE3E_CACHE_ROOT}" \
    bash scripts/run/run_cadets_e3_phase3e_node_action_semantic_full.sh >/dev/null
echo "[preflight] phase3e runner dry-run ok"
