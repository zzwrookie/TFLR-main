# Phase3A OFSM v1 Execution Record

Date: 2026-05-25

## Accepted Scope

This record covers the accepted Phase3A OFSM v1 implementation plus the final closeout
patch. It is not a claim that every optional line in `docs/fourier_cluster_requirement.md`
is implemented byte-for-byte. The accepted v1 scope is:

- `SSPM_STATE_MERGE_MODE=none / online_fourier / online_time_domain / random`
- default `none`, preserving the existing E2/E3/E4/E5 path
- OFSM fail-fast unless `state_memory_mode=bounded` and
  `sspm_state_memory_policy=probationary_lru`
- physical active-slot compression inside `ProbationaryLRUStateMemory`
- same-type singleton/cluster candidates
- score-before-update with copy-on-write only during `update_states()`
- lightweight cluster metadata without full `cluster_id -> member_set`
- label-free online outputs and post-stream label-based evaluation outputs

## Closeout Patch

Changed files:

- `scripts/tflr_light/causal_semantics_slim.py`
- `tflr_light/lowrank_slim.py`
- `tflr_light/sspm_online_state_merging.py`
- `tflr_light/sspm_state_memory.py`
- `tests/test_causal_semantics_slim.py`
- `tests/test_causal_semantics_slim_streaming.py`

Patch summary:

- Records `state_merge_scope=same_type` in CLI/config/effective config/metrics.
- Adds score-time residual/state/count features to alert raw rows and
  `alert_feature_dump.csv`.
- Keeps IP/port derived fields blank by design because Phase3A v1 does not have a
  stable raw-event parser for those fields in alert analysis.

## Field Mapping

`state_merge_profile.csv` uses implementation field names with the following mapping to the
original requirement text:

- `logical_node_count` maps to original `num_nodes_total`
- `num_physical_states` maps to original `num_independent_states`
- `num_copy_on_write_total` maps to original `num_copy_on_write`

## Alert Feature Dump Fields

The closeout patch adds these fields to `alert_feature_dump.csv`:

- `residual_l2`
- `residual_cos`
- `top_residual_dim_1`
- `top_residual_dim_2`
- `top_residual_dim_3`
- `src_state_norm`
- `dst_state_norm`
- `src_event_count`
- `dst_event_count`
- `src_as_src_count`
- `dst_as_dst_count`

Definitions:

- `residual_l2 = ||z_true - z_hat||_2`
- `residual_cos = 1 - cos(normalize(z_true), normalize(z_hat))`
- `top_residual_dim_k` is the index of the kth largest absolute residual dimension
- `src_state_norm` and `dst_state_norm` are score-time pre-update state norms
- event/count fields are online counters accumulated from past events only

IP/port derived features are not available in Phase3A v1 and are left blank by design:

- `has_private_ip`
- `has_public_ip`
- `has_loopback_ip`
- `port_bucket`

## Threshold Policy

Code defaults are unchanged for compatibility. OFSM comparison runs should explicitly pass:

```bash
--event_threshold_mode validation_max
```

The actual threshold mode is recorded in `config_effective.yaml` and `metrics.json`.

## Verification

Commands run:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m unittest \
  tests.test_sspm_online_state_merging \
  tests.test_sspm_state_memory \
  tests.test_lowrank_slim \
  tests.test_causal_semantics_slim_streaming -v
```

Result: 80 tests passed.

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python -m compileall \
  scripts/tflr_light tflr_light tests
```

Result: passed.

Synthetic smoke commands:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics_slim.py \
  --synthetic_smoke --dataset SYNTHETIC_E3_SMOKE --out_tag SYNTH_OFSM_NONE_FINAL \
  --result_root outputs/results/tflr_light_ofsm_smoke \
  --event_threshold_mode validation_max --sspm_state_merge_mode none \
  --progress_interval_events 2

/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics_slim.py \
  --synthetic_smoke --dataset SYNTHETIC_E3_SMOKE --out_tag SYNTH_OFSM_TIME_FINAL \
  --result_root outputs/results/tflr_light_ofsm_smoke \
  --event_threshold_mode validation_max --sspm_state_merge_mode online_time_domain \
  --sspm_probationary_min_count 1 --progress_interval_events 2

/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics_slim.py \
  --synthetic_smoke --dataset SYNTHETIC_E3_SMOKE --out_tag SYNTH_OFSM_FOURIER_FINAL \
  --result_root outputs/results/tflr_light_ofsm_smoke \
  --event_threshold_mode validation_max --sspm_state_merge_mode online_fourier \
  --sspm_probationary_min_count 1 --progress_interval_events 2

/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics_slim.py \
  --synthetic_smoke --dataset SYNTHETIC_E3_SMOKE --out_tag SYNTH_OFSM_RANDOM_FINAL \
  --result_root outputs/results/tflr_light_ofsm_smoke \
  --event_threshold_mode validation_max --sspm_state_merge_mode random \
  --sspm_probationary_min_count 1 --progress_interval_events 2
```

Result: all four synthetic smokes passed.

## Synthetic Smoke Comparison

This table is only a chain-level smoke comparison. It is too small to assess CADETS_E3
effectiveness.

| run_name | state_merge_mode | train_events_actual | validation_events_actual | test_events_actual | event_alert_count | event_tp | event_fp | max_rss_mb | events_per_sec | logical_node_count | num_physical_states | num_clusters | num_clustered_nodes | compression_ratio | num_copy_on_write_total | num_merge_success_total |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SYNTH_OFSM_NONE_FINAL | none | 4 | 3 | 4 | 4 | 2 | 2 | 135.03515625 | 664.2670070564794 | 7 | 7 | 0 | 0 | 1.0 | 0 | 0 |
| SYNTH_OFSM_TIME_FINAL | online_time_domain | 4 | 3 | 4 | 4 | 2 | 2 | 134.7265625 | 600.7692977275151 | 7 | 2 | 2 | 7 | 3.5 | 1 | 6 |
| SYNTH_OFSM_FOURIER_FINAL | online_fourier | 4 | 3 | 4 | 4 | 2 | 2 | 135.65625 | 580.8500261874746 | 7 | 2 | 2 | 7 | 3.5 | 1 | 6 |
| SYNTH_OFSM_RANDOM_FINAL | random | 4 | 3 | 4 | 4 | 2 | 2 | 133.6328125 | 627.5173181853347 | 7 | 6 | 1 | 2 | 1.1666666666666667 | 0 | 1 |

Initial smoke conclusion:

- `online_fourier` and `online_time_domain` both reduce synthetic physical states from 7
  to 2.
- `random` compresses less at the fixed probability `0.02`, reducing 7 physical states to 6.
- TP/FP counts are identical on this tiny synthetic stream, so the smoke does not show alert
  degradation.
- RSS differences are not meaningful at this tiny scale because process/runtime overhead
  dominates state-array memory.

## CADETS_E3 1K DB Smoke

Requested CADETS_E3 1K/10K comparison was not executed because authenticated DB connection
failed in this session:

- `pg_isready -h localhost -p 5433` reported the server was accepting connections.
- `psql` without password reported `fe_sendauth: no password supplied`.
- `psql` and `psycopg2` with the provided password both returned `OperationalError` without
  an actionable server-side message.

The intended commands remain bounded and should be run once DB authentication is fixed:

```bash
export CLAD_DB_HOST=localhost
export CLAD_DB_USER=postgres
export CLAD_DB_PORT=5433
export CLAD_DB_PASSWORD=...

for mode in none online_time_domain online_fourier random; do
  /home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics_slim.py \
    --dataset CADETS_E3 \
    --out_tag "CADETS_E3_OFSM_E2_${mode}_1K" \
    --result_root outputs/results/tflr_light_ofsm_db_smoke \
    --pretrained_residual_embedder_path \
      outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --event_threshold_mode validation_max \
    --sspm_state_model ema_fixed \
    --state_memory_mode bounded \
    --sspm_state_memory_policy probationary_lru \
    --sspm_state_merge_mode "${mode}" \
    --event_score_mode res_only
done
```

Do not use these bounded commands as full-run replacements.

## Compression Stats Patch

Date: 2026-05-25

Patch scope:

- `state_merge_profile.csv` now includes:
  `state_dim`, `state_dtype`, `estimated_state_mb_no_merge`,
  `estimated_state_mb_after_merge`, `estimated_state_mb_saved`, `rss_peak_mb`,
  and `rss_final_mb`.
- `metrics.json` now includes top-level `ofsm_compression`.
- Run stderr/log output includes an `[OFSM Summary]` block after metrics are written.
- `--print_summary` stdout remains valid JSON and includes `ofsm_summary`.
- Added independent comparison script:
  `scripts/tflr_light/ofsm_compression_comparison.py`.

Interpretation:

- `estimated_state_mb_saved` is the theoretical memory saved by state vectors only:
  `logical_node_count * state_dim * 4 - num_physical_states * state_dim * 4`.
- `rss_peak_saved_mb` is the observed process RSS peak difference against the specified
  `none` baseline.
- These values need not match because RSS includes Python dictionaries, metadata, Word2Vec,
  validation arrays, CSV buffers, allocator behavior, and other runtime overhead.

Comparison command used:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python \
  scripts/tflr_light/ofsm_compression_comparison.py \
  --result_root outputs/results/tflr_light_ofsm_compression_smoke \
  --run_tags \
    SYNTH_OFSM_COMP_NONE \
    SYNTH_OFSM_COMP_TIME \
    SYNTH_OFSM_COMP_FOURIER \
    SYNTH_OFSM_COMP_RANDOM \
  --baseline_tag SYNTH_OFSM_COMP_NONE \
  --output_csv \
    outputs/results/tflr_light_ofsm_compression_smoke/ofsm_compression_comparison.csv
```

Output:

`outputs/results/tflr_light_ofsm_compression_smoke/ofsm_compression_comparison.csv`

| run_name | state_merge_mode | logical_node_count | num_physical_states | num_singleton_states | num_clusters | num_clustered_nodes | compression_ratio | estimated_state_mb_no_merge | estimated_state_mb_after_merge | estimated_state_mb_saved | rss_peak_mb | rss_final_mb | events_per_sec | baseline_num_physical_states | physical_states_saved | physical_states_saved_pct | baseline_rss_peak_mb | rss_peak_saved_mb | rss_peak_saved_pct | event_alert_count | event_tp | event_fp |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SYNTH_OFSM_COMP_NONE | none | 7 | 7 | 7 | 0 | 0 | 1 | 0.001708984375 | 0.001708984375 | 0 | 135.44921875 | 135.44921875 | 7.532512707206742 | 7 | 0 | 0 | 135.44921875 | 0 | 0 | 4 | 2 | 2 |
| SYNTH_OFSM_COMP_TIME | online_time_domain | 7 | 2 | 0 | 2 | 7 | 3.5 | 0.001708984375 | 0.00048828125 | 0.001220703125 | 134.3125 | 134.3125 | 7.530467844774054 | 7 | 5 | 71.42857142857143 | 135.44921875 | 1.13671875 | 0.8392213410237924 | 4 | 2 | 2 |
| SYNTH_OFSM_COMP_FOURIER | online_fourier | 7 | 2 | 0 | 2 | 7 | 3.5 | 0.001708984375 | 0.00048828125 | 0.001220703125 | 134.671875 | 134.671875 | 7.553726462897716 | 7 | 5 | 71.42857142857143 | 135.44921875 | 0.77734375 | 0.5739005046863734 | 4 | 2 | 2 |
| SYNTH_OFSM_COMP_RANDOM | random | 7 | 6 | 5 | 1 | 2 | 1.1666666666666667 | 0.001708984375 | 0.00146484375 | 0.000244140625 | 135.4609375 | 135.4609375 | 7.9479539033465185 | 7 | 1 | 14.285714285714285 | 135.44921875 | -0.01171875 | -0.008651766402307137 | 4 | 2 | 2 |

Verification:

- `python -m compileall scripts/tflr_light tflr_light tests`: passed.
- Relevant unit suite passed: 83 tests.
- Full `tests.test_causal_semantics_slim` currently has two unrelated runner secret-policy
  failures for existing shell scripts that contain `CLAD_DB_PASSWORD:-`; this patch did not
  modify those runner scripts.
- Synthetic smokes passed for `none`, `online_time_domain`, `online_fourier`, and `random`.
- Full run was not started.
