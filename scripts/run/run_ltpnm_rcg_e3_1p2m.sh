#!/usr/bin/env bash
set -euo pipefail

# Reliability-Calibrated Gating diagnostic for E3.
#
# Purpose:
#   Run the experimental LTPNM_RCG branch on the three E3 datasets with the
#   same 1.2M online-alert budget setting used by the LTPNM_P3P5 diagnostic.
#
# Leakage:
#   The runner keeps train, validation, and test roles separated. RCG weights
#   are fit from train-only component traces plus train-derived synthetic
#   perturbations. Validation is used only for expected-alert-budget threshold
#   calibration. Test labels are attached only after online alerts are emitted.
#
# Runtime:
#   This is expected to exceed one hour across all three datasets. Run it in
#   tmux or another background supervisor and monitor the log.

export PYTHON_BIN="${PYTHON_BIN:-/home/zhanzhongwei/.conda/envs/clad/bin/python}"
export PYTHONUNBUFFERED="${PYTHONUNBUFFERED:-1}"
export DATASETS="${DATASETS:-CLEARSCOPE_E3 CADETS_E3 THEIA_E3}"
export OUT_SUFFIX="${OUT_SUFFIX:-LTPNM_RCG_BUDGET1000_1P2M}"
export SCORE_MODE="${SCORE_MODE:-rcg}"
export EXPECTED_ALERT_BUDGET="${EXPECTED_ALERT_BUDGET:-1000}"
export EXPECTED_ALERT_HORIZON_EVENTS="${EXPECTED_ALERT_HORIZON_EVENTS:-1200000}"
export MAX_TRAIN_EVENTS="${MAX_TRAIN_EVENTS:-200000}"
export MAX_REF_EVENTS="${MAX_REF_EVENTS:-62748}"
export MAX_TEST_EVENTS="${MAX_TEST_EVENTS:-1200000}"
export STREAM_CHECK_MAX_EVENTS="${STREAM_CHECK_MAX_EVENTS:-200000}"
export PROGRESS_INTERVAL_EVENTS="${PROGRESS_INTERVAL_EVENTS:-250000}"
export RCG_EPOCHS="${RCG_EPOCHS:-4}"
export RCG_SYNTHETIC_PER_EVENT="${RCG_SYNTHETIC_PER_EVENT:-2}"
export RCG_MAX_TRACE_EVENTS="${RCG_MAX_TRACE_EVENTS:-200000}"
export RCG_EDGE_ONLY_PENALTY="${RCG_EDGE_ONLY_PENALTY:-0.35}"
export RCG_UNIFORM_PRIOR_WEIGHT="${RCG_UNIFORM_PRIOR_WEIGHT:-0.35}"

bash scripts/run/run_ltpnm_e3_1p2m.sh
