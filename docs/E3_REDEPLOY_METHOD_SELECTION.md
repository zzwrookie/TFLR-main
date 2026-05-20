# E3 Redeploy Method Selection

Last updated: 2026-05-13.

This document records the corrected deployment interpretation for the current E3
work. It separates event-level online alerting from pooled node-level alerting
so future server redeployment does not mix real-time event alerts with auxiliary
forensic node rankings.

## Correct Online Definition

Primary online output is event-level alerting:

```text
event arrives
  -> compute event score using train/validation models and past online state
  -> compare with validation-calibrated threshold
  -> if score crosses threshold, write online_event_alerts.csv
```

The primary event metric is computed on the emitted event alerts:

```text
TP event = event_label in {suspicious, malicious}
FP event = emitted alert whose event_label is benign
```

Labels are attached only after the alert is emitted, for evaluation.

## Node Alert Pool Definition

Node alerting should be treated as a second-stage pool over online event alerts,
not as the primary real-time detector:

```text
online event alert pool
  -> accumulate node scores for src/dst nodes touched by alerted events
  -> update node risk as attack-chain evidence appears
  -> emit or report suspicious nodes from the pool
```

For the current redeployment, it is acceptable to report node alerts after the
test stream ends:

```text
test stream finished
  -> aggregate nodes from online event alert pool
  -> output node alert metrics
```

This is a staged online / delayed node alert. It is not an immediate event
alert, but it remains leakage-free if the node accumulator uses only event
alerts and scores produced chronologically during the stream.

For the first redeployed version, the stream-end node pool can be inspected with
top-k ranking:

```text
final_node_pool_alerts.csv
  -> sort nodes by accumulated pool score
  -> report top-k diagnostic node metrics after inference
```

This top-k node report is diagnostic. Its purpose is to check whether benign and
malicious nodes are separable in the alert-event pool. If the separation is
good, a later production version can replace top-k inspection with fixed
train/validation clustering or hourly persistence patterns, reducing dependence
on a node threshold.

A later production variant can checkpoint the pool every hour:

```text
hourly pool snapshot
  -> if a node has persistent high-risk windows or repeated attack-chain pattern
     then emit a stronger node alert
```

The hourly rule must be fixed from train/validation only and must not use test
labels or full-test statistics.

## Current Useful Active Results

### Unified Event-Online Baseline

Use as the current active deployment baseline:

```text
*_CAUSAL_SEMANTICS_BUDGET1000_1P2M
```

Metrics:

| Dataset | Event alerts | Correct event alerts | False event alerts | Correct ratio | Pooled node TP | Pooled strict FP | Pooled relaxed FP |
|---|---:|---:|---:|---:|---:|---:|---:|
| `CLEARSCOPE_E3` | 11742 | 466 | 11276 | 0.0397 | 39 | 3112 | 2656 |
| `CADETS_E3` | 2370 | 91 | 2279 | 0.0384 | 1 | 1369 | 763 |
| `THEIA_E3` | 164 | 6 | 158 | 0.0366 | 1 | 94 | 33 |

Confirmed event metrics:

| Dataset | Confirmed event alerts | Correct confirmed | False confirmed | Correct ratio |
|---|---:|---:|---:|---:|
| `CLEARSCOPE_E3` | 9009 | 415 | 8594 | 0.0461 |
| `CADETS_E3` | 373 | 91 | 282 | 0.2440 |
| `THEIA_E3` | 111 | 6 | 105 | 0.0541 |

Interpretation:

- This is the safest active event-online baseline.
- CADETS confirmation is useful at the event layer.
- CLEARSCOPE gets high pooled-node recall but high FP.
- THEIA has low alert volume in 1.2M, but only weak node recall.

### CLEARSCOPE-Specific Diagnostic Signal

`EDGE_CHAIN` in the causal-semantics ablation is useful for CLEARSCOPE:

```text
CLEARSCOPE_E3 EDGE_CHAIN 1.2M:
online pooled node = 36 TP / 1811 strict FP / 1448 relaxed FP
auxiliary top-k    = 34 TP / 966 strict FP / 666 relaxed FP at top1000
```

Decision:

- Keep `chain_diversity` / causal chain evidence as a typed input.
- Do not deploy `EDGE_CHAIN` as a standalone unified method because CADETS and
  THEIA do not show the same benefit.

### Compressed Semantic Policy

`CAUSAL_SEMANTICS_POLICY_COMPRESSED_BUDGET1000_1P2M` improves CLEARSCOPE event
volume and node-pool FP, but is not unified:

| Dataset | Correct event alerts | False event alerts | Pooled node TP | Pooled strict FP | Decision |
|---|---:|---:|---:|---:|---|
| `CLEARSCOPE_E3` | 4537 | 37239 | 39 | 1561 | useful diagnostic |
| `CADETS_E3` | 102 | 3432 | 1 | 3144 | weak |
| `THEIA_E3` | 0 | 10 | 0 | 8 | fails |

Decision:

- Do not use compressed policy as the redeploy default.
- Keep it as an optional CLEARSCOPE diagnostic or ablation reference only.

## Useful Forensic / Staged Node References

These methods are not event-online detectors. They are useful because their
node ranking can be interpreted as a final test-stream node pool report, or as
the target behavior for an hourly / staged node accumulator.

### CADETS

Historical `TFLR_MID_RANK_GATE_FULL` is the best useful CADETS staged-node
reference:

```text
CADETS_E3 TFLR_MID_RANK_GATE_FULL:
relaxed FP<1000: topk=1800, TP=49, FP=719, FN=23
strict historical scan: topk=700, TP=44, FP=656
model_size ~= 4.14 MB
runtime_state ~= 527 MB
```

Decision:

- Worth migrating conceptually into the event-alert-pool node accumulator.
- The useful part is not the literal mid-rank top-k slicing; it is the evidence
  behind the gate:
  - compact malicious chain evidence;
  - adaptive memory deviation;
  - association / relation discrepancy;
  - validation-tail style calibration.
- Reimplement as streaming node-pool features over alerted events, not as a
  full-test sorted postprocessor.

CADETS and THEIA should use the same node-pool accumulator design. They may use
different validation-calibrated operating points, but not different
dataset-specific evidence definitions. Before calling the node pool unified,
the same accumulator should be ablated on all three E3 datasets:

```text
POOL_SCORE_ONLY
POOL_SCORE_CHAIN
POOL_SCORE_ADAPTIVE
POOL_SCORE_ASSOC_REL
POOL_SCORE_CHAIN_ADAPTIVE_ASSOC
```

The keep criterion is not that every dataset has the same best component. The
criterion is that one shared accumulator improves or preserves the staged
node-pool separation across CLEARSCOPE, CADETS, and THEIA without dataset-
specific rescue rules.

### THEIA

The strongest retained THEIA staged-node references are:

```text
THEIA_E3 TFLR_ADAPTIVE_MEMORY_FULL:
relaxed FP<1000: topk=28000, TP=91, FP=908, FN=27
model_size ~= 4.14 MB

THEIA_E3 TFLR_INTRINSIC_FIRST_FULL:
relaxed FP<1000: topk=26000, TP=88, FP=837, FN=30
model_size ~= 4.01 MB

THEIA_E3 TFLR_CSSM_EVIDENCE_CONJ_V2_FULL:
relaxed FP<1000: topk=26000, TP=78, FP=551, FN=40
model_size ~= 4.15 MB
```

Decision:

- Adaptive memory is useful for THEIA high recall.
- Intrinsic-first is a compact ranking prior.
- CSSM V2 is a cleaner-FP reference.
- These should not be copied as separate dataset-specific branches. Their
  reusable idea is a node accumulator that combines residual normality,
  adaptive-memory deviation, and causal evidence from the event alert pool.

### CLEARSCOPE

Current retained TFLR tail-rerank suppressor is not strong enough as a staged
node reference:

```text
CLEARSCOPE_E3 TFLR_TAIL_RERANK_SUPPRESSOR_FULL:
strict FP<1000: top100, TP=1, FP=99
relaxed FP<1000: top100, TP=1, FP=67
```

Decision:

- Do not use this as the CLEARSCOPE redeploy target.
- Use causal-semantics event alerts and chain evidence instead.

## What To Redeploy Now

Minimum deployable package:

```text
scripts/tflr_light/causal_semantics.py
scripts/run/... command wrappers used by causal_semantics
docs/CURRENT_CAUSAL_SEMANTICS_METHOD.md
docs/E3_CURRENT_BEST_METHOD_SUMMARY.md
docs/E3_REDEPLOY_METHOD_SELECTION.md
active outputs/results/tflr_light/*CAUSAL_SEMANTICS_BUDGET1000_1P2M*
```

Optional reference outputs to keep:

```text
outputs/results/tflr_light/CLEARSCOPE_E3_CAUSAL_SEMANTICS_POLICY_COMPRESSED_BUDGET1000_1P2M
outputs/results/tflr_light/CADETS_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL
outputs/results/tflr_light/THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL
outputs/results/tflr_light/THEIA_E3_TFLR_INTRINSIC_FIRST_FULL
outputs/results/tflr_light/THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL
```

Historical `TFLR_MID_RANK_GATE_FULL` metrics should be kept in documentation as
CADETS design evidence, even if the raw output directory has been archived or
cleaned.

## Methods Not Worth Promoting

Do not redeploy as main methods:

- `FULL_EVIDENCE` / `FULL_CONFIRM` as a fixed universal score stack;
- `EDGE_ONLY`, `EDGE_BURST`, `EDGE_EPISODE` as standalone methods;
- compressed semantic policy as the universal default;
- CLEARSCOPE `TFLR_TAIL_RERANK_SUPPRESSOR_FULL` as the CLEARSCOPE target;
- multi-view behavior branches unless a future result proves a large gain under
  the memory budget.

## Next Implementation Target

The next useful implementation is not another independent detector. It should
merge the useful forensic-stage evidence into the current online event pipeline:

```text
1. score events online with causal_semantics
2. threshold events using validation expected-alert-budget
3. maintain an alert-event pool
4. update node-pool state only from alerted events and past state
5. compute node_pool_score from:
   - accumulated event score;
   - repeated high-risk event count;
   - causal chain diversity;
   - adaptive-memory deviation;
   - association / relation discrepancy;
   - compact malicious-chain support
6. output:
   - online_event_alerts.csv as the primary online metric
   - final_node_pool_alerts.csv after stream end
   - optional hourly_node_pool_alerts.csv in a later production variant
```

This preserves the corrected online definition while allowing strong historical
offline node-ranking ideas to contribute to staged node alerting.

## Leakage Boundary

Allowed:

- train-only semantic/residual/adaptive profiles;
- validation-only thresholds and alert budgets;
- online state updated in timestamp order;
- final node-pool report computed from already emitted event alerts.

Forbidden:

- choosing node-pool thresholds from test labels;
- sorting full test events before event alerting;
- using full-test node statistics before scoring;
- dataset-specific attack strings or rescue rules;
- using final TFLR top-k ranks as features during event scoring.
