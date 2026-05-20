# Current Causal Semantics Method

This is the deployment-facing summary of the current online detector.

## Purpose

`scripts/tflr_light/causal_semantics.py` is the current online alert pipeline. It
is designed to be:

- streaming;
- validation-calibrated;
- explainable;
- leakage-free;
- lightweight enough for deployment diagnostics.

## Data Roles

```text
train      fit semantic statistics and residual model
validation choose thresholds and expected alert budget calibration
test       score events online, then evaluate after inference
```

Ground truth is loaded only after alert CSVs are produced.

## Event Abstraction

Each database row is converted into a compact causal event:

```text
src_role, dst_role, relation/action, field tokens, timestamp
```

Examples:

```text
process -> file      read/write
process -> netflow   send/recv
process -> process   spawn
```

The method does not use attack-specific tokens, GT nodes, or test-derived
filters.

## Train-Time Models

### Semantic Rarity

Train-only counters estimate role/field rarity:

```text
NLL(value | context) = -log P_train(value | context)
```

These NLL-like scores form the semantic rarity part of event risk.

### Low-Rank Residual

The event is encoded as a small semantic sketch `z_t`. A causal context vector is
built from previous global/source/destination state. The model predicts:

```text
z_hat_t = ((context_t - mean) / std @ A) @ B + bias
```

The residual between `z_t` and `z_hat_t` gives prediction surprise.

## Online Evidence

During test streaming, the detector maintains bounded online state and computes:

- `edge_novelty`: current causal edge is rare or unseen in past state;
- `temporal_burst`: recent novelty accumulates quickly for the same node/window;
- `episode_support`: neighboring events in a short causal window support the
  same suspicious episode;
- `chain_diversity`: roles/actions/transitions in the episode are diverse;
- `residual_score`: event semantic sketch is hard to predict from benign state.

Each alert row includes component scores and threshold basis for audit.

## Alert Flow

```text
event arrives
  -> score with past state
  -> emit immediate event/node candidate if threshold crossed
  -> update bounded episode/window state
  -> optionally emit bounded-delay confirmed event/node alert
  -> update online memories
```

Node policy:

- `one_shot`: first crossing only.
- `stateful_update`: first crossing plus later stronger evidence updates.

## Metrics

Primary online outputs:

```text
online_event_alerts.csv
online_node_alerts.csv
online_confirmed_event_alerts.csv
online_confirmed_node_alerts.csv
eval_causal_semantics.json
```

Forensic ranked CSVs are auxiliary and must not be described as real-time
alerts.

## Current Best Online Reference

The current unified online baseline is:

```text
*_CAUSAL_SEMANTICS_BUDGET1000_1P2M
```

Known behavior:

- CLEARSCOPE node recall is high but FP is large.
- CADETS event precision is the strongest among the three in the 1.2M slice.
- THEIA has low alert volume but weak node-level recall in the same slice.

See `docs/E3_CURRENT_BEST_METHOD_SUMMARY.md` for the current compact numbers.

## Memory Notes

Main online memory sources:

- node metadata maps;
- train-only semantic counters;
- residual model state and calibration buffers;
- online edge/window/episode sketches;
- node alert state;
- optional diagnostic score traces.

For deployment, keep score tracing and ablation diagnostics disabled unless they
are explicitly needed.

## Leakage Check

This method is acceptable only when:

- train/validation/test roles stay separated;
- thresholds come from train/validation;
- test labels are evaluation-only;
- no full-test statistics are used for scoring;
- no dataset-specific rescue rule is enabled by default.

