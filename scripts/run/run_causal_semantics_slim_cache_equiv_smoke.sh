#!/usr/bin/env bash
set -euo pipefail

# Bounded DB smoke that checks cache off/force/auto produce equivalent outputs.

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
: "${CLAD_DB_PASSWORD:?Set CLAD_DB_PASSWORD in the environment before cache smoke.}"

DATASET="${DATASET:-CLEARSCOPE_E3}"
RESULT_ROOT="${RESULT_ROOT:-${REPO_ROOT}/outputs/results/tflr_light}"
LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs/causal_semantics_slim_cache_equiv}"
FETCH_SIZE="${FETCH_SIZE:-1000}"
MAX_TRAIN_EVENTS="${MAX_TRAIN_EVENTS:-100}"
MAX_REF_EVENTS="${MAX_REF_EVENTS:-100}"
MAX_TEST_EVENTS="${MAX_TEST_EVENTS:-200}"
EXPECTED_EVENT_ALERT_BUDGET="${EXPECTED_EVENT_ALERT_BUDGET:-10}"
EXPECTED_ALERT_HORIZON_EVENTS="${EXPECTED_ALERT_HORIZON_EVENTS:-200}"
PROGRESS_INTERVAL_EVENTS="${PROGRESS_INTERVAL_EVENTS:-1000}"
DB_STREAM_MODE="${DB_STREAM_MODE:-auto}"
EVENT_SCORE_MODE="${EVENT_SCORE_MODE:-sem_res}"
NODE_POOL_SCORE_MODE="${NODE_POOL_SCORE_MODE:-base_conf}"
NODE_POOL_TOPK_VALUES="${NODE_POOL_TOPK_VALUES:-100,500,1000,3000}"
DEFAULT_CACHE_DIR="${REPO_ROOT}/outputs/cache/causal_semantics_slim_equiv"
PRECOMPUTE_CACHE_DIR="${PRECOMPUTE_CACHE_DIR:-${DEFAULT_CACHE_DIR}}"
PROCESS_SEMANTICS_CONFIG="${PROCESS_SEMANTICS_CONFIG:-configs/process_semantics.yaml}"
SLIM_SPLIT_OVERRIDE="${SLIM_SPLIT_OVERRIDE:-1}"
PROCESS_SEMANTIC_AUDIT="${PROCESS_SEMANTIC_AUDIT:-0}"
WRITE_LEGACY_EVAL_ALIAS="${WRITE_LEGACY_EVAL_ALIAS:-0}"
VERBOSE="${VERBOSE:-0}"

CACHE_OFF_TAG="${CACHE_OFF_TAG:-${DATASET}_CACHE_OFF_EQUIV}"
CACHE_FORCE_TAG="${CACHE_FORCE_TAG:-${DATASET}_CACHE_FORCE_EQUIV}"
CACHE_HIT_TAG="${CACHE_HIT_TAG:-${DATASET}_CACHE_HIT_EQUIV}"

mkdir -p "${LOG_DIR}" "${PRECOMPUTE_CACHE_DIR}"

is_true() {
    case "${1:-0}" in
        1|true|TRUE|yes|YES|on|ON) return 0 ;;
        *) return 1 ;;
    esac
}

run_one() {
    local tag="$1"
    local cache_mode="$2"
    local log_path="${LOG_DIR}/${tag}.log"
    local extra_args=()

    if is_true "${SLIM_SPLIT_OVERRIDE}"; then
        extra_args+=(--slim_split_override)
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

    echo "===== START ${tag} cache_mode=${cache_mode} $(date) ====="
    "${PYTHON_BIN}" "${REPO_ROOT}/scripts/tflr_light/causal_semantics_slim.py" \
        --dataset "${DATASET}" \
        --out_tag "${tag}" \
        --result_root "${RESULT_ROOT}" \
        --fetch_size "${FETCH_SIZE}" \
        --max_train_events "${MAX_TRAIN_EVENTS}" \
        --max_ref_events "${MAX_REF_EVENTS}" \
        --max_test_events "${MAX_TEST_EVENTS}" \
        --expected_event_alert_budget "${EXPECTED_EVENT_ALERT_BUDGET}" \
        --expected_alert_horizon_events "${EXPECTED_ALERT_HORIZON_EVENTS}" \
        --progress_interval_events "${PROGRESS_INTERVAL_EVENTS}" \
        --db_stream_mode "${DB_STREAM_MODE}" \
        --event_score_mode "${EVENT_SCORE_MODE}" \
        --node_pool_score_mode "${NODE_POOL_SCORE_MODE}" \
        --node_pool_topk_values "${NODE_POOL_TOPK_VALUES}" \
        --precompute_cache_mode "${cache_mode}" \
        --precompute_cache_dir "${PRECOMPUTE_CACHE_DIR}" \
        --process_semantics_config "${PROCESS_SEMANTICS_CONFIG}" \
        "${extra_args[@]}" \
        --print_summary \
        2>&1 | tee "${log_path}"
    echo "===== DONE ${tag} cache_mode=${cache_mode} $(date) ====="
}

run_one "${CACHE_OFF_TAG}" off
run_one "${CACHE_FORCE_TAG}" force
run_one "${CACHE_HIT_TAG}" auto

"${PYTHON_BIN}" - "${RESULT_ROOT}" "${CACHE_OFF_TAG}" "${CACHE_FORCE_TAG}" "${CACHE_HIT_TAG}" <<'PY'
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any


def raw_csv_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_eval(result_root: Path, tag: str) -> dict[str, Any]:
    path = result_root / tag / "eval_causal_semantics_slim.json"
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def event_threshold(payload: dict[str, Any]) -> Any:
    summary = payload.get("validation_event_score_summary", {})
    if isinstance(summary, dict):
        return summary.get("threshold")
    return None


def primary_metrics(payload: dict[str, Any]) -> Any:
    metrics = payload.get("primary_online_metrics", {})
    if isinstance(metrics, dict):
        return metrics
    return None


def output_summary(result_root: Path, tag: str) -> dict[str, Any]:
    result_dir = result_root / tag
    payload = load_eval(result_root, tag)
    raw_digests = {
        name: raw_csv_digest(result_dir / name)
        for name in (
            "online_event_alerts.raw.csv",
            "online_confirmed_event_alerts.raw.csv",
            "final_node_pool_alerts.raw.csv",
        )
    }
    return {
        "raw_csv_digest": raw_digests,
        "event_threshold": event_threshold(payload),
        "primary_online_metrics": primary_metrics(payload),
    }


result_root = Path(sys.argv[1])
tags = sys.argv[2:]
summaries = {tag: output_summary(result_root, tag) for tag in tags}
baseline_tag = tags[0]
baseline = summaries[baseline_tag]
failures = {
    tag: summary
    for tag, summary in summaries.items()
    if tag != baseline_tag and summary != baseline
}
if failures:
    print(json.dumps({"baseline": baseline, "failures": failures}, indent=2, sort_keys=True))
    raise SystemExit(1)

print(json.dumps(summaries, indent=2, sort_keys=True))
PY
