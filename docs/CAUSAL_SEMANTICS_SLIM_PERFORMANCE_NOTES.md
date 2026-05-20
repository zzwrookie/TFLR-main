# Causal Semantics Slim Performance Notes

Date: 2026-05-16

This note records the performance and validation pass for
`causal_semantics_slim`. It is a deployment/validation note, not a new method
claim.

## Goal

The goal of this pass was to reduce test-time memory pressure and make runtime
cost visible for `causal_semantics_slim`, while keeping the core detector and
evaluation boundary unchanged.

The default detection logic remains:

```text
semantic_tail = TailNormalize(semantic_NLL_core, validation_semantic_scores)
residual_tail = TailNormalize(SSPM_residual_score, validation_residual_scores)
event_score = 0.5 * semantic_tail + 0.5 * residual_tail
threshold = validation expected-alert-budget quantile
```

The default event alert budget remains `1000` over an expected alert horizon of
`1200000` events. Test events are still scored in stream order and before their
state updates.

## Key Changes

- Streaming raw CSV output: event alerts, confirmed event alerts, node-pool
  checkpoints, final node-pool rows, and profiling are written to disk instead
  of being kept only as in-memory lists.
- Disk-backed post-stream evaluation: evaluated CSVs are produced by reading
  raw CSVs after test scoring completes and then attaching labels.
- Lazy checkpoint computation: node-pool checkpoints are computed only when a
  checkpoint is emitted, not on every event.
- Bounded pending deque: confirmation candidates are held in a deque bounded by
  the event/time confirmation window.
- Profiling and timing: progress rows are printed and written to
  `profiling_events.csv`; eval JSON now includes phase timing fields.
- Test cleanup: train/validation-heavy payloads and DB node-map structures are
  released before test scoring when the compact stream path is active.
- Slim split override: CLEARSCOPE_E3 and CADETS_E3 can use the slim-only
  train/validation/test split without changing global config.
- TEMP stream and fallback: slim-only compact DB streaming can use a session
  TEMP TABLE and records requested, actual, and fallback stream modes.
- Runners, ablation, and summary: smoke, 1.2M, full, ablation, and summary
  entry points now expose the performance controls.

These changes are execution and reporting changes. They are not changes to
`semantic_NLL_core`, SSPM residual scoring, validation threshold calibration,
default `event_score`, or TP/FP definitions.

## Output Files

Raw deployment-visible CSVs are label-free:

```text
online_event_alerts.raw.csv
online_confirmed_event_alerts.raw.csv
node_pool_checkpoints.raw.csv
final_node_pool_alerts.raw.csv
```

Evaluated reporting CSVs are written after streaming and may contain labels:

```text
online_event_alerts.csv
online_confirmed_event_alerts.csv
node_pool_checkpoints.csv
final_node_pool_alerts.csv
```

Other main outputs:

```text
eval_causal_semantics_slim.json
profiling_events.csv
ablation_summary.csv
```

`eval_causal_semantics_slim.json` contains configuration, online metrics,
timing, memory, split metadata, DB stream metadata, cache metadata, and
no-leakage flags. `profiling_events.csv` contains progress samples during test
scoring. `ablation_summary.csv` is produced by the summary script from ablation
eval JSON files.

## Commands

Synthetic smoke:

```bash
PYTHONDONTWRITEBYTECODE=1 python scripts/tflr_light/causal_semantics_slim.py \
  --dataset SYNTHETIC_E3_SMOKE \
  --out_tag VERIFY_SYNTH \
  --result_root /tmp/tflr_slim_verify \
  --synthetic_smoke \
  --progress_interval_events 2 \
  --compat_in_memory_outputs \
  --print_summary
```

Bounded DB smoke:

```bash
export CLAD_DB_PASSWORD=...
CLAD_DB_HOST=localhost \
CLAD_DB_USER=postgres \
CLAD_DB_PORT=5433 \
/home/zhanzhongwei/.conda/envs/clad/bin/python \
  scripts/tflr_light/causal_semantics_slim.py \
  --dataset CLEARSCOPE_E3 \
  --out_tag VERIFY_DB_SMOKE \
  --result_root /tmp/tflr_slim_db_verify \
  --fetch_size 1000 \
  --max_train_events 1000 \
  --max_ref_events 1000 \
  --max_test_events 1000 \
  --precompute_cache_mode off \
  --progress_interval_events 100 \
  --db_stream_mode auto \
  --slim_split_override \
  --print_summary
```

E3 1.2M validation:

```bash
export CLAD_DB_PASSWORD=...
bash scripts/run/run_causal_semantics_slim_e3_1p2m.sh
```

E3 full validation:

```bash
export CLAD_DB_PASSWORD=...
bash scripts/run/run_causal_semantics_slim_e3_full.sh
```

E3 1.2M ablation:

```bash
export CLAD_DB_PASSWORD=...
EVENT_SCORE_MODES="sem_only res_only sem_res" \
NODE_POOL_SCORE_MODES="base base_conf base_conf_repeat base_conf_chain" \
bash scripts/run/run_causal_semantics_slim_ablation_e3_1p2m.sh
```

Ablation summary:

```bash
python scripts/tflr_light/summarize_causal_semantics_slim_ablation.py \
  --result_root outputs/results/tflr_light \
  --output_csv outputs/results/tflr_light/ablation_summary.csv
```

## Verification Summary

Recorded validation for this pass:

- Unit tests: `105` tests passed.
- Compile check: `python -m compileall -q ...` passed for slim code, summary,
  and tests.
- Shell syntax: `bash -n` passed for smoke, 1.2M, full, and ablation runners.
- Synthetic smoke: passed and wrote `/tmp/tflr_slim_verify/VERIFY_SYNTH/`.
- Bounded DB smoke: passed and wrote
  `/tmp/tflr_slim_db_verify/VERIFY_DB_SMOKE/`.
- Bounded DB smoke recorded `db_stream_mode_actual=temp_table`.
- `/tmp/...` result roots were writable for the smoke artifacts.

The checked smoke eval JSONs report:

```text
raw_outputs_are_label_free = true
labels_attached_after_streaming = true
ground_truth_used_only_for_evaluation = true
```

The bounded DB smoke is a path and schema check. It is not a performance claim.

## Memory And Timing Fields

`profiling_events.csv` includes:

```text
phase
processed_events
elapsed_seconds
throughput_events_per_second
current_rss_mb
peak_rss_mb
test_phase_peak_rss_mb
event_alert_count
confirmed_alert_count
node_pool_size
pending_size
state_slots
state_array_mb
```

Eval JSON timing fields include:

```text
node_map_seconds
cache_read_seconds
cache_write_seconds
train_seconds
validation_seconds
test_scoring_seconds
label_attach_seconds
stream_csv_write_seconds
post_stream_output_seconds
csv_write_seconds
```

`csv_write_seconds` is the combined raw-stream write time and post-stream output
write time.

Key memory fields:

- `rss_after_test_cleanup_mb`: current RSS after releasing eligible
  train/validation and node-map payloads before test scoring.
- `rss_test_peak_mb`: deployment-relevant peak RSS observed during test scoring
  after the cleanup point.
- `process_peak_rss_mb`: process lifetime high-water RSS from the OS. This can
  include train/validation setup, node-map construction, and earlier temporary
  allocations even when `rss_test_peak_mb` is lower.
- `state_slots` and `state_array_mb`: compact SSPM online state size.

For performance comparisons, use `rss_test_peak_mb` for the test-scoring
deployment path and keep `process_peak_rss_mb` as a conservative process
lifetime diagnostic.

## No-Leakage Contract

- `.raw.csv` outputs are label-free deployment outputs.
- Labels and ground truth are loaded only after streaming inference completes.
- Evaluated CSVs and metrics are post-stream reporting artifacts.
- Cache content is train/validation-only: semantic counts/vocabulary, SSPM
  parameters, and unlabeled validation score arrays.
- Cache validation rejects test scores, test labels, test rankings, ground
  truth, and online recurrent state.
- The pass does not add attack-string rescue rules, dataset-specific shortcuts,
  full-test thresholding, or test-label feedback.

## Remaining Risk

- TEMP TABLE compact streaming has been bounded-smoke verified only.
- 1.2M and full E3 runs still need production validation before any performance
  claim.
- No full-run `rss_test_peak_mb < 1GB` or throughput claim is made here.
- DB behavior is environment-dependent; fallback status must be checked in
  `db_stream_mode_actual` and `db_stream_mode_fallback_reason`.
