# TFLR-main Deployment Snapshot

This repository is a streaming provenance/anomaly detection project for E3
datasets. The current deployable direction is an online, leakage-free detector
with validation-calibrated alerts and explainable event/node evidence.

Read `AGENTS.md` before changing code, running experiments, or interpreting
results.

## Active Entry Points

- `scripts/tflr_light/causal_semantics.py`
  - Current online alert pipeline.
  - Produces `online_event_alerts.csv`, `online_node_alerts.csv`,
    confirmed alert CSVs, and `eval_causal_semantics.json`.
- `scripts/run/run_tflr_cssm_e3_serial_full.sh`
  - Serial full E3 CSSM/TFLR forensic validation runner.
- `scripts/run/run_tflr_light_theia.sh`
  - Legacy low-rank TFLR runner used by CSSM/forensic experiments.

Deprecated runners live in `scripts/run/deprecated/` and are not deployment
entry points.

## Current Active Results

The active result directory is intentionally small:

```text
outputs/results/tflr_light/
```

It keeps only current important references:

- `*_CAUSAL_SEMANTICS_BUDGET1000_1P2M`
- `CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET3000_1P2M`
- `CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL`
- `CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`
- `CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL`
- `CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`
- `CADETS_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL`
- `THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL`
- `THEIA_E3_TFLR_INTRINSIC_FIRST_FULL`
- `THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL`

Old failed, diagnostic, smoke, and ablation outputs were moved to:

```text
outputs/archive_20260512_redeploy/
```

## Method Summary

The current online method:

1. Reads events in chronological order.
2. Builds train-only semantic rarity and role/field statistics.
3. Fits a lightweight low-rank residual predictor on benign train events.
4. Uses validation only for threshold/calibration.
5. Scores test events online with current/past state only.
6. Emits immediate and bounded-delay event/node alerts.
7. Loads labels only after inference for metrics.

See `TFLR_CURRENT_METHOD.md` and
`docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md` for the concise method details.

## Environment

Known local environment shape. Provide `CLAD_DB_PASSWORD` from the shell
environment; no password default is stored in this repository.

```bash
PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python
CLAD_DB_HOST=localhost
CLAD_DB_USER=postgres
CLAD_DB_PASSWORD=...
CLAD_DB_PORT=5433
CLAD_SUBJECT_NODE_TABLE=subject_node_table
```

## Minimal Online Run

```bash
env PYTHONUNBUFFERED=1 \
  CLAD_DB_HOST=localhost \
  CLAD_DB_USER=postgres \
  CLAD_DB_PASSWORD=... \
  CLAD_DB_PORT=5433 \
  CLAD_SUBJECT_NODE_TABLE=subject_node_table \
  /home/zhanzhongwei/.conda/envs/clad/bin/python \
  scripts/tflr_light/causal_semantics.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag CLEARSCOPE_E3_CAUSAL_SEMANTICS_DEPLOY_CHECK \
  --result_root outputs/results/tflr_light \
  --fetch_size 100000 \
  --max_train_events 200000 \
  --max_ref_events 62748 \
  --max_test_events 1200000 \
  --online_expected_alert_budget 1000 \
  --online_expected_alert_horizon_events 1200000 \
  --print_summary
```

For long full runs, use `nohup` and write logs under `logs/`.
