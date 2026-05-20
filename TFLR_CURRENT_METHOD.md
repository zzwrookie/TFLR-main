# Current TFLR Method

This is the concise current-method snapshot for redeployment. It replaces older
long notes that mixed active code, historical candidates, and failed redesigns.

## Main Online Method

The current online method is implemented in:

```text
scripts/tflr_light/causal_semantics.py
```

It is a streaming detector:

1. Stream events in chronological order.
2. Build event roles and field tokens.
3. Fit train-only benign semantic statistics.
4. Fit a lightweight low-rank residual predictor on train events.
5. Use validation only for thresholds and alert-budget calibration.
6. Score test events online using only current and past state.
7. Emit immediate event/node alerts and bounded-delay confirmed alerts.
8. Evaluate with labels only after alert files are written.

## Main Scores

For event `e_t`, the detector computes:

```text
semantic_score_t
  = train-only field rarity / NLL proxy

residual_score_t
  = mismatch between observed semantic sketch z_t and predicted z_hat_t

attack_evidence_t
  = edge novelty + temporal burst + episode support + chain diversity

online_risk_t
  = calibrated combination of semantic, residual, and causal evidence
```

The low-rank residual predictor is:

```text
z_hat_t = ((context_t - mean) / std @ A) @ B + bias
```

where:

- `context_t` is built from previous global/source/destination state.
- `A` has shape `context_dim x rank`.
- `B` has shape `rank x latent_dim`.
- Current default latent dimension is small, and rank is usually `8`.

This reduces parameters from:

```text
context_dim * latent_dim
```

to:

```text
context_dim * rank + rank * latent_dim
```

## Online Alert Policy

The current node alert policy supports:

- `one_shot`: first threshold crossing only.
- `stateful_update`: first crossing plus later stronger-risk updates.

Metrics report both alert-row counts and unique-node counts so repeated node
updates are not confused with new node coverage.

## Current Active Result References

Online baseline:

```text
*_CAUSAL_SEMANTICS_BUDGET1000_1P2M
```

Forensic references:

```text
CLEARSCOPE_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL
CLEARSCOPE_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL
CADETS_E3_TFLR_TAIL_RERANK_SUPPRESSOR_FULL
CADETS_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL
CADETS_E3_TFLR_CSSM_UNIFIED_CANONICAL_FULL
THEIA_E3_TFLR_ADAPTIVE_MEMORY_FULL
THEIA_E3_TFLR_INTRINSIC_FIRST_FULL
THEIA_E3_TFLR_CSSM_EVIDENCE_CONJ_V2_FULL
```

See `docs/E3_CURRENT_BEST_METHOD_SUMMARY.md` for the compact result table.

## Known Limitations

- The online method is strongest as an event/episode alert baseline.
- CLEARSCOPE online node recall is high under budget calibration, but FP remains
  large.
- CADETS/THEIA event alerts can be useful, but node recall is weaker.
- Full top-k forensic ranking and online alerting are different evaluation
  views and must not be mixed in claims.

## Active Commands

Online run:

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python scripts/tflr_light/causal_semantics.py \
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

Full CSSM/TFLR forensic validation:

```bash
bash scripts/run/run_tflr_cssm_e3_serial_full.sh
```

