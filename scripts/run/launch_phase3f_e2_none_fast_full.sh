#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "${REPO_ROOT}"

mkdir -p outputs/results/nohup_logs

stamp="$(date +%Y%m%d_%H%M%S)"
log_path="outputs/results/nohup_logs/cadets_e3_phase3f_e2_none_fast_full_${stamp}.log"
pid_path="outputs/results/nohup_logs/cadets_e3_phase3f_e2_none_fast_full.pid"

nohup bash -c '
  set -euo pipefail
  export CLAD_DB_HOST="${CLAD_DB_HOST:-localhost}"
  export CLAD_DB_USER="${CLAD_DB_USER:-postgres}"
  export CLAD_DB_PORT="${CLAD_DB_PORT:-5433}"
  export CLAD_DB_PASSWORD="${CLAD_DB_PASSWORD:?CLAD_DB_PASSWORD is required}"
  export STAGE=infer_ablation
  export RUN_ONLY=E2_NONE
  export RSS_PROFILE_MODE=online_minimal
  export SSPM_INFER_FAST_PATH=true
  export SSPM_INFER_CHUNK_EVENTS=8192
  export EVENT_THRESHOLD_MODE=quantile
  export EVENT_THRESHOLD_QUANTILE=0.999
  export SSPM_TARGET_MODE=node_action_semantic_mean
  export NODE_WORD2VEC_SOURCE=residual_pretrained
  export SSPM_TRAIN_BACKEND=torch
  export SSPM_INFER_BACKEND=numpy
  bash scripts/run/run_cadets_e3_phase3e_node_action_semantic_full.sh
' > "${log_path}" 2>&1 &

pid="$!"
printf '%s\n' "${pid}" > "${pid_path}"
printf 'pid=%s\nlog=%s\npid_file=%s\n' "${pid}" "${log_path}" "${pid_path}"
