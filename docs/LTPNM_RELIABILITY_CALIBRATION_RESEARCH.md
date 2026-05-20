# LTPNM Component Reliability Calibration Research

Last updated: 2026-05-13.

## Problem

`LTPNM_P3P5_BUDGET1000_1P2M` failed as a unified method because the fixed
additive score was dominated by `edge_transition_score`:

- CLEARSCOPE benefited from edge-transition surprise.
- CADETS produced many false positives from benign novel edges.
- THEIA produced no true positives at the validation-calibrated threshold.

The next branch should not add another suppressor. It should learn when each
component is reliable from train normality, then use validation only for
threshold calibration.

## Relevant Open-Source A-Venue Ideas

### 1. Conformal / Risk Calibration

Sources:

- Adaptive Conformal Inference under Distribution Shift, NeurIPS 2021:
  https://proceedings.neurips.cc/paper/2021/hash/0d441de75945e5acbc865406fc9a2559-Abstract.html
- Conformal Risk Control code:
  https://github.com/aangelopoulos/conformal-risk
- Conformal time-series code:
  https://github.com/aangelopoulos/conformal-time-series

Useful idea:

Use validation scores to control alert risk/budget. For this project, this
should not fit the reliability gate itself. It should calibrate the final
weighted score after a train-only reliability gate has produced per-component
weights.

Mapping to LTPNM:

```text
score_t = sum_i reliability_i(x_t) * z_i(t)
threshold = validation_expected_alert_budget(score_validation)
```

where `z_i(t)` are standardized component nonconformities and
`reliability_i(x_t)` are learned from train normality plus train-derived
synthetic perturbations only.

### 2. Calibrated One-Class / Synthetic Native Anomalies

Sources:

- COUTA code:
  https://github.com/xuhongzuo/couta
- DeepOD library, which includes many A-venue anomaly methods:
  https://github.com/xuhongzuo/DeepOD

Useful idea:

COUTA calibrates one-class normality using uncertainty modeling and generated
"native anomalies." This is directly relevant because LTPNM has only normal
train/validation data before evaluation.

Mapping to LTPNM:

Generate synthetic corrupted events from train rows without attack tokens:

- replace relation/action with a train-sampled incompatible value;
- swap dst type while keeping src role fixed;
- create hard negative edge `(src, relation, dst')` from train-only nodes;
- perturb coarse role while preserving raw identity cap.

Train a small reliability model to assign lower normality / higher score to
these synthetic abnormal transitions while keeping real train normal events
low. Validation remains reserved for threshold calibration.

### 3. Dynamic Graph Link Prediction / Temporal Normality

Sources:

- TGN code:
  https://github.com/twitter-research/tgn
- DyGLib, NeurIPS 2023 dynamic graph library:
  https://github.com/yule-BUAA/DyGLib
- GraphMixer summary:
  https://huggingface.co/papers/2302.11636

Useful idea:

Temporal graph methods learn whether an interaction is expected from historical
node/edge context. GraphMixer is especially relevant because it argues simple
MLP + neighbor mean pooling can be enough.

Mapping to LTPNM:

Avoid a heavy TGN/GNN first. Use a lightweight GraphMixer-style reliability
gate:

```text
x_t = [
  standardized component vector z_t,
  src/dst role ids,
  action/relation ids,
  train edge count bucket,
  online edge count before event,
  src/dst degree buckets,
  src/dst age/log time gap,
  component agreement features
]

reliability_t = bounded_sigmoid(MLP(x_t))
score_t = dot(reliability_t, z_t)
```

This lets the detector downweight `edge_transition_score` for train-normal
contexts where edge novelty appears alone, while still allowing validation to
calibrate the final alert budget.

### 4. Graph Anomaly Reliability / Adaptive Attention

Sources:

- GDN, AAAI 2021:
  https://github.com/d-ailin/GDN
- GADAM, ICLR 2024:
  https://iclr.cc/virtual/2024/poster/19168
- GADAM code:
  https://github.com/PasaLab/GADAM
- ConsisGAD, ICLR 2024:
  https://github.com/Xtra-Computing/ConsisGAD
- GAD-NR, WSDM 2024:
  https://github.com/Graph-COM/GAD-NR
- ADA-GAD, AAAI 2024:
  https://github.com/jweihe/ADA-GAD

Useful idea:

Modern graph anomaly work does not treat all neighbor/edge messages as equally
trustworthy. It uses attention, adaptive message passing, reconstruction
objectives, or consistency training to decide what graph evidence should be
trusted.

Mapping to LTPNM:

The reliability gate is the streaming analogue of adaptive message passing:
the edge novelty component is only trusted when its local context and other
normality components agree.

### 5. Provenance IDS Direction

Sources:

- KAIROS code, IEEE S&P 2024:
  https://github.com/ubc-provenance/kairos
- UNICORN, NDSS 2020:
  https://tfjmp.org/publication/2020-ndss/
- StreamSpot, KDD 2016:
  https://sbustreamspot.github.io/

Useful idea:

PIDS work supports temporal provenance normality, graph sketches, streaming
edge processing, and explainable investigation. StreamSpot is especially useful
for bounded memory and streaming edge scoring.

Mapping to LTPNM:

Keep streaming edge-by-edge inference. Do not use full-test graph processing.
Use bounded sketches and validation-only calibration.

## Recommended New Branch

Name:

```text
LTPNM_RCG
Reliability-Calibrated Gating
```

Core formula:

```text
z_t = standardize([
  action_nll,
  relation_nll,
  dst_type_nll,
  edge_transition_score,
  coarse_semantic_nll,
  raw_identity_nll,
  memory_transition_residual
])

reliability_t = reliability_floor + (1 - reliability_floor) * sigmoid(W * x_t + b)

score_t = sum_i reliability_t[i] * z_t[i]
```

where `x_t` includes `z_t` plus reliability context:

```text
edge_seen_train_bucket
edge_seen_online_pre_update
src_degree_bucket
dst_degree_bucket
src_last_seen_gap
dst_last_seen_gap
src_role
dst_role
action_family
component_agreement = count(z_i > train_q95_i)
edge_only_flag = edge_high and other_components_low
```

Training:

1. Fit P2 component generators on train only.
2. Score train rows causally to collect `z_t` and `x_t`.
3. Generate train-only synthetic native anomalies.
4. Train a tiny logistic reliability gate:
   - real train normal rows should have low final score;
   - synthetic anomalies should have high final score;
   - add penalty if `edge_transition_score` gets high reliability when it is the
     only high component in train normal traces.
5. Freeze gate.
6. Calibrate final threshold on validation scores with expected alert budget.
7. Test streaming: score, alert, then update state.

Explainability:

Every alert must output:

```text
component scores z_i
component reliability weights
weighted contributions reliability_i * z_i
top weighted component
edge reliability reason:
  edge_only_downweighted / multi_component_supported / repeated_benign_context
threshold source
```

## Why This Is Better Than Another Suppressor

This is not a dataset-specific rule. It is a train-learned, validation-calibrated
reliability function:

- If validation normal traffic often has high edge novelty alone, the gate
  learns to reduce edge weight in those contexts.
- If edge novelty co-occurs with semantic, relation, memory, or role surprise,
  the gate can keep or increase edge weight.
- The final threshold remains validation-calibrated.

## Risks

- Synthetic anomalies may not match real attacks; use them only as auxiliary
  training signals.
- Validation normality can still differ from test; report drift by component.
- If the gate becomes too strong, it can suppress rare true positives. This
  must be caught by 1.2M E3 validation after smoke.

## Minimal Experiment Plan

Phase R1:

- Implement offline trace collection for train component vectors.
- No new scoring yet.

Phase R2:

- Train logistic/MLP reliability gate using normal-vs-synthetic objective.
- Output gate weights and validation calibration histograms.

Phase R3:

- Run CLEARSCOPE/CADETS/THEIA 1.2M same config.
- Keep only if:
  - THEIA no longer has 0 TP;
  - CADETS precision is not worse than baseline while TP improves;
  - CLEARSCOPE keeps most of its TP gain without explosive FP;
  - peak RSS target is addressed or exact cause is documented.

Kill if:

- edge weight remains dominant on >80% of false positives;
- THEIA still has 0 TP;
- CADETS event precision remains below baseline with much higher FP.
