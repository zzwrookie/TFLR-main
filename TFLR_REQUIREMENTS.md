# TFLR Requirements

`AGENTS.md` is the authoritative contract. This file is a short project-specific
checklist for deployment and method changes.

## Hard Requirements

- Inference must be streaming or bounded-window online.
- Test events must be scored before test-time state is updated with that event.
- Train fits models and benign profiles.
- Validation selects thresholds and calibration.
- Test labels, attack windows, GT nodes, rankings, and alert feedback are used
  only after inference for evaluation.
- Every alert must expose score, threshold basis, triggering event/entity, and
  component evidence.
- Stored model artifacts should remain lightweight; current accepted target is
  below 10 MB unless explicitly changed.
- Peak online state memory must be reported for new full or major diagnostic
  runs.

## Current Method Boundary

The current deployment-facing method is the online causal-semantics pipeline:

```text
train-only semantic rarity
+ low-rank residual prediction
+ streaming causal evidence
+ validation expected-alert-budget calibration
+ immediate and bounded-delay online alerts
```

Forensic TFLR/CSSM top-k outputs are kept as comparison references, but they are
not the primary real-time alert metric.

## Experiment Discipline

Before a new change:

1. State the baseline and hypothesis.
2. Estimate runtime and memory.
3. Check leakage risk.
4. Run a small sanity check before full E3 runs.

After a new change:

1. Report command, config, metrics, runtime, memory, and model size.
2. Decide keep, modify, delete, or archive.
3. Append the result to `docs/EXPERIMENT_LOG.md`.

