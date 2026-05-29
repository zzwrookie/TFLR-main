# Phase3E 需求文档：

## 0. 本轮目标

本轮目标是重构当前 SSPM 的语义目标与训练数据组织方式，降低训练内存和训练时间，同时保留现有在线状态建模、OFSM 状态合并、checkpoint fanout 和部署 RSS 统计。

核心要求：

```text
1. 不再以 event-level residual embedding 作为主缓存对象；
2. 改为 node semantic embedding + action semantic embedding；
3. event 只保存 compact index，不保存 event embedding；
4. 每条 event 的 target z_t 由 src node embedding、dst node embedding、action embedding 临时组合得到；
5. action_id 保存的是 action embedding table 的索引，不是 one-hot，也不是 embedding 本身；
6. event_id 保留，并且与 PostgreSQL 中按 timestamp 排序后的事件顺序对应；
7. E2/E4/E5 允许使用 PyTorch/GPU 训练 W1/W2/b；
8. 推理部署仍然使用 NumPy/CPU，不依赖 PyTorch；
9. 仍然只训练 4 个 base checkpoint；
10. 13 组 OFSM 消融全部 load checkpoint 推理，不重复训练；
11. deploy RSS 只统计 load_and_infer + deploy_light + CPU 推理阶段；
12. 不使用 label 参与训练、阈值、merge 或状态更新。
```

本轮不做：

```text
1. 不做时间窗图；
2. 不做连续边融合；
3. 不改变 event-level TP/FP 评估口径；
4. 不训练 S4D 参数；
5. 不把 action 表示为 one-hot target；
6. 不保存千万级 event embedding；
7. 不把训练 RSS 或预处理 RSS 当成部署 RSS。
```

---

## 1. Target Mode

新增主线 target mode：

```text
SSPM_TARGET_MODE=node_action_semantic_mean
```

保留旧模式：

```text
SSPM_TARGET_MODE=event_residual
```

旧模式只用于兼容和 smoke，不作为本轮 full 主线。

在 `node_action_semantic_mean` 下，每条事件的 target 为：

```text
e_src    = node_embeddings[src_node_idx]
e_dst    = node_embeddings[dst_node_idx]
e_action = action_embeddings[action_id]

z_t = (e_src + e_dst + e_action) / 3
```

说明：

```text
1. z_t 是临时计算结果；
2. 不保存 event-level z_t；
3. 用完立即释放；
4. node/action embedding table 可以常驻内存；
5. action 仍然可以作为 context 中的 action_onehot 保留，用于模型感知事件类型；
6. action_onehot 只属于 context，不属于 target embedding 的存储方式。
```

---

## 2. Node Embedding Table

### 2.1 配置

新增：

```text
NODE_EMBEDDING_MODE=word2vec_label
NODE_EMBEDDING_DIM=64
NODE_EMBEDDING_CACHE_DIR=outputs/cache/node_embeddings/{DATASET}_latent64/
```

输出：

```text
node_word2vec.model
node_embeddings.npy
node_id_to_idx.pkl
node_embedding_meta.json
```

### 2.2 Word2Vec 训练语料

Word2Vec 只使用 train split 中出现的 node label tokens 训练。

node 类型包括：

```text
subject/process
file
netflow
unknown
```

node label tokenization 需要覆盖：

```text
process path / command
file path
netflow ip / port / protocol
已有 row_fields 能稳定提供的 node semantic tokens
```

禁止：

```text
1. 使用 validation/test 事件训练 Word2Vec；
2. 使用 attack label；
3. 使用 test label；
4. 根据标签修改 tokenization 或 embedding。
```

### 2.3 为所有 split 节点生成 node embedding

虽然 Word2Vec 只用 train split 训练，但 node embedding table 需要覆盖 train / validation / test 中出现的所有节点。

实现方式：

```text
1. 遍历 indexid2msg 或当前项目等价的 node_id -> node label/message 映射；
2. 对 train/validation/test 中出现的所有 node label tokenize；
3. 使用 train Word2Vec 对每个 node label 生成 embedding；
4. 不更新 Word2Vec 参数；
5. 保存到 node_embeddings.npy；
6. 保存 node_id_to_idx.pkl。
```

### 2.4 validation/test 新节点处理

validation/test 中出现 train 未见过的新 node id 是允许的。

处理规则：

```text
1. 新 node id 仍然分配 node_idx；
2. 使用该 node 的 label/message tokenize；
3. 对每个 token：
   - 如果 token 在 train Word2Vec vocab 中，使用对应 token embedding；
   - 如果 token 不在 vocab 中，使用 zero vector；
4. 对 token vectors 做现有逻辑的加权平均 / 平均 / 归一化；
5. 如果所有 token 都 OOV，则 node embedding 基本为 zero vector；
6. 记录 oov_token_count、zero_node_count、fallback_count。
```

要求：

```text
1. 不因为 validation/test 新 node id 而 fail；
2. 不更新 Word2Vec；
3. 不使用 label；
4. node_embedding_meta.json 记录 OOV 和 fallback 统计。
```

---

## 3. Action Embedding Table

### 3.1 action_id 的定义

`action_id:int16` 记录的是 action 在 action embedding table 中的索引。

它不是：

```text
1. 不是 action embedding 本身；
2. 不是 Word2Vec 向量；
3. 不是 one-hot；
4. 不是字符串。
```

它是：

```text
action_id -> action_embeddings[action_id]
```

### 3.2 配置

新增：

```text
ACTION_EMBEDDING_MODE=word2vec_action_label
ACTION_EMBEDDING_DIM=64
ACTION_EMBEDDING_CACHE_DIR=outputs/cache/action_embeddings/{DATASET}_latent64/
```

输出：

```text
action_embeddings.npy
action_id_to_name.json
action_embedding_meta.json
```

### 3.3 10 类 action

必须覆盖 ORTHRUS10 raw action：

```text
EVENT_OPEN
EVENT_READ
EVENT_WRITE
EVENT_EXECUTE
EVENT_CONNECT
EVENT_SENDTO
EVENT_RECVFROM
EVENT_SENDMSG
EVENT_RECVMSG
EVENT_CLONE
```

### 3.4 action embedding 构建

action embedding 使用与 node embedding 相同的 train Word2Vec 模型生成。

流程：

```text
1. 将 action name tokenize；
2. 用 train Word2Vec 编码 action token；
3. OOV token 使用 zero vector；
4. 对 token vectors 做平均 / 加权平均 / 归一化；
5. 得到 action_embeddings[action_id]；
6. 保存 action_embeddings.npy。
```

要求：

```text
1. action_embeddings shape = [10, 64]；
2. action_id_to_name.json 固定记录 action_id 与 action name；
3. action_embedding_meta.json 记录 fingerprint；
4. fingerprint 必须与 node Word2Vec 对齐；
5. action_id 在 event_index 中只保存索引。
```

---

## 4. Compact Event Index Cache

### 4.1 配置

新增：

```text
EVENT_INDEX_CACHE_MODE=auto
EVENT_INDEX_CACHE_DIR=outputs/cache/event_indices/{DATASET}/
EVENT_INDEX_DEBUG_FIELDS=false
```

输出：

```text
event_index_train.memmap
event_index_validation.memmap
event_index_test.memmap
event_index_meta.json
```

### 4.2 每条 event 默认保存字段

每条 event index 必须保存：

```text
event_id:int64
src_node_idx:int32
dst_node_idx:int32
action_id:int16
src_type_id:int8
dst_type_id:int8
```

说明：

```text
1. event_id 必须保留；
2. event_id 对应 PostgreSQL 中的事件 id；
3. event_index 的行顺序必须与 PostgreSQL 按 timestamp/order 稳定排序后的事件顺序一致；
4. 状态更新顺序以 event_index row order 为准；
5. event_id 用于结果回溯、告警定位和与 psql 原始事件对齐。
```

### 4.3 默认不保存字段

默认不保存：

```text
timestamp_rec
operation string
raw row
raw text
tokens
event embedding
context vector X
target vector Y
```

### 4.4 timestamp/order 的处理

不需要在每条 event index 中显式保存 timestamp/order。

原因：

```text
1. 事件顺序由 event_index row order 表达；
2. event_index 构建时已经按 PostgreSQL 的稳定时间顺序写入；
3. 训练/推理只需要顺序读取 memmap；
4. timestamp/order 可以写入 meta，不必逐行保存。
```

meta 必须记录：

```text
row_order_is_stream_order=true
order_by=<实际 SQL 排序字段，例如 timestamp_rec,id>
event_id_source=<psql event id 字段>
split=train/validation/test
num_events
```

可选 debug：

```text
timestamp_rec
event_uuid
```

但默认关闭：

```text
EVENT_INDEX_DEBUG_FIELDS=false
```

### 4.5 禁止保存

event index 中禁止保存：

```text
1. event-level embedding；
2. full residual tokens；
3. raw dict rows；
4. X_context；
5. Y_target；
6. label。
```

---

## 5. SSPM Context 与 Target

### 5.1 Context 保持当前 SSPM 结构

SSPM context 仍然使用动态状态：

```text
context = [h_src, h_dst, src_type, dst_type, action_onehot]
```

其中：

```text
h_src/h_dst 来自当前 state memory；
src_type/dst_type 来自 event_index；
action_onehot 由 action_id 临时转成 one-hot；
```

### 5.2 Target 使用 node/action semantic mean

target 为：

```text
z_t = (node_embeddings[src_node_idx]
     + node_embeddings[dst_node_idx]
     + action_embeddings[action_id]) / 3
```

### 5.3 状态更新顺序

必须保持：

```text
context-before-update
```

即：

```text
1. 按 event_index row order 读取事件；
2. 根据 src_node_idx / dst_node_idx 读取旧状态 h_src_old / h_dst_old；
3. 构造 context x_t；
4. 根据 node/action embedding 构造 z_t；
5. 使用 x_t,z_t 训练或打分；
6. 再用 z_t 更新 src/dst state memory；
7. 继续下一条事件。
```

禁止：

```text
先用当前 z_t 更新状态，再构造当前事件的 context。
```

---

## 6. Feature Memmap 与训练

### 6.1 E2/E4/E5 使用 PyTorch 训练

新增：

```text
SSPM_TRAIN_BACKEND=torch
SSPM_INFER_BACKEND=numpy
```

要求：

```text
1. PyTorch 只用于训练 W1/W2/b；
2. 训练完成后导出 NumPy checkpoint；
3. CPU/NumPy 推理不依赖 PyTorch；
4. 不训练 S4D 参数；
5. 不改变 OFSM merge 逻辑。
```

### 6.2 Feature Memmap

对 E2/E4/E5，可以构建：

```text
X_context.memmap
```

`X_context` 保存：

```text
[num_events, context_dim] float32
```

默认不保存：

```text
Y_target.memmap
```

原因：

```text
Y_batch 可以通过 event_index + node_embeddings + action_embeddings 即时生成。
```

训练时：

```text
X_batch = X_context[start:end]
event_batch = event_index[start:end]

e_src = node_embeddings[event_batch.src_node_idx]
e_dst = node_embeddings[event_batch.dst_node_idx]
e_action = action_embeddings[event_batch.action_id]

Y_batch = (e_src + e_dst + e_action) / 3

torch train_step(X_batch, Y_batch)
```

### 6.3 X_context 构建流程

构建 X_context 时必须：

```text
1. 顺序读取 event_index；
2. 读取 h_src_old / h_dst_old；
3. 构造 context x_t；
4. 写入 X_context.memmap 当前行；
5. 构造 z_t；
6. 用 z_t 更新 state memory；
7. 继续下一条。
```

禁止：

```text
1. 保存 contexts list；
2. 保存 targets list；
3. 保存 train rows；
4. 保存 event embedding；
5. 保存 label。
```

### 6.4 E2/E5 cache 复用

如果 E2 和 E5 的训练阶段 state_model、context_mode、state_dim、target_mode 等 fingerprint 完全一致，则允许复用同一个 X_context.memmap。

要求：

```text
1. fingerprint 完全一致才允许复用；
2. 不一致必须 fail-fast 或重新构建；
3. meta 中记录复用关系。
```

### 6.5 E4 独立 X_context

E4 使用 `s4d_complex_node`，其 state trajectory 与 E2/E5 不同，必须使用独立 X_context memmap。

---

## 7. E3 训练

E3 使用：

```text
sspm_state_model=real_diag_learnable
real_diag_train_gamma=true
```

E3 不强制使用 X_context memmap。

原因：

```text
1. E3 gamma/theta 会改变状态轨迹；
2. X_context 不是固定的；
3. 预先缓存 X_context 不严格。
```

E3 继续使用 streaming gamma train path：

```text
1. 不保存全量 X_train/Y_train；
2. 不保存 train_items/train_sentences；
3. 每条事件临时计算 z_t；
4. target z_t 使用 node_action_semantic_mean；
5. 训练 W1/W2/b + theta/gamma；
6. 保存 E3_BASE_FULL checkpoint；
7. 支持 load_and_infer。
```

---

## 8. PyTorch / GPU 环境检查与安装

Codex 必须先检查 clad 环境：

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python - <<'PY'
try:
    import torch
    print("torch_version", torch.__version__)
    print("cuda_available", torch.cuda.is_available())
    print("cuda_version", torch.version.cuda)
    print("device_count", torch.cuda.device_count())
    if torch.cuda.is_available():
        print("device_name", torch.cuda.get_device_name(0))
except Exception as e:
    print("TORCH_CHECK_FAILED", repr(e))
    raise SystemExit(1)
PY
```

同时检查：

```bash
nvidia-smi
```

如果 torch 不存在或 `torch.cuda.is_available()` 为 false，Codex 需要：

```text
1. 不要直接破坏 clad 环境；
2. 先记录 conda list / pip list 中 torch 相关包；
3. 根据 nvidia-smi / CUDA 情况选择 GPU 可用 PyTorch；
4. 给出安装命令；
5. 安装后重新执行 torch cuda smoke；
6. 如果 GPU 仍不可用，明确记录原因；
7. 如果无法安全安装，停止并汇报，不继续 full run。
```

安装方式由 Codex 根据当前驱动/CUDA 判断，不得硬编码不匹配版本。

验证通过标准：

```text
import torch 成功
torch.cuda.is_available() == true
CUDA 小矩阵乘法成功
```

smoke：

```bash
/home/zhanzhongwei/.conda/envs/clad/bin/python - <<'PY'
import torch
assert torch.cuda.is_available()
x = torch.randn(1024, 146, device="cuda")
w = torch.randn(146, 32, device="cuda")
y = x @ w
torch.cuda.synchronize()
print("cuda_matmul_ok", y.shape)
PY
```

如果没有 GPU，则允许：

```text
SSPM_TRAIN_BACKEND=torch_cpu
```

但最终回复必须说明原因。

---

## 9. Checkpoint Fanout

仍然只训练 4 个 base checkpoint：

```text
E2_BASE_FULL
E3_BASE_FULL
E4_BASE_FULL
E5_BASE_FULL
```

13 组 OFSM 消融全部：

```text
SSPM_TRAIN_MODE=load_and_infer
```

不得重复训练。

checkpoint 必须记录：

```text
target_mode=node_action_semantic_mean
node_embedding_fingerprint
action_embedding_fingerprint
event_index_fingerprint
train_backend=torch 或 torch_cpu
infer_backend=numpy
context_dim
target_dim
state_dim
rank
state_model
```

checkpoint 不保存：

```text
train node state memory
probationary memory
OFSM clusters
node pool
rows/tokens
X_context
event_index
node_embeddings
action_embeddings
```

---

## 10. Validation/Test

validation/test 使用：

```text
event_index_validation.memmap
event_index_test.memmap
node_embeddings.npy
action_embeddings.npy
```

每组 OFSM inference 重新 validation：

```text
event_threshold = validation_max
```

E5 特殊要求：

```text
1. E5 calibration stats 从 checkpoint 加载；
2. E5 q_t threshold 从 checkpoint 加载；
3. 不重新拟合 calibration/q_t；
4. event threshold 仍按当前 OFSM 配置重新计算。
```

validation/test 禁止：

```text
1. 全量缓存 rows；
2. 全量缓存 event embedding；
3. 全量缓存 X/Y；
4. 使用 label 调 threshold。
```

---

## 11. Deploy RSS

deploy RSS 只统计：

```text
load_and_infer + deploy_light + CPU/NumPy test inference
```

计入 deploy RSS：

```text
model checkpoint
node_embeddings
action_embeddings
event_index memmap mapping / 当前 batch
state memory
OFSM metadata
node pool
轻量 alert writer
```

不计入官方 deploy RSS：

```text
node embedding 构建
action embedding 构建
event index 构建
X_context memmap 构建
PyTorch training
DB full fetch buffer
raw CSV analysis
offline FP/TP analysis
```

输出字段：

```text
deploy_rss_valid
deploy_infer_rss_peak_mb
deploy_infer_rss_final_mb
deploy_infer_events_per_sec
```

---

## 12. 13 组 Full 消融

```text
E2_NONE
E2_OFSM_TIME_DOMAIN_T098
E2_OFSM_RANDOM

E2_OFSM_FOURIER_T085
E2_OFSM_FOURIER_T090
E2_OFSM_FOURIER_T095
E2_OFSM_FOURIER_T098

E3_NONE
E3_OFSM_FOURIER_T098

E4_NONE
E4_OFSM_FOURIER_T098

E5_NONE
E5_OFSM_FOURIER_T098
```

OFSM 参数：

```text
online_fourier thresholds = 0.85 / 0.90 / 0.95 / 0.98
online_time_domain threshold = 0.98
random prob = 0.02
state_merge_scope = same_type
```

---

## 13. 输出汇总

必须生成：

```text
ofsm_ablation_e2_comparison.csv
ofsm_model_ablation_comparison.csv
ofsm_threshold_e2_comparison.csv
```

字段至少包括：

```text
run_name
target_mode
train_backend
infer_backend
state_model
state_merge_mode
state_merge_threshold

event_alert_count
event_tp
event_fp
event_precision
event_recall

deploy_rss_valid
deploy_infer_rss_peak_mb
deploy_infer_rss_final_mb
deploy_infer_events_per_sec

logical_node_count
num_physical_states
num_clusters
num_clustered_nodes
compression_ratio
estimated_state_mb_saved

checkpoint_path
node_embedding_path
action_embedding_path
event_index_path
skip_train
```

---

## 14. Runner

新增或修改：

```text
scripts/run/run_cadets_e3_phase3e_node_action_semantic_full.sh
```

支持：

```text
STAGE=precompute
STAGE=train_base
STAGE=infer_ablation
STAGE=all
```

其中：

```text
precompute:
    build node_embeddings
    build action_embeddings
    build event_index
    build X_context memmap for E2/E4/E5 as needed

train_base:
    train E2/E3/E4/E5 base checkpoints

infer_ablation:
    run 13 load_and_infer OFSM experiments

all:
    precompute + train_base + infer_ablation
```

---

## 15. 验证要求

必须新增或通过测试：

```text
1. node label tokenize 稳定；
2. node embedding table 保存/加载正确；
3. validation/test 新 node id 可生成 embedding；
4. OOV token 使用 zero vector；
5. all-OOV node embedding 允许为 zero；
6. action_id 是 action embedding table 索引；
7. action embedding table 单独保存；
8. z_t = mean(src,dst,action) 数值正确；
9. event_index 保存 event_id；
10. event_index 不保存 timestamp/order/raw/event embedding；
11. event_index row order 保持 stream order；
12. PyTorch 训练 W1/W2/b 后可导出 NumPy checkpoint；
13. NumPy inference 与 PyTorch 导出权重一致；
14. checkpoint fingerprint mismatch fail-fast；
15. 13 组 inference skip_train=true；
16. deploy RSS 只统计 CPU/NumPy load_and_infer test。
```

---

## 16. 启动策略

实现后先完成：

```text
compileall
unit tests
synthetic node_action_semantic smoke
torch cuda smoke
checkpoint export/import smoke
comparison script smoke
pack/preflight dry-run
```

全部通过后允许 nohup 启动 full run。

启动命令：

```bash
mkdir -p outputs/results/nohup_logs

nohup bash -c '
  export STAGE=all
  export RUN_ONLY=ALL
  export SSPM_TARGET_MODE=node_action_semantic_mean
  export SSPM_TRAIN_BACKEND=torch
  export SSPM_INFER_BACKEND=numpy
  export RSS_PROFILE_MODE=deploy_light
  bash scripts/run/run_cadets_e3_phase3e_node_action_semantic_full.sh
' > outputs/results/nohup_logs/cadets_e3_phase3e_node_action_semantic_full_$(date +%Y%m%d_%H%M%S).log 2>&1 &

echo $! > outputs/results/nohup_logs/cadets_e3_phase3e_node_action_semantic_full.pid
```

---

## 17. 最终回复要求

完成后必须回复：

```text
1. 是否检查 clad PyTorch/GPU；
2. torch version / cuda_available / device_name；
3. 如安装了 torch，安装命令和结果；
4. node_embeddings 路径和大小；
5. action_embeddings 路径和大小；
6. event_index 路径和大小；
7. event_index 是否保存 event_id；
8. event_index 是否默认不保存 timestamp/order；
9. X_context memmap 路径和大小；
10. 4 个 base checkpoint 路径；
11. 13 组 inference 输出路径；
12. deploy RSS 指标；
13. OFSM compression 指标；
14. 三个 comparison CSV 路径；
15. nohup PID 和日志路径；
16. 未完成项和原因。
```