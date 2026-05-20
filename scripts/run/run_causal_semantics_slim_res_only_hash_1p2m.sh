#!/usr/bin/env bash
set -euo pipefail

# CADETS/THEIA 1.2M-event RES_ONLY_HASH runner for residual semantics diagnostics.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
BASE_RUNNER="${REPO_ROOT}/scripts/run/run_causal_semantics_slim_e3_1p2m.sh"

export DATASETS="${DATASETS:-CADETS_E3 THEIA_E3}"
export OUT_SUFFIX="${OUT_SUFFIX:-RES_ONLY_HASH_LATENT64_RANK8_1P2M}"
export MAX_TEST_EVENTS="${MAX_TEST_EVENTS:-1200000}"
export EXPECTED_ALERT_HORIZON_EVENTS="${EXPECTED_ALERT_HORIZON_EVENTS:-1200000}"
export LATENT_DIM="${LATENT_DIM:-64}"
export RANK="${RANK:-8}"
export EVENT_SCORE_MODE="${EVENT_SCORE_MODE:-res_only}"
export SEMANTIC_EMBEDDING_METHOD="${SEMANTIC_EMBEDDING_METHOD:-hash_sketch}"
export SSPM_CONTEXT_MODE="${SSPM_CONTEXT_MODE:-no_action}"
export THEIA_NETFLOW_POLICY="${THEIA_NETFLOW_POLICY:-fixed}"
export LATENT_DIM_POLICY="${LATENT_DIM_POLICY:-fixed}"
export PRECOMPUTE_CACHE_MODE="${PRECOMPUTE_CACHE_MODE:-auto}"
export PROGRESS_INTERVAL_EVENTS="${PROGRESS_INTERVAL_EVENTS:-100000}"
export LOG_DIR="${LOG_DIR:-${REPO_ROOT}/logs/causal_semantics_slim_res_only_hash_1p2m}"

exec "${BASE_RUNNER}"
