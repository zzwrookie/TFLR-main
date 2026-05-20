#!/usr/bin/env bash
set -euo pipefail

# Lightweight Temporal Provenance Normality Model E3 diagnostic runner.
#
# Phase purpose:
#   P1 builds train-only categorical encoders and verifies deterministic
#   streaming validation/test encoding.
#   P2 trains the lightweight temporal normality core on train only, calibrates
#   an online threshold on validation only, and emits streaming event alerts.
#   P3/P5 attach labels only after raw online alerts are emitted, then report
#   event/node TP/FP, delay, throughput, RSS, and baseline comparison.
#
# Leakage:
#   Vocabularies and normality tables are fit only from train rows.
#   Validation/test rows are encoded after freeze with deterministic UNK.
#   Thresholds are calibrated from validation scores only. Ground truth is not
#   used before scoring; GT is loaded only for post-stream evaluation.

PY="${PYTHON_BIN:-/home/zhanzhongwei/.conda/envs/clad/bin/python}"
RESULT_ROOT="${RESULT_ROOT:-outputs/results/tflr_light}"
PHASE="${PHASE:-p2}"
FETCH_SIZE="${FETCH_SIZE:-100000}"
MAX_TRAIN_EVENTS="${MAX_TRAIN_EVENTS:-200000}"
MAX_REF_EVENTS="${MAX_REF_EVENTS:-62748}"
MAX_TEST_EVENTS="${MAX_TEST_EVENTS:-1200000}"
STREAM_CHECK_MAX_EVENTS="${STREAM_CHECK_MAX_EVENTS:-200000}"
PROGRESS_INTERVAL_EVENTS="${PROGRESS_INTERVAL_EVENTS:-250000}"
DATASETS="${DATASETS:-CLEARSCOPE_E3 CADETS_E3 THEIA_E3}"
OUT_SUFFIX="${OUT_SUFFIX:-LTPNM_P3P5_BUDGET1000_1P2M}"
EXPECTED_ALERT_BUDGET="${EXPECTED_ALERT_BUDGET:-1000}"
EXPECTED_ALERT_HORIZON_EVENTS="${EXPECTED_ALERT_HORIZON_EVENTS:-1200000}"
ONLINE_MAX_EVENT_ALERTS="${ONLINE_MAX_EVENT_ALERTS:-200000}"
ONLINE_MAX_NODE_ALERTS="${ONLINE_MAX_NODE_ALERTS:-200000}"
SMOOTHING="${SMOOTHING:-1.0}"
RAW_WEIGHT="${RAW_WEIGHT:-0.25}"
RAW_CAP="${RAW_CAP:-4.0}"
MEMORY_DIM="${MEMORY_DIM:-16}"
MEMORY_ALPHA="${MEMORY_ALPHA:-0.10}"
EDGE_MAX_KEYS="${EDGE_MAX_KEYS:-500000}"
SCORE_MODE="${SCORE_MODE:-fixed}"
RCG_EPOCHS="${RCG_EPOCHS:-4}"
RCG_LEARNING_RATE="${RCG_LEARNING_RATE:-0.08}"
RCG_L2="${RCG_L2:-0.001}"
RCG_SYNTHETIC_PER_EVENT="${RCG_SYNTHETIC_PER_EVENT:-2}"
RCG_MAX_TRACE_EVENTS="${RCG_MAX_TRACE_EVENTS:-200000}"
RCG_EDGE_ONLY_PENALTY="${RCG_EDGE_ONLY_PENALTY:-0.35}"
RCG_Q_HIGH="${RCG_Q_HIGH:-0.95}"
RCG_UNIFORM_PRIOR_WEIGHT="${RCG_UNIFORM_PRIOR_WEIGHT:-0.35}"
RCG_SEED="${RCG_SEED:-13}"

for DATASET in ${DATASETS}; do
  OUT_TAG="${DATASET}_${OUT_SUFFIX}"
  echo "===== START ${DATASET} phase=${PHASE} out=${OUT_TAG} $(date) ====="
  "${PY}" scripts/tflr_light/run_ltpnm.py \
    --dataset "${DATASET}" \
    --out_tag "${OUT_TAG}" \
    --result_root "${RESULT_ROOT}" \
    --phase "${PHASE}" \
    --fetch_size "${FETCH_SIZE}" \
    --max_train_events "${MAX_TRAIN_EVENTS}" \
    --max_ref_events "${MAX_REF_EVENTS}" \
    --max_test_events "${MAX_TEST_EVENTS}" \
    --stream_check_max_events "${STREAM_CHECK_MAX_EVENTS}" \
    --progress_interval_events "${PROGRESS_INTERVAL_EVENTS}" \
    --online_expected_alert_budget "${EXPECTED_ALERT_BUDGET}" \
    --online_expected_alert_horizon_events "${EXPECTED_ALERT_HORIZON_EVENTS}" \
    --online_max_event_alerts "${ONLINE_MAX_EVENT_ALERTS}" \
    --online_max_node_alerts "${ONLINE_MAX_NODE_ALERTS}" \
    --smoothing "${SMOOTHING}" \
    --raw_weight "${RAW_WEIGHT}" \
    --raw_cap "${RAW_CAP}" \
    --memory_dim "${MEMORY_DIM}" \
    --memory_alpha "${MEMORY_ALPHA}" \
    --edge_max_keys "${EDGE_MAX_KEYS}" \
    --score_mode "${SCORE_MODE}" \
    --rcg_epochs "${RCG_EPOCHS}" \
    --rcg_learning_rate "${RCG_LEARNING_RATE}" \
    --rcg_l2 "${RCG_L2}" \
    --rcg_synthetic_per_event "${RCG_SYNTHETIC_PER_EVENT}" \
    --rcg_max_trace_events "${RCG_MAX_TRACE_EVENTS}" \
    --rcg_edge_only_penalty "${RCG_EDGE_ONLY_PENALTY}" \
    --rcg_q_high "${RCG_Q_HIGH}" \
    --rcg_uniform_prior_weight "${RCG_UNIFORM_PRIOR_WEIGHT}" \
    --rcg_seed "${RCG_SEED}"
  echo "===== DONE ${DATASET} out=${OUT_TAG} $(date) ====="
done
