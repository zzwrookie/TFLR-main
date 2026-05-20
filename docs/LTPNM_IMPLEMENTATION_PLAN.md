# Lightweight Temporal Provenance Normality Model Implementation Plan

Last updated: 2026-05-13.

This document is the implementation contract for the next major method branch:
**Lightweight Temporal Provenance Normality Model (LTPNM)**.

Before every future code change for this branch, read this file and update the
status checklist. Do not start another local token-policy, FP suppressor,
threshold-only, or evidence-weight tweak unless this document is explicitly
updated with a new hypothesis and kill criterion.

## 1. Why This Branch Exists

The current causal-semantics / evidence-stack family has reached a structural
limit.

Validated failures:

| Attempt | Result | Decision |
|---|---|---|
| Fixed semantic policy `raw/compressed/no_identity` | Different E3 datasets prefer different identity abstraction levels. | Do not choose one global policy as main method. |
| `semantic_string_policy=grouped` | CLEARSCOPE improves over raw but does not beat compressed; CADETS FP explodes. | Keep diagnostic only. |
| Learned evidence composer | Improves CLEARSCOPE node FP but sharply hurts event correctness. | Experimental only, not main. |
| Edge/burst/episode/chain ablations | No single evidence family solves online TP/FP. | Keep for diagnosis, not as the core method. |
| Tail suppressor / CSSM postprocess variants | Helpful for some forensic ranking cases but not a robust online unified solution. | Forensic reference only. |
| Three-view residual inference | Duplicates semantics, increases runtime/RSS, lacks cross-E3 proof. | Do not promote without strong evidence. |

The real unresolved problem:

```text
The detector must learn when to trust identity, structure, edge history, and
node memory under dataset shift.
```

The current system mostly measures rarity/residual surprise after feature
hashing. It does not directly learn conditional normality:

```text
Given past node memory, edge history, action history, and local temporal graph
state, is the current event u --a/r--> v expected?
```

## 2. Non-Negotiable Constraints

This branch must satisfy AGENTS.md:

- streaming inference: score event `e_t` before updating state with `e_t`;
- no full-test statistics;
- no future events;
- no ground-truth malicious nodes/entities before evaluation;
- no test labels, rankings, or attack windows during training, calibration, or
  model selection;
- thresholds from train/validation only;
- alert-level explanations;
- bounded memory and runtime reporting;
- invalid branches disabled or archived.

## 3. Method Summary

Target method:

```text
Lightweight Temporal Provenance Normality Model
```

Event:

```text
e_t = (src node u, action a, relation r, dst node v, object type y,
       timestamp, coarse semantic fields, raw semantic fields)
```

Online scoring:

```text
1. Read pre-event state:
   h_u(t-), h_v(t-), edge memory m_(u,r,v)(t-), global memory g(t-)

2. Predict normal event components:
   P(action | h_u, h_v, g, dt)
   P(dst_type | h_u, action, g, dt)
   P(relation | h_u, h_v, g, dt)
   P(coarse_semantic | h_u, h_v, action, relation)
   optional P(raw_semantic | coarse_semantic, h_u, h_v), with bounded influence

3. Compute nonconformity:
   score_t = action_NLL
           + dst_type_NLL
           + relation_NLL
           + edge_transition_NLL
           + coarse_semantic_NLL
           + capped_raw_identity_NLL
           + memory_transition_residual

4. Compare to validation-calibrated online threshold.

5. Emit event/node/episode alert if threshold crossed.

6. Update memories using e_t only after scoring.
```

Explainability:

Each alert must include:

- final score;
- threshold and threshold source;
- action NLL;
- relation NLL;
- dst type NLL;
- edge transition score;
- coarse semantic score;
- raw identity score, if enabled;
- memory transition residual;
- top contributing field/group;
- src/dst node ids and roles;
- pre-update state metadata such as counts or time gaps.

## 4. A-Conference / Security-Venue Design Basis

This branch follows the direction of:

- **KAIROS, IEEE S&P 2024**: learns temporal whole-system provenance graph
  evolution and scores anomalous events.
- **UNICORN, NDSS 2020**: runtime provenance detection with long-term behavior
  modeling / graph sketching.
- **Temporal Graph Networks (TGN)**: dynamic graph memory updated causally after
  each event.
- **SCARF, ICLR 2022** and **SAINT-style tabular representation learning**:
  train-time feature corruption / representation learning instead of
  test-time hand-built multi-view rules.
- **USENIX Security 2022 Dos and Don'ts of ML in Security**: rigorous
  no-leakage evaluation and no selective test-driven tuning.

Important interpretation:

These works support learning conditional temporal behavior. They do **not**
support adding more dataset-specific suppressors or manually composed evidence
terms.

## 5. Implementation Scope

New code should live in a separate branch/module path and not pollute the
current `causal_semantics.py` default path.

Preferred files:

```text
tflr_light/ltpnm.py
scripts/tflr_light/run_ltpnm.py
scripts/run/run_ltpnm_e3_1p2m.sh
docs/LTPNM_IMPLEMENTATION_PLAN.md
docs/EXPERIMENT_LOG.md
```

Do not modify the current baseline unless necessary for shared utilities.

## 6. Explicit Non-Goals

Do not implement:

- another `semantic_string_policy` variant;
- another manually weighted evidence component;
- another FP suppressor;
- another dataset-specific token/path/process/IP rule;
- threshold tuning from test outcomes;
- test-rank-aware calibration;
- full-test graph batching;
- post-hoc top-k optimization as the main result;
- three-view full inference as default.

## 7. Phase Checklist

Status values: `pending`, `in_progress`, `done`, `killed`.

| Phase | Status | Purpose | Kill Criterion |
|---|---|---|---|
| P0 Requirements Freeze | done | Stop local patching and freeze this plan. | N/A |
| P1 Data Interface | done | Build streaming train/val/test row adapter and categorical id maps from train only. | Any test-derived vocabulary or full-test stats are required. |
| P2 Lightweight Model Core | done | Implement bounded-memory temporal normality model with per-node memory and factorized predictors. | Model cannot score before update or explanations cannot be produced. |
| P3 Train/Validation Calibration | done | Train on train split, calibrate nonconformity thresholds on validation only, and attach labels only after online alert emission. | Needs labels/attack windows/test stats before scoring. |
| P4 Smoke Test | done | Run tiny CLEARSCOPE smoke for code path, RSS, throughput, output schema. | Fails streaming, RSS > 1GB on tiny, or output lacks explanations. |
| P5 1.2M E3 Diagnostic | killed | Run CLEARSCOPE/CADETS/THEIA 1.2M same config. | Does not beat current online baseline on at least two datasets and avoid catastrophic regression on the third. |
| P6 Documentation / Paper Method | killed | Convert validated method into method docs and paper framing. | Method is not better or not explainable. |

## 8. Concrete Model Design

### 8.1 Train-Only Vocabularies

Build vocabularies from train split only:

```text
action_id
relation_id
src_type_id
dst_type_id
coarse_semantic_id
raw_semantic_id, optional and capped
```

Unknown values in validation/test map to `UNK`, not to new learned parameters.

Raw identity must be bounded:

- exact raw token should never dominate the final score;
- raw identity contribution must be capped;
- coarse/structure predictors must remain active even if raw is unseen.

### 8.2 Online State

Maintain bounded state:

```text
node_memory[node_id] -> float32[d]
node_last_ts[node_id] -> int64
edge_count_sketch[(src, relation, dst)] -> count sketch or bounded LRU
node_action_count_sketch[node_id, action] -> count sketch or bounded LRU
global_memory -> float32[d]
```

Memory budget target:

```text
peak RSS < 1GB for 1.2M diagnostic where practical;
report exact RSS even if exceeded.
```

### 8.3 Prediction Heads

Use factorized linear/low-rank heads first, not a heavy GNN:

```text
context c_t = [h_src, h_dst, h_global, relation_emb, dt_features,
               src_type_emb, dst_type_emb]

action logits      = W_a c_t
dst_type logits    = W_y c_t
relation logits    = W_r [h_src, h_dst, dt]
coarse logits      = W_c c_t
edge energy        = bilinear(h_src, relation_emb, h_dst)
memory residual    = || z_t - pred_z_t ||_2^2
```

Where possible, implement with NumPy for deterministic low overhead. Use PyTorch
only if it clearly simplifies training and remains deployable.

### 8.4 Training Objective

Train self-supervised on train stream:

```text
L = CE(action)
  + CE(dst_type)
  + CE(relation)
  + CE(coarse_semantic)
  + beta * negative_sampled_edge_loss
  + gamma * memory_transition_loss
```

Negative samples:

- from train-only observed distributions;
- no test labels;
- no attack-specific tokens.

Train-time corruption/masking:

- randomly mask raw identity to force structure/coarse learning;
- randomly mask coarse identity to test structural robustness;
- never change validation/test scoring stochastically.

### 8.5 Online Nonconformity

Validation computes robust statistics or conformal quantiles:

```text
score_t = weighted sum of calibrated component nonconformity
```

Weights:

- fixed from train/validation objectives only;
- or learned on train/validation normality without labels;
- never selected from test performance.

Expected-alert-budget calibration may be used only from validation score
distribution.

## 9. Outputs

Required outputs:

```text
eval_ltpnm.json
online_event_alerts.csv
online_node_alerts.csv
online_episode_alerts.csv, optional
online_confirmed_event_alerts.csv, optional
online_confirmed_node_alerts.csv, optional
ltpnm_model_summary.json
```

CSV required fields:

```text
event_pos
timestamp_ns
src_idx
dst_idx
score
threshold
threshold_source
action_nll
relation_nll
dst_type_nll
edge_transition_score
coarse_semantic_nll
raw_identity_nll
memory_transition_residual
top_component
explanation_json
```

Evaluation must attach labels only after online alerts are emitted.

## 10. Baselines and Keep Criteria

Primary baseline:

```text
*_CAUSAL_SEMANTICS_BUDGET1000_1P2M
```

Known baseline metrics:

| Dataset | Immediate Event Alerts | Correct Events | Confirmed Event Alerts | Confirmed Correct | Immediate Node TP | Immediate Node FP |
|---|---:|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 11742 | 466 | 9009 | 415 | 39 | 3112 |
| CADETS_E3 | 2370 | 91 | 373 | 91 | 1 | 1369 |
| THEIA_E3 | 164 | 6 | 111 | 6 | 1 | 94 |

Keep criteria for P5:

- improves event precision/TP tradeoff on at least two datasets, or improves
  node TP/FP tradeoff on at least two datasets;
- no catastrophic regression on the third dataset;
- streaming output remains valid;
- peak RSS and throughput are reported;
- explanations are complete.

Kill criteria:

- worse than baseline on two datasets;
- uses test labels/rankings/stats before evaluation;
- cannot emit explanations;
- full-test batching is needed;
- model state grows unbounded.

## 11. Per-Change Required Procedure

Before each code modification:

1. Read `AGENTS.md`.
2. Read this file.
3. Update the phase status if needed.
4. Summarize which previous modification attempts are known ineffective.
5. State the current baseline and the exact hypothesis.
6. State touched files and rollback plan.
7. Check leakage risk.

After each modification:

1. Run syntax/unit/smoke checks.
2. Record command and result in `docs/EXPERIMENT_LOG.md`.
3. Record runtime/RSS if any run is performed.
4. Decide keep / modify / delete / archive.

## 12. Current Next Action

P1, P2, and P3 evaluation support are implemented in:

```text
tflr_light/ltpnm.py
scripts/tflr_light/run_ltpnm.py
scripts/run/run_ltpnm_e3_1p2m.sh
```

Confirmed by tiny CLEARSCOPE smokes:

- P1 builds train-only vocabularies, freezes them, and maps validation/test
  unknowns to deterministic `UNK`.
- P1/P2 stream checks report `timestamp_order_violations = 0` on the smoke
  slices.
- P2 computes score before online state update and writes alert explanations.
- P2 threshold source is `validation_expected_alert_budget`.
- P3 writes raw online alert CSV before loading ground truth, then attaches
  event/node labels in a post-stream evaluation pass.
- P2 smoke RSS stayed below 1GB; exact RSS is recorded in
  `ltpnm_model_summary.json`.

P5 result:

```text
LTPNM_P3P5_BUDGET1000_1P2M did not satisfy the keep criteria.
```

Summary:

- CLEARSCOPE improved event TP/precision and found all 41 observed positive
  nodes with very low delay, but with many more node FP than baseline.
- CADETS improved event TP slightly and node TP from 1 to 3, but event
  precision dropped sharply and FP increased substantially.
- THEIA missed all event and node positives.
- CADETS and THEIA peak RSS exceeded the 1GB deployment target, although
  model-state size stayed below 10MB.

Decision:

- Kill the current P2 count-table LTPNM core as a unified main method.
- Keep `run_ltpnm.py` as an experimental diagnostic branch because it is
  leakage-free, explainable, fast, and useful for identifying conditional
  edge-transition behavior.
- Do not promote P6 paper-method writing from this branch.

The next valid action must start from failure analysis, not another local
threshold tweak. The main failure is that `edge_transition_score` dominates all
three datasets; this helps CLEARSCOPE but creates many CADETS FP and misses
THEIA positives. A future branch must learn calibrated component reliability
from train/validation normality instead of using the current fixed additive
count-score core.
