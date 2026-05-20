# Causal Semantics Slim Validation Plan

## Purpose

Validate that the slim mainline is:

```text
streaming
leakage-free
reproducible
faster and lower-memory than the old mainline
not catastrophically worse than the current online baseline
```

## Baseline

Compare 1.2M slim runs against:

```text
CLEARSCOPE_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M
CADETS_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M
THEIA_E3_CAUSAL_SEMANTICS_BUDGET1000_1P2M
```

Baseline metrics should be read from existing `eval_causal_semantics.json`
files.

## Required Tests

### Unit: TailNormalize

Verify empirical tail normalization:

```text
p = (# validation_scores >= current + 1) / (N_val + 1)
tail = -log(p)
```

Cases:

```text
score below all validation scores
score equal to validation values
score above all validation scores
empty validation scores rejected
```

### Unit: Slim NLL Field Set

Verify the slim NLL model uses exactly:

```text
action_given_src
dst_given_src_action
relation_given_roles
```

and does not produce:

```text
src_given_dst_action
object_given_action
```

### Unit: Network Semantic Mapping

Verify:

```text
127.x.x.x              -> ip_loopback
0.x.x.x                -> ip_zero
10.x.x.x               -> ip_private
192.168.x.x            -> ip_private
172.16.x.x-172.31.x.x  -> ip_private
172.15.x.x             -> ip_public
172.32.x.x             -> ip_public
128.55.12.x            -> ip_internal_env
public IP              -> ip_public
invalid/empty          -> ip_unknown
```

Verify port buckets:

```text
None/""/"NA"/"abc"/0/-1 -> port_0
80                      -> port_system
1024                    -> port_registered
49151                   -> port_registered
49152                   -> port_ephemeral
65535                   -> port_ephemeral
65536                   -> port_invalid
```

Verify residual netflow text:

```text
dst_addr=128.55.12.167, dst_port=80 -> "netflow ip_128_55_12_167"
```

No port or scope token may appear in residual netflow text.

### Unit: SSPM Context

For default `latent_dim=32`:

```text
context_dim = 111
```

Context must include:

```text
global_state
src_state
dst_state
relation one-hot
src type one-hot
dst type one-hot
```

Context must exclude:

```text
dt_global_log
dt_src_log
dt_dst_log
dt_edge_log
edge_rarity
src_rarity
dst_rarity
rel_dst_rarity
```

### Unit: SSPM Update

Verify:

```text
score uses old state
update happens after scoring
self-loop uses normalize(z_t + h_old)
state storage uses compact array slots
```

### Unit: Cache Contract

Verify cache metadata includes:

```text
cache_schema_version
method_version
fingerprint_payload
leakage_contract
```

Loading must reject missing or unsafe leakage flags:

```text
contains_test_scores != false
contains_test_labels != false
contains_test_rankings != false
ground_truth_used != false
```

### Synthetic Smoke

Command:

```bash
python scripts/tflr_light/causal_semantics_slim.py --synthetic_smoke
```

Expected outputs:

```text
online_event_alerts.raw.csv
online_event_alerts.csv
online_confirmed_event_alerts.raw.csv
online_confirmed_event_alerts.csv
node_pool_checkpoints.raw.csv
node_pool_checkpoints.csv
final_node_pool_alerts.raw.csv
final_node_pool_alerts.csv
eval_causal_semantics_slim.json
eval_causal_semantics.json
```

JSON must contain:

```text
labels_attached_after_streaming = true
raw_outputs_are_label_free = true
ground_truth_used_only_for_evaluation = true
method_name = causal_semantics_slim
residual_method = sspm
```

Raw CSVs must not contain label columns.

### Bounded DB Smoke

If DB is available:

```bash
PYTHON_BIN=/home/zhanzhongwei/.conda/envs/clad/bin/python \
CLAD_DB_HOST=localhost \
CLAD_DB_USER=postgres \
CLAD_DB_PASSWORD=... \
CLAD_DB_PORT=5433 \
SMOKE_MODE=db \
DATASETS=CLEARSCOPE_E3 \
MAX_TRAIN_EVENTS=1000 \
MAX_REF_EVENTS=1000 \
MAX_TEST_EVENTS=1000 \
PRECOMPUTE_CACHE_MODE=off \
bash scripts/run/run_causal_semantics_slim_smoke.sh
```

If DB connection fails, record the exact error and do not claim DB smoke passed.

## 1.2M E3 Validation

Runner:

```bash
bash scripts/run/run_causal_semantics_slim_e3_1p2m.sh
```

Datasets:

```text
CLEARSCOPE_E3
CADETS_E3
THEIA_E3
```

Default expected budget:

```text
expected_event_alert_budget = 1000
expected_alert_horizon_events = 1200000
```

Acceptance gate:

```text
event TP >= 80% baseline
event FP <= 120% baseline
```

Report:

```text
event alerts
event TP
event FP
event precision
confirmed event alerts
confirmed event TP
confirmed event FP
confirmed event precision
final node-pool nodes
node-pool TP
node-pool FP
peak RSS MB
throughput events/sec
state slots
state array MB
cache hit/miss
```

## Cache Validation

Run one dataset twice:

First run:

```text
--precompute_cache_mode auto
```

Expected:

```text
cache_miss = true
train and validation executed
cache written
```

Second run:

```text
--precompute_cache_mode read
```

Expected:

```text
cache_hit = true
train and validation skipped
test stream executed
same validation threshold for same budget
```

Change only:

```text
expected_event_alert_budget
max_test_events
out_tag
confirmed_weight
top_m
```

Expected:

```text
same model cache fingerprint
threshold recomputed from cached validation arrays when budget changes
```

## Full E3 Validation

Run only after 1.2M results pass the initial gate or the user explicitly accepts
a performance tradeoff for memory/throughput.

Runner:

```bash
bash scripts/run/run_causal_semantics_slim_e3_full.sh
```

Full validation must report the same metrics as 1.2M and include cache status.

## Review Checklist

Before claiming completion:

```text
No raw CSV contains labels.
Evaluation labels are attached only after streaming.
No test scores are cached.
No test labels are cached.
No old forensic ranking file is emitted.
No score trace file is emitted by the main runner.
SSPM context excludes time and rarity features.
Network NLL/residual split matches the requirements.
Runner scripts call causal_semantics_slim.py.
```
