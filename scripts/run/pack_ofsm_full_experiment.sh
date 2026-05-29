#!/usr/bin/env bash
set -euo pipefail

# Build a remote-transfer package for OFSM checkpoint-fanout and Phase3E precompute.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

DRY_RUN="${DRY_RUN:-0}"
STAMP="$(date +%Y%m%d_%H%M%S)"
DIST_DIR="${DIST_DIR:-${REPO_ROOT}/dist}"
ARCHIVE_PATH="${DIST_DIR}/ofsm_full_experiment_${STAMP}.tar.gz"
MANIFEST_PATH="${DIST_DIR}/ofsm_full_experiment_manifest.txt"
README_PATH="${DIST_DIR}/README_RUN_OFSM_FULL_ON_REMOTE.md"

mkdir -p "${DIST_DIR}"

if [[ ! -f "${README_PATH}" ]]; then
    echo "error: missing ${README_PATH}" >&2
    exit 2
fi
if ! compgen -G "outputs/models/residual_word2vec/*.pkl" >/dev/null; then
    echo "error: no residual Word2Vec pkl found under outputs/models/residual_word2vec" >&2
    exit 2
fi

INCLUDE_PATHS=(
    tflr_light
    scripts/tflr_light
    scripts/run
    configs
    outputs/models/residual_word2vec
)

SAFE_DOC_PATHS=(
    docs/Phase3E.md
    docs/superpowers/specs/2026-05-26-phase3d-rss-stream-checkpoint-design.md
    docs/superpowers/specs/2026-05-26-phase3e-node-action-semantic-design.md
)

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
    outputs/cache/phase3e/node_embeddings
    outputs/cache/phase3e/action_embeddings
    outputs/cache/phase3e/event_indices
    outputs/cache/phase3e/x_context
    outputs/reports/phase3e_residual_word2vec_node_action_coverage_audit.json
)

SECRET_MARKERS=(
    "123""456"
    "CLAD_DB_PASSWORD""="
    "password"" is"
)

BLOCKED_PACKAGE_PATHS=(
    "docs/rss_""requirements.md"
)

EXCLUDES=(
    "--exclude=.git"
    "--exclude=.env"
    "--exclude=__pycache__"
    "--exclude=*.pyc"
    "--exclude=*.dump"
    "--exclude=*.sql"
    "--exclude=outputs/results"
    "--exclude=logs"
    "--exclude=*.log"
    "--exclude=online_event_alerts*.csv"
    "--exclude=metrics.json"
    "--exclude=profiling*.csv"
    "--exclude=state_merge_*.csv"
    "--exclude=alert_feature_dump.csv"
    "--exclude=fp_tp_*.csv"
    "--exclude=ofsm_alert_merge_analysis.csv"
)

is_excluded_path() {
    case "$1" in
        .git|.git/*|*/.git|*/.git/*|*/.env|*.pyc|*.dump|*.sql|*.log)
            return 0
            ;;
        *__pycache__*|outputs/results|outputs/results/*|logs|logs/*)
            return 0
            ;;
        online_event_alerts*.csv|*/online_event_alerts*.csv)
            return 0
            ;;
        metrics.json|*/metrics.json|profiling*.csv|*/profiling*.csv)
            return 0
            ;;
        state_merge_*.csv|*/state_merge_*.csv)
            return 0
            ;;
        alert_feature_dump.csv|*/alert_feature_dump.csv)
            return 0
            ;;
        fp_tp_*.csv|*/fp_tp_*.csv|ofsm_alert_merge_analysis.csv)
            return 0
            ;;
        */ofsm_alert_merge_analysis.csv)
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

add_planned_path() {
    local path="$1"
    local file
    if [[ -f "${path}" ]]; then
        if ! is_excluded_path "${path}"; then
            PLANNED_FILE_PATHS+=("${path}")
        fi
        return 0
    fi
    if [[ -d "${path}" ]]; then
        while IFS= read -r file; do
            if ! is_excluded_path "${file}"; then
                PLANNED_FILE_PATHS+=("${file}")
            fi
        done < <(find "${path}" -type f | sort)
        return 0
    fi
    echo "error: missing package path: ${path}" >&2
    exit 2
}

for path in "${PHASE3E_PATHS[@]}"; do
    if [[ ! -e "${path}" ]]; then
        echo "error: missing Phase3E package path: ${path}" >&2
        exit 2
    fi
done
for path in "${SAFE_DOC_PATHS[@]}"; do
    if [[ ! -f "${path}" ]]; then
        echo "error: missing safe package doc: ${path}" >&2
        exit 2
    fi
done

PLANNED_FILE_PATHS=()
for path in "${INCLUDE_PATHS[@]}" "${SAFE_DOC_PATHS[@]}" "${README_PATH#${REPO_ROOT}/}"; do
    add_planned_path "${path}"
done
PLANNED_FILE_PATHS+=("${MANIFEST_PATH#${REPO_ROOT}/}")

for path in "${PLANNED_FILE_PATHS[@]}"; do
    for blocked_path in "${BLOCKED_PACKAGE_PATHS[@]}"; do
        if [[ "${path}" == "${blocked_path}" ]]; then
            echo "error: blocked package path selected: ${blocked_path}" >&2
            exit 2
        fi
    done
    if [[ -f "${path}" && "${path}" != "${MANIFEST_PATH#${REPO_ROOT}/}" ]]; then
        for marker in "${SECRET_MARKERS[@]}"; do
            if grep -I -F -q "${marker}" "${path}"; then
                echo "error: package file failed secret marker check: ${path}" >&2
                exit 2
            fi
        done
    fi
done

{
echo "archive=${ARCHIVE_PATH}"
echo "created_at=${STAMP}"
echo "phase=Phase3D Stream-Train Checkpoint Fanout + Phase3E precompute references"
printf 'include=%s\n' "${INCLUDE_PATHS[@]}"
printf 'safe_doc=%s\n' "${SAFE_DOC_PATHS[@]}"
printf 'planned_file=%s\n' "${PLANNED_FILE_PATHS[@]}"
printf 'phase3e_path=%s\n' "${PHASE3E_PATHS[@]}"
printf 'phase3e_artifact_ref=%s\n' "${PHASE3E_ARTIFACT_REFS[@]}"
printf 'exclude=%s\n' "${EXCLUDES[@]}"
} > "${MANIFEST_PATH}"

for marker in "${SECRET_MARKERS[@]}"; do
    if grep -I -F -q "${marker}" "${MANIFEST_PATH}"; then
        echo "error: package manifest failed secret marker check" >&2
        exit 2
    fi
done
for blocked_path in "${BLOCKED_PACKAGE_PATHS[@]}"; do
    if grep -F -q "${blocked_path}" "${MANIFEST_PATH}"; then
        echo "error: package manifest contains blocked path: ${blocked_path}" >&2
        exit 2
    fi
done

if [[ "${DRY_RUN}" == "1" || "${DRY_RUN}" == "true" ]]; then
    echo "DRY_RUN archive=${ARCHIVE_PATH}"
    echo "DRY_RUN manifest=${MANIFEST_PATH}"
    echo "DRY_RUN readme=${README_PATH}"
    printf 'DRY_RUN phase3e_path=%s\n' "${PHASE3E_PATHS[@]}"
    printf 'DRY_RUN phase3e_artifact_ref=%s\n' "${PHASE3E_ARTIFACT_REFS[@]}"
    exit 0
fi

tar -czf "${ARCHIVE_PATH}" "${EXCLUDES[@]}" "${INCLUDE_PATHS[@]}" \
    "${SAFE_DOC_PATHS[@]}" \
    "${MANIFEST_PATH#${REPO_ROOT}/}" \
    "${README_PATH#${REPO_ROOT}/}"

echo "archive=${ARCHIVE_PATH}"
echo "manifest=${MANIFEST_PATH}"
echo "readme=${README_PATH}"
