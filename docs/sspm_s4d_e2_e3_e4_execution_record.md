# SSPM S4D E2/E3/E4 Execution Record

## Default Strategy

Default mainline: E2 / `ema_fixed`.

```text
SSPM_STATE_MODEL=ema_fixed
SSPM_TARGET_DIM=64
SSPM_STATE_DIM=64
SSPM_RANK=32
SSPM_CONTEXT_MODE=with_action
SSPM_CONTEXT_ACTION_MODE=raw_orthrus10
SSPM_GLOBAL_CONTEXT_MODE=no_global
SSPM_STATE_MEMORY_MODE=bounded
SSPM_STATE_MEMORY_POLICY=probationary_lru
EXPECTED_EVENT_ALERT_BUDGET=100
EXPECTED_ALERT_HORIZON_EVENTS=1200000
SSPM_UPDATE_GATE_MODE=none
SSPM_RESIDUAL_SCORE_MODE=legacy
SSPM_RESIDUAL_CALIBRATION=none
```

E3 and E4 are optional state model switches only:

```text
E3: SSPM_STATE_MODEL=real_diag_learnable
E4: SSPM_STATE_MODEL=s4d_complex_node
```

First-version training scope: only low-rank predictor head `W1/W2/b` is trained.
`real_diag_learnable` gamma/theta and `s4d_complex_node`
`log_A_real/A_imag/log_dt/B_in/C_read` are initialized, used in recurrent state
updates, saved/loaded in checkpoint payloads, and not optimized.

## Implementation Diff Summary

| Area | Files | Summary |
| --- | --- | --- |
| Gates | `tflr_light/sspm_simple_gates.py` | Raw ORTHRUS10 fail-fast action context plus simple `lambda_t/rho_t/q_t` gates. |
| State models | `tflr_light/sspm_state_models.py` | E2/E3/E4 recurrent node state models; E3/E4 params fixed in first version. |
| State memory | `tflr_light/sspm_state_memory.py` | Bounded probationary/LRU active state memory with active/probationary telemetry. |
| Profiling | `tflr_light/sspm_profiling.py` | `profiling_sspm.raw.csv` schema and writer. |
| Compatibility entry | `tflr_light/lowrank_slim.py` | `SSPMLowRankModel` keeps import path and wires new modules. |
| Pipeline | `scripts/tflr_light/causal_semantics_slim.py` | CLI/config, pretrained embedder load/skip-fit branch, metrics, profiling, effective config. |
| Tests | `tests/test_sspm_*.py`, `tests/test_lowrank_slim.py`, `tests/test_causal_semantics_slim.py` | Unit coverage for gates, models, memory, defaults, pretrained loading, and output artifacts. |

Patch follow-up:

- `row_fields()` now stores `src_type_name`/`dst_type_name` after
  `information_flow()`, so reversed `EVENT_READ` and `EVENT_RECVFROM` streams use
  `file -> process` and `netflow -> process` type names for SSPM gates.
- `ProbationaryLRUStateMemory` now creates lightweight metadata on unseen
  file/netflow reads, tracks event/src/dst counts and alert flags, promotes
  non-process nodes when they appear as information source, and avoids leaving a
  probationary shadow for process reads.
- `s4d_complex_node` initialization is aligned with the first-version spec:
  `log_A_real=log(0.5)`, `A_imag=pi*i`, and `log_dt` sampled in
  `[log(0.001), log(0.1)]`.
- `metrics.json` now embeds the same final `primary_online_metrics` payload as
  `eval_causal_semantics_slim.json`.

Key behavior checks:

- E2 default context dimension is `64 + 64 + 4 + 4 + 10 = 146`.
- SSPM raw action context uses uppercase ORTHRUS10 action tokens.
- NLL compatibility still uses lowercase `action_token` in conditional count keys.
- `--pretrained_residual_embedder_path` loads a `.pkl` residual embedder and skips
  Word2Vec fit.
- Cache fingerprints include the new SSPM state model, action context, memory policy,
  gate/calibration mode, and pretrained embedder path fields.

## Verification

### Compile

```bash
python -m py_compile \
    scripts/tflr_light/causal_semantics_slim.py \
    tflr_light/lowrank_slim.py \
    tflr_light/sspm_simple_gates.py \
    tflr_light/sspm_state_models.py \
    tflr_light/sspm_state_memory.py \
    tflr_light/sspm_profiling.py
```

Result: pass.

### Unit Tests

```bash
python -m unittest \
    tests.test_sspm_simple_gates \
    tests.test_sspm_state_models \
    tests.test_sspm_state_memory \
    tests.test_lowrank_slim \
    tests.test_causal_semantics_slim -v
```

Result: pass, 175 tests.

### Synthetic Smoke

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --synthetic_smoke \
    --dataset SYNTHETIC \
    --out_tag SSPM_S4D_SYNTHETIC_SMOKE \
    --result_root outputs/results/tflr_light \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --progress_interval_events 250 \
    --print_summary
```

Result: pass.

Important output summary:

```json
{
  "dataset": "SYNTHETIC",
  "embedder_loaded": false,
  "events_scored": 4,
  "state_model": "ema_fixed",
  "context_dim": 146
}
```

Artifacts:

- `outputs/results/tflr_light/SSPM_S4D_SYNTHETIC_SMOKE/metrics.json`
- `outputs/results/tflr_light/SSPM_S4D_SYNTHETIC_SMOKE/config_effective.yaml`
- `outputs/results/tflr_light/SSPM_S4D_SYNTHETIC_SMOKE/profiling_sspm.raw.csv`
- `outputs/results/tflr_light/SSPM_S4D_SYNTHETIC_SMOKE/online_event_alerts.csv`

First `profiling_sspm.raw.csv` data row:

```text
event_idx=4, active_nodes=3, probationary_nodes=4, state_model=ema_fixed,
state_dim=64, target_dim=64, rank=32, context_dim=146,
context_mode=with_action, context_action_mode=raw_orthrus10,
global_context_mode=no_global, avg_lambda_t=0.500000,
avg_rho_t=0.200000, avg_q_t=1.000000
```

### CADETS_E3 1K Smoke Status

The pretrained embedder exists:

```text
outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl
```

CADETS_E3 E2/E3/E4 1K smokes were run after setting DB credentials through
environment variables. Full runs were not started.

| Variant | Out tag | State model | Events | Event alerts | Context | Active / Probationary / Promoted |
| --- | --- | --- | ---: | ---: | ---: | --- |
| E2 | `CADETS_E3_E2_EMA_FIXED_SMOKE_1K_PATCH` | `ema_fixed` | 1000 | 4 | 146 | 87 / 16 / 58 |
| E3 | `CADETS_E3_E3_REAL_DIAG_SMOKE_1K_PATCH` | `real_diag_learnable` | 1000 | 4 | 146 | 87 / 16 / 58 |
| E4 | `CADETS_E3_E4_S4D_COMPLEX_SMOKE_1K_PATCH` | `s4d_complex_node` | 1000 | 2 | 146 | 87 / 16 / 58 |

Artifacts:

- `outputs/results/tflr_light/CADETS_E3_E2_EMA_FIXED_SMOKE_1K_PATCH/metrics.json`
- `outputs/results/tflr_light/CADETS_E3_E2_EMA_FIXED_SMOKE_1K_PATCH/profiling_sspm.raw.csv`
- `outputs/results/tflr_light/CADETS_E3_E3_REAL_DIAG_SMOKE_1K_PATCH/metrics.json`
- `outputs/results/tflr_light/CADETS_E3_E3_REAL_DIAG_SMOKE_1K_PATCH/profiling_sspm.raw.csv`
- `outputs/results/tflr_light/CADETS_E3_E4_S4D_COMPLEX_SMOKE_1K_PATCH/metrics.json`
- `outputs/results/tflr_light/CADETS_E3_E4_S4D_COMPLEX_SMOKE_1K_PATCH/profiling_sspm.raw.csv`

First `profiling_sspm.raw.csv` data rows:

```text
E2: 250,34,4,26,0,0,3824.394531,0.017334,ema_fixed,64,64,32,146,...
E3: 250,34,4,26,0,0,3825.148438,0.017334,real_diag_learnable,64,64,32,146,...
E4: 250,34,4,26,0,0,3823.410156,0.017334,s4d_complex_node,64,64,32,146,...
```

All three smokes recorded:

- `embedder_loaded=true`
- pretrained embedder path set to
  `outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl`
- `SSPM_UPDATE_GATE_MODE=none`
- `SSPM_RESIDUAL_SCORE_MODE=legacy`
- `SSPM_RESIDUAL_CALIBRATION=none`
- `context_dim=146`
- `state_memory_policy=probationary_lru`

## Manual Smoke Commands

Set DB credentials outside this document:

```bash
cd /home/zhanzhongwei/TFLR-main
export CLAD_DB_HOST=<host>
export CLAD_DB_USER=<user>
export CLAD_DB_PORT=<port>
read -rsp "CLAD_DB_PASSWORD: " CLAD_DB_PASSWORD
export CLAD_DB_PASSWORD
```

E2:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --dataset CADETS_E3 \
    --out_tag CADETS_E3_E2_EMA_FIXED_SMOKE_1K \
    --result_root outputs/results/tflr_light \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --progress_interval_events 250 \
    --pretrained_residual_embedder_path outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl \
    --sspm_state_model ema_fixed \
    --print_summary
```

E3:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --dataset CADETS_E3 \
    --out_tag CADETS_E3_E3_REAL_DIAG_SMOKE_1K \
    --result_root outputs/results/tflr_light \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --progress_interval_events 250 \
    --pretrained_residual_embedder_path outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl \
    --sspm_state_model real_diag_learnable \
    --print_summary
```

E4:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --dataset CADETS_E3 \
    --out_tag CADETS_E3_E4_S4D_COMPLEX_SMOKE_1K \
    --result_root outputs/results/tflr_light \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --progress_interval_events 250 \
    --pretrained_residual_embedder_path outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl \
    --sspm_state_model s4d_complex_node \
    --print_summary
```

## Full Run Commands

Full runs are manual only and were not started automatically.

```bash
cd /home/zhanzhongwei/TFLR-main
export CLAD_DB_HOST=<host>
export CLAD_DB_USER=<user>
export CLAD_DB_PORT=<port>
read -rsp "CLAD_DB_PASSWORD: " CLAD_DB_PASSWORD
export CLAD_DB_PASSWORD
```

CADETS_E3 E2:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --dataset CADETS_E3 \
    --out_tag CADETS_E3_E2_EMA_FIXED_FULL \
    --result_root outputs/results/tflr_light \
    --pretrained_residual_embedder_path outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl \
    --sspm_state_model ema_fixed
```

CADETS_E3 E3:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --dataset CADETS_E3 \
    --out_tag CADETS_E3_E3_REAL_DIAG_FULL \
    --result_root outputs/results/tflr_light \
    --pretrained_residual_embedder_path outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl \
    --sspm_state_model real_diag_learnable
```

CADETS_E3 E4:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --dataset CADETS_E3 \
    --out_tag CADETS_E3_E4_S4D_COMPLEX_FULL \
    --result_root outputs/results/tflr_light \
    --pretrained_residual_embedder_path outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl \
    --sspm_state_model s4d_complex_node
```

## Streaming And Leakage Checklist

- [x] Train split only fits Word2Vec when no pretrained embedder is supplied.
- [x] Pretrained embedder path loads fixed residual encoder and skips Word2Vec fit.
- [x] Validation/test rows do not update Word2Vec, `W1/W2/b`, E3 gamma, or E4 S4D params.
- [x] Test scoring remains score-before-update.
- [x] Online node alerts are derived from emitted online event alerts.
- [x] q-gate and residual calibration defaults are disabled.
- [x] `config_effective.yaml`, `metrics.json`, and logs record `embedder_loaded`.
- [x] Full runs were documented only and not launched by this implementation turn.

## Phase 2 E5 Optional Enhancements

Implemented optional E5 switches without changing the E2/E3/E4 default path.

This record covers the converged implementation scope: first-version E2/E3/E4
state models plus Phase 2 optional E5 enhancements. It does not attempt to
complete every expansion item in the original `docs/SSPM_S4D_modify.md`; the
remaining expansion items are kept for Phase 3 / engineering follow-up below.

```text
Default remains:
SSPM_UPDATE_GATE_MODE=none
SSPM_RESIDUAL_SCORE_MODE=legacy
SSPM_RESIDUAL_CALIBRATION=none

Optional E5:
SSPM_UPDATE_GATE_MODE=quantile
SSPM_UPDATE_GATE_QUANTILE=0.999
SSPM_UPDATE_GATE_Q_MIN=0.05
SSPM_UPDATE_GATE_ETA=1.0
SSPM_RESIDUAL_SCORE_MODE=raw_mse
SSPM_RESIDUAL_SCORE_MODE=var_calibrated
SSPM_RESIDUAL_CALIBRATION=action_diag
SSPM_RESIDUAL_CALIBRATION_MIN_COUNT=2
```

The older `0.95` and Phase 2 `0.99` q-gate quantiles remain future ablation
values. The active E5 default is now `0.999`. Event alert thresholds still use
the existing validation threshold logic; `SSPM_UPDATE_GATE_QUANTILE` controls
only q_t.

### Implementation Summary

- Added `tflr_light/sspm_calibration.py` with `ResidualCalibrationStats`,
  finalized `ResidualCalibrationModel`, and `UpdateGateCalibrator`.
- `raw_mse` uses normalized vectors for cosine and raw vectors for MSE.
- `var_calibrated/action_diag` requires validation two-pass:
  pass 1 fits action/global diagonal variance with q_t forced to 1;
  pass 2 computes calibrated validation residual scores and derives both event
  threshold inputs and q_t Q from that same score distribution.
- Test/online scoring passes the current residual score into `update_states()`
  with `enable_update_gate=True`; train and both validation passes keep q_t at 1.
- `action_diag` covers all ten raw ORTHRUS actions. Actions with validation
  count `<2` use global variance fallback and are recorded in metrics/config.
  Global count `<2` fails fast.
- `metrics.json`, `config_effective.yaml`, and `profiling_sspm.raw.csv` record
  update gate mode/config, residual score mode/calibration, fitted threshold,
  validation counts, and fallback action counts.

### Phase 2 Test Commands

Latest local verification result:

```text
py_compile: pass
unit tests: pass, 188 tests
synthetic E2 smoke: pass, events=4, calibration_fitted=false
synthetic E5 smoke: pass, events=4, calibration_fitted=true
CADETS_E3 E5 1K smoke: pass, train=1000, validation=1000, test=1000
```

CADETS_E3 E5 1K smoke artifacts:

- `outputs/results/tflr_light/CADETS_E3_E5_VAR_CALIBRATED_SMOKE_1K_PHASE2/metrics.json`
- `outputs/results/tflr_light/CADETS_E3_E5_VAR_CALIBRATED_SMOKE_1K_PHASE2/profiling_sspm.raw.csv`

CADETS_E3 E5 1K metrics summary:

```json
{
  "embedder_loaded": true,
  "events_scored": 1000,
  "train_count": 1000,
  "validation_count": 1000,
  "state_model": "ema_fixed",
  "residual_score_mode": "var_calibrated",
  "residual_calibration": "action_diag",
  "update_gate_quantile": 0.99,
  "update_gate_threshold": 1006.9625244140625,
  "calibration_global_count": 1000,
  "calibration_fallback_actions_count": 3,
  "event_alerts": {"count": 1, "tp": 0, "fp": 1}
}
```

CADETS_E3 E5 1K `profiling_sspm.raw.csv` final row summary:

```text
event_idx=1000
update_gate_mode=quantile
residual_score_mode=var_calibrated
residual_calibration=action_diag
calibration_fitted=True
update_gate_threshold=1006.962524
calibration_validation_events=1000
calibration_fallback_actions_count=3
avg_q_t=0.988600
num_q_suppressed=0
```

```bash
python -m py_compile \
    scripts/tflr_light/causal_semantics_slim.py \
    tflr_light/lowrank_slim.py \
    tflr_light/sspm_simple_gates.py \
    tflr_light/sspm_calibration.py \
    tflr_light/sspm_profiling.py
```

```bash
python -m unittest \
    tests.test_sspm_calibration \
    tests.test_sspm_simple_gates \
    tests.test_sspm_state_models \
    tests.test_sspm_state_memory \
    tests.test_lowrank_slim \
    tests.test_causal_semantics_slim -v
```

Synthetic E2 smoke:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --synthetic_smoke \
    --dataset SYNTHETIC \
    --out_tag SSPM_E2_DEFAULT_PHASE2_SMOKE \
    --result_root outputs/results/tflr_light \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --progress_interval_events 250 \
    --print_summary
```

Synthetic E5 smoke:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --synthetic_smoke \
    --dataset SYNTHETIC \
    --out_tag SSPM_E5_VAR_CALIBRATED_PHASE2_SMOKE \
    --result_root outputs/results/tflr_light \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --progress_interval_events 250 \
    --sspm_update_gate_mode quantile \
    --sspm_residual_score_mode var_calibrated \
    --sspm_residual_calibration action_diag \
    --print_summary
```

CADETS_E3 E5 1000 smoke, manual DB credentials:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --dataset CADETS_E3 \
    --out_tag CADETS_E3_E5_VAR_CALIBRATED_SMOKE_1K \
    --result_root outputs/results/tflr_light \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --progress_interval_events 250 \
    --pretrained_residual_embedder_path outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl \
    --sspm_state_model ema_fixed \
    --sspm_update_gate_mode quantile \
    --sspm_residual_score_mode var_calibrated \
    --sspm_residual_calibration action_diag \
    --print_summary
```

### Full E5 Commands

Full runs are manual only and were not started automatically.

CADETS_E3 E5:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --dataset CADETS_E3 \
    --out_tag CADETS_E3_E5_VAR_CALIBRATED_FULL \
    --result_root outputs/results/tflr_light \
    --pretrained_residual_embedder_path outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl \
    --sspm_state_model ema_fixed \
    --sspm_update_gate_mode quantile \
    --sspm_residual_score_mode var_calibrated \
    --sspm_residual_calibration action_diag
```

THEIA_E3 E5, if a matching residual embedder is supplied:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --dataset THEIA_E3 \
    --out_tag THEIA_E3_E5_VAR_CALIBRATED_FULL \
    --result_root outputs/results/tflr_light \
    --sspm_state_model ema_fixed \
    --sspm_update_gate_mode quantile \
    --sspm_residual_score_mode var_calibrated \
    --sspm_residual_calibration action_diag
```

### Phase 2 Checklist

- [x] q_t=quantile implemented and validation-only fitted.
- [x] raw_mse implemented with raw-vector MSE.
- [x] var_calibrated/action_diag implemented with validation two-pass.
- [x] Default E2/E3/E4 behavior remains `none/legacy/none`.
- [x] q_t is disabled during train and both validation passes.
- [x] q_t affects only state update, not current event score.
- [x] No test labels, attack windows, full-test rankings, or test score
  distributions are used for calibration or thresholding.
- [x] Full runs are documented only and not launched automatically.

### Deferred Phase 3 / Engineering Items

The following items are intentionally not part of the converged Phase 2 scope:

- `recent_score_max >= validation_score_q99` probationary promotion.
- Independent `SSPM_STATE_MEMORY_POLICY=lru`.
- Cross-server engineering scripts:
  `pack_sspm_experiment.sh`, `sync_sspm_to_server.sh`,
  `collect_sspm_results.sh`, and remote environment checks.
- Automatic CADETS/THEIA/CLEARSCOPE full E2/E3/E4/E5 execution.
- Full metric comparison tables across all datasets/variants.
- Training `real_diag` gamma/theta.
- Training S4D `log_A_real/A_imag/log_dt/B_in/C_read`.

## Residual-only Active Pipeline Update

This follow-up keeps the converged first-version E2/E3/E4 and optional E5 scope,
but removes the traditional semantic NLL branch from the active pipeline.

### Active Alert Formula

Active event scoring is now fixed to residual-only:

```text
event_score_mode = res_only
event_score = residual_tail
alert = event_score >= threshold
```

Validation collects only residual scores and derives the empirical residual-tail
distribution plus the existing validation threshold. Test/online scoring computes
`residual_score`, converts it to `residual_tail`, copies that value to
`event_score`, and emits `online_event_alerts.csv` rows when the threshold is met.
Event-alert endpoints enter the final node pool directly. The former pending
confirmed-event branch has been removed from the active mainline. The pipeline
no longer writes confirmed CSV artifacts, exposes confirmed metrics/config keys,
or carries confirmed node-pool fields such as `confirmed_weight`,
`confirmed_mass`, and `confirmed_event_count`.

E5 remains residual-only as well. `legacy`, `raw_mse`, and
`var_calibrated/action_diag` affect `residual_score`, `residual_tail`,
`event_score`, validation threshold inputs, and q_t Q. q_t still affects only the
test/online state update after the current event has been scored.

### Semantic NLL Archive

Traditional semantic NLL scoring is no longer trained, saved, loaded, restored
from cache, or called by the active SSPM pipeline. The historical implementation
and formulas are archived under:

```text
archive/semantic_nll_legacy/
```

Archived material includes `SlimSemanticNLL`, `NLL_FIELD_NAMES`, semantic score
calculation, and the old historical score combinations:

```text
sem_only: event_score = semantic_tail
sem_res:  event_score = 0.5 * semantic_tail + 0.5 * residual_tail
```

The active module keeps a fail-fast compatibility symbol for old imports. Explicit
`event_score_mode=sem_only` or `event_score_mode=sem_res` now raises:

```text
semantic NLL scoring modes are archived and no longer supported in active SSPM
pipeline. Use event_score_mode=res_only.
```

### Output Schema Change

Active `online_event_alerts.csv` output keeps residual and alert fields:

```text
event_score
residual_score
residual_tail
threshold
threshold_basis
raw_action
src/dst and node context fields
```

The active output no longer writes:

```text
semantic_score
semantic_tail
```

### Latest Residual-only Verification

Latest local verification after the residual-only update:

```text
py_compile: pass
unit tests: pass, 218 tests
synthetic E2 smoke: pass, events=4, event_score_mode=res_only
synthetic E5 smoke: pass, events=4, event_score_mode=res_only,
                    residual_score_mode=var_calibrated,
                    residual_calibration=action_diag,
                    update_gate_mode=quantile,
                    calibration_fitted=true
```

Commands run:

```bash
python -m py_compile \
    scripts/tflr_light/causal_semantics_slim.py \
    scripts/tflr_light/diagnose_word2vec_score_drift.py \
    archive/semantic_nll_legacy/semantic_nll_legacy.py \
    tests/test_causal_semantics_slim.py \
    tests/test_causal_semantics_slim_streaming.py
```

```bash
python -m unittest \
    tests.test_causal_semantics_slim \
    tests.test_causal_semantics_slim_streaming \
    tests.test_causal_semantics_slim_ablation_summary \
    tests.test_lowrank_slim \
    tests.test_sspm_calibration \
    tests.test_sspm_simple_gates \
    tests.test_sspm_state_models \
    tests.test_sspm_state_memory -v
```

Synthetic E2 smoke:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --synthetic_smoke \
    --dataset SYNTHETIC \
    --out_tag SSPM_E2_RESIDUAL_ONLY_FINAL_SMOKE \
    --result_root outputs/results/tflr_light \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --progress_interval_events 250 \
    --print_summary
```

Synthetic E5 smoke:

```bash
python scripts/tflr_light/causal_semantics_slim.py \
    --synthetic_smoke \
    --dataset SYNTHETIC \
    --out_tag SSPM_E5_RESIDUAL_ONLY_VAR_CAL_FINAL_SMOKE \
    --result_root outputs/results/tflr_light \
    --max_train_events 1000 \
    --max_ref_events 1000 \
    --max_test_events 1000 \
    --progress_interval_events 250 \
    --sspm_update_gate_mode quantile \
    --sspm_residual_score_mode var_calibrated \
    --sspm_residual_calibration action_diag \
    --print_summary
```

Artifacts checked:

- `outputs/results/tflr_light/SSPM_E2_RESIDUAL_ONLY_FINAL_SMOKE/metrics.json`
- `outputs/results/tflr_light/SSPM_E2_RESIDUAL_ONLY_FINAL_SMOKE/online_event_alerts.csv`
- `outputs/results/tflr_light/SSPM_E5_RESIDUAL_ONLY_VAR_CAL_FINAL_SMOKE/metrics.json`
- `outputs/results/tflr_light/SSPM_E5_RESIDUAL_ONLY_VAR_CAL_FINAL_SMOKE/online_event_alerts.csv`

Both active `online_event_alerts.csv` files contain `residual_score` and
`residual_tail`, and do not contain `semantic_score` or `semantic_tail`.

No CADETS/THEIA/CLEARSCOPE full run was started for this update. Full E2/E3/E4/E5
commands remain documentation-only and must be launched manually.
