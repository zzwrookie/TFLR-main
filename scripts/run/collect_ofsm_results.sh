#!/usr/bin/env bash
set -euo pipefail

# Generate Phase3D OFSM comparison CSVs from completed checkpoint-fanout run directories.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

DEFAULT_PY="/home/zhanzhongwei/.conda/envs/clad/bin/python"
if [[ -x "${DEFAULT_PY}" ]]; then
    PYTHON_BIN="${PYTHON_BIN:-${DEFAULT_PY}}"
else
    PYTHON_BIN="${PYTHON_BIN:-python}"
fi

RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
OUT_DIR="${OUT_DIR:-${RESULT_ROOT}}"
mkdir -p "${OUT_DIR}"

E2_TAGS=(
    CADETS_E3_E2_NONE
    CADETS_E3_E2_OFSM_TIME_DOMAIN_T098
    CADETS_E3_E2_OFSM_RANDOM
    CADETS_E3_E2_OFSM_FOURIER_T085
    CADETS_E3_E2_OFSM_FOURIER_T090
    CADETS_E3_E2_OFSM_FOURIER_T095
    CADETS_E3_E2_OFSM_FOURIER_T098
)
MODEL_TAGS=(
    CADETS_E3_E2_NONE
    CADETS_E3_E2_OFSM_FOURIER_T098
    CADETS_E3_E3_NONE
    CADETS_E3_E3_OFSM_FOURIER_T098
    CADETS_E3_E4_NONE
    CADETS_E3_E4_OFSM_FOURIER_T098
    CADETS_E3_E5_NONE
    CADETS_E3_E5_OFSM_FOURIER_T098
)
THRESHOLD_TAGS=(
    CADETS_E3_E2_NONE
    CADETS_E3_E2_OFSM_FOURIER_T085
    CADETS_E3_E2_OFSM_FOURIER_T090
    CADETS_E3_E2_OFSM_FOURIER_T095
    CADETS_E3_E2_OFSM_FOURIER_T098
)

run_comparison() {
    local kind="$1"
    local output_csv="$2"
    shift 2
    "${PYTHON_BIN}" scripts/tflr_light/ofsm_compression_comparison.py \
        --result_root "${RESULT_ROOT}" \
        --run_tags "$@" \
        --comparison_kind "${kind}" \
        --output_csv "${output_csv}"
}

run_comparison e2_ofsm "${OUT_DIR}/ofsm_ablation_e2_comparison.csv" "${E2_TAGS[@]}"
run_comparison model_ablation "${OUT_DIR}/ofsm_model_ablation_comparison.csv" "${MODEL_TAGS[@]}"
run_comparison e2_threshold "${OUT_DIR}/ofsm_threshold_e2_comparison.csv" "${THRESHOLD_TAGS[@]}"

echo "wrote ${OUT_DIR}/ofsm_ablation_e2_comparison.csv"
echo "wrote ${OUT_DIR}/ofsm_model_ablation_comparison.csv"
echo "wrote ${OUT_DIR}/ofsm_threshold_e2_comparison.csv"
