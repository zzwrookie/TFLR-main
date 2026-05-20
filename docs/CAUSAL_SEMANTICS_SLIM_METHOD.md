# Causal Semantics Slim Method

## Abstract

Causal Semantics Slim is a streaming provenance detector for DARPA-style system
event streams. It scores each event online using two train-only normality
signals: conditional semantic surprise and a low-rank Structured State-Space
Provenance Memory residual. Event thresholds are calibrated on validation by an
expected alert budget. Node reports are staged summaries accumulated from the
online event alert pool, not offline full-test rankings.

## Data Flow

Each event arrives as:

```text
e_t = (src, action, dst, timestamp, src_type, dst_type, semantic fields)
```

The event is converted into information-flow direction:

```text
info_src, info_dst, relation_id, src_type, dst_type = information_flow(...)
```

For example:

```text
EVENT_SENDMSG: process -> netflow
EVENT_RECVMSG: netflow -> process
```

All SSPM residual state and context use information-flow direction.

## Semantic Conditional NLL

The semantic model learns train-only conditional distributions over normal
behavior. The slim version keeps only three conditional families:

```text
P(action_family | src_role)
P(dst_role | src_role, action_family)
P(relation | src_kind, dst_kind)
```

For an event:

```text
nginx --EVENT_SENDMSG--> 128.55.12.3:443
```

NLL semantic roles may look like:

```text
src_role = process|exe_nginx|dir_sbin
dst_role = netflow|ip_internal_env|port_system
action_family = write_send
relation = rel_3
```

The NLL score asks:

```text
How unusual is this action/target/relation under normal train behavior?
```

It does not use labels or attack windows.

## Network Semantics

Network semantics are split by purpose.

For NLL, the network role is coarse:

```text
netflow|ip_scope|port_bucket
```

This helps learn normal communication types, such as:

```text
process -> ip_public + port_system
process -> ip_internal_env + port_system
process -> ip_private + port_registered
```

For SSPM residual, the network text keeps only exact IP:

```text
netflow ip_128_55_12_3
```

It excludes port and scope. This lets residual memory notice concrete remote
identity changes without turning the NLL model into an IP rarity detector.

## Semantic Sketch

The residual branch encodes the event into a small hash sketch:

```text
z_t = SemanticSketch(e_t) in R^d
```

Default:

```text
d = 32
```

Example residual text:

```text
action:event_sendmsg
object:netflow
a_process
exe_nginx
dir_sbin
event_sendmsg
o_netflow
netflow
ip_128_55_12_3
```

Each token is hashed into one of 32 dimensions with a sign. The resulting vector
is L2-normalized.

## SSPM Residual

SSPM replaces the old single-scale EMA memory with a fixed multi-scale diagonal
state-space update:

```text
h' = A h + (1 - A) u
```

where:

```text
A = diag(a_1, ..., a_d)
a_i = exp(-1 / tau_i)
```

The fixed scales are:

```text
tau = [2,4,8,16,32,64,128,256]
```

For `d=32`, the list repeats four times.

Small `tau` dimensions capture short participation-indexed changes and bursts.
Large `tau` dimensions capture long stable behavior. The scale is event
participation order, not wall-clock time.

State:

```text
H[node_id] in R^32
h_g        in R^32
```

State is stored as compact arrays with `node_id -> slot`.

Scoring uses old state:

```text
h_src = H[info_src]
h_dst = H[info_dst]
h_g   = global state
```

Context:

```text
c_t = [h_g, h_src, h_dst, onehot(relation), onehot(src_type), onehot(dst_type)]
```

With `d=32`, `7` relations, and `4` entity types:

```text
context_dim = 3*32 + 7 + 4 + 4 = 111
```

Prediction:

```text
pred_z = c_t @ C1 @ C2 + bias
```

Default matrix sizes:

```text
c_t: 1 x 111
C1: 111 x 8
C2: 8 x 32
bias: 32
pred_z: 1 x 32
```

Trainable parameters:

```text
C1: 888
C2: 256
bias: 32
total: about 1176
```

This is direct low-rank learning. It is not full-matrix training followed by
SVD.

Residual:

```text
pred_norm = normalize(pred_z)
cosine_residual = 1 - dot(pred_norm, z_t)
mse_residual = mean((pred_norm - z_t)^2)
residual_sspm_score = cosine_residual + 0.25 * mse_residual
```

After scoring, SSPM updates:

```text
u_src = z_t
u_dst = normalize(z_t + h_src_old)

H[info_src] = A * h_src_old + g * u_src
H[info_dst] = A * h_dst_old + g * u_dst
h_g         = A * h_g       + g * z_t
```

Self-loop:

```text
H[node] = A * h_old + g * normalize(z_t + h_old)
```

## Training

Training uses train stream only:

```text
for event in train:
    z_t = encode(event)
    c_t = context before update
    update C1/C2/bias by ordered mini-batch SGD
    update SSPM state
```

Defaults:

```text
batch_size = 1024
learning_rate = 0.005
l2 = 1e-4
epochs = 1
```

The train, validation, and test states are independent. Validation and test each
start from empty state.

## Validation Calibration

Validation computes:

```text
semantic_NLL_core
residual_sspm_score
event_score
```

No validation labels are used.

Tail normalization:

```text
p = (# validation_scores >= current + 1) / (N_val + 1)
tail = -log(p)
```

Event score:

```text
event_score = 0.5 * semantic_tail + 0.5 * residual_tail
```

Expected-budget threshold:

```text
target_rate = expected_event_alert_budget / expected_alert_horizon_events
threshold = Quantile(validation_event_scores, 1 - target_rate)
```

## Online Inference

For each test event:

```text
1. Build semantic fields.
2. Compute semantic_NLL_core.
3. Encode residual z_t.
4. Build SSPM context from old state.
5. Predict z_t and compute residual_sspm_score.
6. Tail-normalize semantic and residual scores using validation arrays.
7. Compute event_score.
8. Emit event alert if event_score >= threshold.
9. Update SSPM state after scoring.
10. Update staged node-pool state if an alert was emitted.
```

This is streaming and causal: the event is scored before it updates memory.

## Confirmed Events

Immediate alerts are high-recall candidates:

```text
online_event_alerts.raw.csv
```

Confirmed alerts are auxiliary lower-FP online outputs:

```text
online_confirmed_event_alerts.raw.csv
```

Node-pool accumulation uses candidate events, not only confirmed events.
Confirmed events add extra node weight.

## Node Pool

The node-pool report is staged online accumulation from emitted event alerts.
It is not a full-test forensic ranking.

For each node:

```text
candidate_mass = sum(top_m event_score touching node)
confirmed_mass = sum(top_m confirmed_event_score touching node)
node_pool_score = candidate_mass + 0.5 * confirmed_mass
```

The first version keeps chain and repeat features as explanations, not score
terms:

```text
chain_diversity_pool
repeated_consistency
distinct_action_family_count
distinct_peer_kind_count
distinct_relation_count
```

The final stream-end report is:

```text
final_node_pool_alerts.raw.csv
```

It contains all candidate-pool nodes sorted by `node_pool_score`.

## Cache

Train and validation artifacts can be cached so experiments can rerun only the
test stream.

Cache includes:

```text
semantic NLL counts/vocab
SSPM C1/C2/bias
sorted validation semantic/residual/event scores
```

It excludes all test information.

Changing expected event budget, max test events, output tag, node-pool
checkpointing, or confirmed weight does not invalidate the model cache.

## Leakage Boundary

The method never uses test labels, attack windows, ground-truth malicious nodes,
future events, test rankings, or test score distributions for model training,
thresholding, filtering, or score computation.

Labels are attached only after streaming inference completes.

