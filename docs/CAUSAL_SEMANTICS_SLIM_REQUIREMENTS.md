# Causal Semantics Slim Requirements

## Purpose

The project needs one deployable and paper-ready online detection mainline. The
mainline must be simple enough to explain, fast enough to deploy, and strict
about no-leakage evaluation.

The selected mainline is:

```text
raw semantic conditional NLL
+ SSPM low-rank residual normality
+ validation-calibrated event threshold
+ event-alert-pool staged node accumulation
```

## Must Keep

The slim implementation must keep:

```text
semantic_surprise / conditional NLL
SSPM low-rank residual normality
raw semantic policy
event-level validation threshold
node-pool staged accumulation
online_event_alerts.csv as primary candidate event output
online_confirmed_event_alerts.csv as auxiliary lower-FP event output
```

## Must Remove From Active Mainline

The active slim code path must not include:

```text
compressed semantic policy
no_identity semantic policy
multi-view residual
grouped semantic residual branch
full-stream edge novelty
last_seen / last_edge_seen wall-clock modeling
dt_global_log / dt_src_log / dt_dst_log / dt_edge_log
edge_rarity / src_rarity / dst_rarity / rel_dst_rarity in residual context
burst_score
episode_support
full evidence stack
score trace in main runs
vector_cache
forensic ranked output
top_events output
```

Legacy implementations may be archived for audit, but they must not be part of
the active slim runner.

## Semantic NLL Requirements

The active semantic NLL model must use only:

```text
action_given_src
dst_given_src_action
relation_given_roles
```

It must remove:

```text
src_given_dst_action
object_given_action
```

The score must be trained only from the train stream and calibrated only from
the validation stream.

## Network Node Requirements

NLL netflow role:

```text
netflow|ip_scope|port_bucket
```

Residual netflow text:

```text
netflow ip_exact
```

Only `dst_addr` is used as remote IP. Do not fallback to `src_addr`.

IP mapping:

```text
127.x.x.x              -> ip_loopback
0.x.x.x                -> ip_zero
10.x.x.x               -> ip_private
192.168.x.x            -> ip_private
172.16.x.x-172.31.x.x  -> ip_private
128.55.12.x            -> ip_internal_env
other valid IPv4       -> ip_public
invalid/empty          -> ip_unknown
```

Port mapping:

```text
missing/non-numeric/<=0 -> port_0
1..1023                -> port_system
1024..49151            -> port_registered
49152..65535           -> port_ephemeral
>65535                 -> port_invalid
```

`128.55.12.0/24` is an experimental environment prior for DARPA TC E3/E5. It is
not an attack-label rule.

## SSPM Residual Requirements

The old single-scale EMA residual memory must be replaced by SSPM:

```text
Structured State-Space Provenance Memory
```

SSPM must:

```text
use information-flow direction
use compact array state + node_id -> slot
score before update
update after scoring
use fixed multi-scale diagonal transition
train C1/C2/bias directly as low-rank factors
avoid BPTT
avoid learned recurrent transition
avoid wall-clock time features
```

Default parameters:

```text
latent_dim = 32
rank = 8
tau = [2,4,8,16,32,64,128,256]
batch_size = 1024
learning_rate = 0.005
l2 = 1e-4
lambda_mse = 0.25
epochs = 1
```

`latent_dim`, `rank`, and `epochs` may be CLI parameters. Defaults remain fixed.

## Event Score Requirements

For each event:

```text
semantic_tail = TailNormalize(semantic_NLL_core, validation_semantic_scores)
residual_tail = TailNormalize(residual_sspm_score, validation_residual_scores)
event_score = 0.5 * semantic_tail + 0.5 * residual_tail
```

Tail normalization:

```text
p = (# validation_scores >= current + 1) / (N_val + 1)
tail = -log(p)
```

Threshold:

```text
target_rate = expected_event_alert_budget / expected_alert_horizon_events
threshold = Quantile(validation_event_scores, 1 - target_rate)
```

Alert-rate cap is monitoring only in the first version. It must not drop alerts.

## Node-Pool Requirements

Node-pool score:

```text
candidate_mass = sum(top_m event_score touching node)
confirmed_mass = sum(top_m confirmed_event_score touching node)
node_pool_score = candidate_mass + confirmed_weight * confirmed_mass
```

Defaults:

```text
top_m = max_recent_events_per_node = 32
confirmed_weight = 0.5
```

Allowed small comparisons:

```text
top_m in {16,32,64}
confirmed_weight in {0.5,1.0}
```

Explanation-only fields:

```text
residual_max
residual_mean
chain_diversity_pool
repeated_consistency
candidate_event_count
confirmed_event_count
distinct_action_family_count
distinct_peer_kind_count
distinct_relation_count
```

These fields must not enter the initial main node-pool score.

## Output Requirements

Raw label-free streaming outputs:

```text
online_event_alerts.raw.csv
online_confirmed_event_alerts.raw.csv
node_pool_checkpoints.raw.csv
final_node_pool_alerts.raw.csv
```

Post-inference evaluated outputs:

```text
online_event_alerts.csv
online_confirmed_event_alerts.csv
node_pool_checkpoints.csv
final_node_pool_alerts.csv
eval_causal_semantics_slim.json
eval_causal_semantics.json
```

Do not output:

```text
causal_semantics_ranked.csv
causal_semantics_top_events.csv
online_*_score_trace.csv
```

JSON must include:

```text
labels_attached_after_streaming = true
raw_outputs_are_label_free = true
ground_truth_used_only_for_evaluation = true
```

## Cache Requirements

Support:

```text
--precompute_cache_mode off|read|write|auto
--precompute_cache_dir outputs/precompute_cache/causal_semantics_slim
PRECOMPUTE_CACHE_MODE
PRECOMPUTE_CACHE_DIR
```

Cache path:

```text
outputs/precompute_cache/causal_semantics_slim/<DATASET>/<fingerprint>.pkl
```

Cache train and validation artifacts only:

```text
semantic NLL counts/vocab
SSPM C1/C2/bias
validation_semantic_scores_sorted
validation_residual_scores_sorted
validation_event_scores_sorted
confirmed calibration sorted scores if used
```

Never cache:

```text
test scores
test labels
test rankings
test outputs
```

`read` mode must fail on cache miss. `auto` may train/validate on miss and then
write cache.

## Acceptance Requirements

The 1.2M E3 slim runs must be compared with:

```text
*_CAUSAL_SEMANTICS_BUDGET1000_1P2M
```

Initial gate:

```text
event TP >= 80% of baseline
event FP <= 120% of baseline
```

Also report:

```text
confirmed event TP/FP
node-pool TP/FP
RSS
throughput
state slots
state array MB
cache hit/miss
```

