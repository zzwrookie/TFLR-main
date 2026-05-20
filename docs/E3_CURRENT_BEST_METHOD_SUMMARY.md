# E3 Current Best Summary

Last cleanup: 2026-05-12.

This file keeps only the deployment-relevant result summary. Detailed historical
experiments remain in `docs/EXPERIMENT_LOG.md`.

## Key Conclusion

There is no single proven method that is best on CLEARSCOPE_E3, CADETS_E3, and
THEIA_E3 for low-FP node detection.

Current practical split:

- Primary online baseline: `CAUSAL_SEMANTICS_BUDGET1000_1P2M`.
- Forensic/full top-k references: dataset-specific TFLR/CSSM outputs.
- Online alert metrics and final ranked top-k metrics must be reported
  separately.

## Online Baseline

Active result family:

```text
*_CAUSAL_SEMANTICS_BUDGET1000_1P2M
```

Configuration:

```text
max_train_events = 200000
max_ref_events = 62748
max_test_events = 1200000
online_expected_alert_budget = 1000
online_expected_alert_horizon_events = 1200000
```

Representative 1.2M online metrics:

| Dataset | Immediate Event Alerts | Correct Events | Confirmed Event Alerts | Confirmed Correct | Immediate Node TP | Immediate Node FP |
|---|---:|---:|---:|---:|---:|---:|
| CLEARSCOPE_E3 | 11742 | 466 | 9009 | 415 | 39 | 3112 |
| CADETS_E3 | 2370 | 91 | 373 | 91 | 1 | 1369 |
| THEIA_E3 | 164 | 6 | 111 | 6 | 1 | 94 |

Interpretation:

- CLEARSCOPE: high node recall, high FP.
- CADETS: event-level confirmation is useful; node attribution is weak.
- THEIA: low alert volume; limited positives in the 1.2M slice.

## Forensic Full References

These are post-inference ranking/evaluation references, not online alerts.

| Dataset | Current Useful Reference | Note |
|---|---|---|
| CLEARSCOPE_E3 | `TFLR_TAIL_RERANK_SUPPRESSOR_FULL` | Moves attack cluster earlier, still weak under low FP. |
| CLEARSCOPE_E3 | `TFLR_CSSM_EVIDENCE_CONJ_V2_FULL` | Useful CSSM baseline and online-threshold fix reference. |
| CADETS_E3 | `TFLR_CSSM_UNIFIED_CANONICAL_FULL` | Strong target-constrained reference among retained outputs. |
| CADETS_E3 | `TFLR_TAIL_RERANK_SUPPRESSOR_FULL` | Balanced FP/TP comparison point. |
| CADETS_E3 | `TFLR_CSSM_EVIDENCE_CONJ_V2_FULL` | CSSM evidence comparison point. |
| THEIA_E3 | `TFLR_ADAPTIVE_MEMORY_FULL` | Strongest retained THEIA high-recall reference. |
| THEIA_E3 | `TFLR_INTRINSIC_FIRST_FULL` | Strong compact forensic reference. |
| THEIA_E3 | `TFLR_CSSM_EVIDENCE_CONJ_V2_FULL` | Cleaner FP reference. |

## What Was Removed From Active Outputs

Moved to `outputs/archive_20260512_redeploy/`:

- `EVIDENCE_BAND`;
- `V3_FAST_SELECTIVE`;
- `TAIL_SKETCH16`;
- `ACTIVITY_CHAIN`;
- `V2_TAIL_PRESSURE`;
- `SNC_UNIFIED`;
- `COMPACT_CONFIRM_FULL`;
- `RESIDUAL_FUSION_CALIB_FULL`;
- `LEARNED_EVIDENCE`;
- smoke, diagnostic, trace, and ablation outputs.

Reason: these were documented as regressing, non-improving, too slow, incomplete,
or not deployment-facing.

## Current Next Step

For redeployment, use the online causal-semantics baseline first. Treat full
TFLR/CSSM ranked outputs as forensic references and ablation context, not as the
main paper-facing online result.

