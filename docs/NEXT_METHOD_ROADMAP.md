# Next Method Roadmap After E3 Attempts

Last updated: 2026-05-13.

## Current Diagnosis

The project does not fail because "rules exist." It fails because many recent
branches used rules as final score engineering:

```text
final_score = residual + edge_novelty + burst + episode + suppressor + ...
```

That pattern is hard to generalize, hard to explain as one method, and easy to
overfit to one dataset's failure mode. The next method should keep useful rules
only as constrained streaming evidence generators, not as hand-tuned final
decision logic.

## What Has Been Learned

### Reliable Findings

1. Online evaluation must remain the main result.

Top-k forensic ranking can show that a signal exists, but it is not the paper's
main real-time detection claim. The project should report:

- immediate event/node alerts;
- bounded-delay episode/node alerts;
- delay;
- TP/FP;
- RSS;
- throughput.

2. Validation expected-alert-budget calibration is useful.

Fixed quantiles such as q9999 are brittle. Expected-alert-budget calibration
is a valid online thresholding mechanism as long as it uses validation only.

3. Causal-semantics online baseline is currently the safest deployable base.

Current active baseline:

```text
*_CAUSAL_SEMANTICS_BUDGET1000_1P2M
```

It is not perfect, but it is the most stable online reference across E3.

4. Some rules contain real signal.

The following should not be deleted conceptually:

- edge/transition novelty;
- temporal burst;
- episode support;
- causal chain diversity;
- validation-calibrated thresholding;
- bounded-delay confirmation;
- node state updates.

The problem is not these rules themselves. The problem is using them as
manually weighted final post-hoc score terms.

### Failed Or Weak Directions

1. Pure additive evidence stacking is not enough.

Branches such as V3, FAST_SELECTIVE, tail pressure, activity-normalized chain,
and similar variants repeatedly moved FP/TP tradeoffs around without solving
CLEARSCOPE/CADETS/THEIA together.

2. Pure semantic/token policy changes are not enough.

Raw/compressed/no-identity/grouped semantic encoders changed the surface tokens,
but did not provide a consistent online improvement. This means the bottleneck
is not only token representation.

3. Multi-view behavior was too costly relative to benefit.

It increased memory and inference cost without proving a decisive gain. The
next method should use one compact shared encoder, not multiple duplicated
semantic views.

4. LTPNM fixed count-table normality is not sufficient.

It was fast and explainable, but:

- CLEARSCOPE gained event TP with many FP;
- CADETS precision remained weak;
- THEIA remained 0 TP.

5. LTPNM_RCG reliability calibration was not enough.

RCG improved CADETS FP relative to fixed LTPNM, but:

- CLEARSCOPE node TP collapsed;
- THEIA remained 0 TP;
- RSS and throughput worsened;
- learned reliability did not discover a useful real-attack boundary.

This suggests the current component set lacks the right positive attack-chain
state, not merely the right component weights.

## Main Conclusion

The next step should not be "remove all rules" or "add another suppressor."

The right direction is:

```text
Streaming attack-state model with rule-derived evidence as typed inputs.
```

Rules stay, but they become:

- typed evidence features;
- constraints;
- explanations;
- ablation units.

They should not be the final hand-tuned detector.

## Proposed Next Main Method

Name:

```text
STEPS
Streaming Typed Evidence Provenance State model
```

Alternative paper name:

```text
Conformal Streaming Provenance State Model
```

## Core Idea

For each incoming event:

```text
e_t = (src, action, relation, dst, timestamp, semantic fields)
```

The model maintains streaming state:

```text
node_state[src]
node_state[dst]
edge_state[(src, relation, dst)]
episode_state[short_time_window, causal_neighborhood]
global_calibration_state
```

It then computes a small typed evidence vector:

```text
x_t = [
  semantic_surprise,
  transition_surprise,
  edge_novelty,
  burst_score,
  episode_support,
  chain_diversity,
  node_state_delta,
  repeated_window_risk
]
```

A lightweight train-only model estimates:

```text
risk_t = f_theta(x_t, node_state[src], node_state[dst], episode_state)
```

Then validation selects online thresholds:

```text
immediate_threshold
confirmed_threshold
```

Test-time order is:

```text
score event -> emit candidate alert if needed -> update node/episode state
-> confirm within bounded delay if repeated typed evidence accumulates
```

## Why This Differs From The Failed Rule Stack

Old pattern:

```text
score = a * edge_novelty + b * burst + c * episode - d * suppressor
```

New pattern:

```text
typed evidence -> recurrent/online state -> calibrated risk
```

Rules become input channels and explanations. The learned state model decides
when their combination is abnormal under train normality.

## Concrete Model Shape

Use a very small model, not a heavy GNN:

```text
Embedding/action/type/coarse-role tables
Node memory: 16 to 32 dimensions
Episode sketch: bounded count/minhash or top-K typed evidence counters
Risk head: logistic or tiny MLP, hidden size 16 to 32
```

Model target:

Train only on normal stream plus train-derived synthetic perturbations:

```text
normal event/window -> low risk
synthetic inconsistent transition/window -> high risk
```

Validation:

```text
choose alert budget and confirmation threshold
```

Test:

```text
labels used only after alerts for evaluation
```

## Required Change In Evaluation

Stop optimizing top-k as the main result.

Main result should be:

```text
online immediate candidate alerts
online bounded-delay confirmed alerts
event TP/FP
node TP/FP
detection delay
RSS
throughput
model size
```

Forensic ranked CSV remains secondary.

## What To Implement First

Do not implement all at once. The next implementation should be a diagnostic
that can kill the idea quickly.

### Step 1: Add Full Online Score Trace For Current Best Baseline

For `CAUSAL_SEMANTICS_BUDGET1000_1P2M`, output a bounded top-risk trace plus
positive-window replay diagnostics:

```text
event_pos
timestamp
event_label after inference
node label after inference
semantic_surprise
edge_novelty
burst
episode_support
chain_diversity
node_state_delta
online_risk
threshold
alerted or not
```

Purpose:

Determine whether missed THEIA/CADETS positives have any visible streaming
evidence at all.

Decision:

- If positives have no component tail signal, component engineering cannot
  solve the problem.
- If positives have signal but threshold/state loses them, build STEPS.

### Step 2: Replace Hand Score With Small Stateful Risk Head

Use the current causal-semantics evidence vector as input, but replace the
manual final score with:

```text
stateful_risk = tiny_mlp([evidence_vector, node_memory_delta, episode_memory])
```

Training:

- train normal events/windows as low risk;
- train-only synthetic transition/episode corruptions as high risk;
- no validation labels;
- no test labels.

Validation:

- calibrate immediate alert threshold;
- calibrate bounded-delay confirmation threshold.

### Step 3: Keep Confirmation, But Make It Model-Based

Current bounded-delay confirmation is conceptually right. Keep it, but replace
manual rules with:

```text
confirmed_risk = risk(event) + risk(short_window_episode_state)
```

Confirm if validation-calibrated threshold is crossed within:

```text
1 to 5 minutes or fixed event-count window
```

### Step 4: Memory Target

Hard target:

```text
peak inference RSS < 1 GB
model state < 10 MB
```

Implementation requirements:

- streaming CSV writers;
- no full alert list if not needed;
- bounded node state with LRU/time eviction;
- bounded edge/episode sketch;
- no multi-view duplicated dictionaries.

## What Not To Do Next

Do not run full E3 for:

- current LTPNM_RCG;
- another tail-pressure variant;
- another semantic compression variant;
- another manually weighted evidence stack.

Do not tune thresholds from test results.

Do not introduce dataset-specific rules for CLEARSCOPE, CADETS, or THEIA.

## Keep / Modify / Archive Decision

Keep:

- `CAUSAL_SEMANTICS_BUDGET1000_1P2M` as the current online baseline;
- validation expected-alert-budget calibration;
- bounded-delay confirmation concept;
- typed evidence outputs for explanations.

Modify:

- final scoring should become a compact stateful learned risk head;
- rules should become typed evidence inputs, not final score arithmetic.

Archive or keep disabled:

- LTPNM fixed count-table branch as diagnostic only;
- LTPNM_RCG as diagnostic only;
- manually stacked evidence variants that failed E3 1.2M.

## Next Experiment To Run

Name:

```text
CAUSAL_SEMANTICS_SCORE_TRACE_AUDIT_E3_1P2M
```

Goal:

Before coding another detector, prove whether current evidence can see missed
positives.

Expected output:

```text
score_trace_top_events.csv
positive_event_replay.csv
component_tail_reachability.json
```

Keep criterion:

- At least two datasets show that missed positives have component-tail signal
  within a bounded online window.

Kill criterion:

- THEIA positives still have no evidence tail under current components.

If keep criterion passes, implement STEPS. If kill criterion triggers, the
project needs a different semantic/provenance representation, not more scoring
logic.
