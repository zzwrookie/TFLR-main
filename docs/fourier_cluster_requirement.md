# Phase 3A 需求文档

## 0. 文档目标

本需求文档用于指导 Codex 在当前 SSPM / S4D-Node 流式主机日志异常检测系统中，新增一个独立验证模块：

```text
Online Fourier State Merging, OFSM
```

本模块目标是验证：

```text
基于 Fourier 低频特征的在线状态合并，是否能够显著降低状态表 RSS，同时尽量保持 residual-based 在线告警能力。
```

本模块必须默认关闭，不改变当前已稳定的 E2/E3/E4/E5 主线行为。

---

## 1. 核心设计原则

当前需求不是周期性全量压缩，也不是每隔 N 条事件重新聚类全部状态表。

本轮 OFSM 的核心原则是：

```text
只对当前被事件更新的节点做在线重新匹配。
```

每条事件最多涉及两个节点：

```text
info_src
info_dst
```

只有当前被更新的节点需要执行：

```text
copy-on-write 剥离
    -> 状态更新
    -> Fourier signature 重算
    -> 与已有同类型 cluster 匹配
    -> 合并或独立保存
```

禁止：

```text
1. 每条事件全量重算所有节点 FFT；
2. 每条事件全量重新聚类所有节点；
3. 跨 node_type 合并；
4. 改变当前默认 E2/E3/E4/E5 行为。
```

---

## 2. 新增模块

新增文件：

```text
tflr_light/sspm_online_state_merging.py
```

建议核心类：

```python
class OnlineStateMerger:
    def read_state(self, node_id, node_type, raw_state_getter): ...
    def before_update(self, node_id, node_type): ...
    def after_update(self, node_id, node_type, new_state): ...
    def maybe_merge(self, node_id, node_type, new_state): ...
    def get_stats(self): ...
```

集成位置：

```text
tflr_light/lowrank_slim.py
tflr_light/sspm_state_memory.py
tflr_light/sspm_profiling.py
scripts/tflr_light/causal_semantics_slim.py
```

要求：

```text
1. 不重写 SSPMLowRankModel；
2. OFSM 作为 state read/update 外层可选模块；
3. 默认关闭时，行为必须与当前代码一致；
4. 与现有 probationary_lru 状态表兼容；
5. 不修改 residual scoring / q_t / calibration 主逻辑。
```

---

## 3. 默认配置与固定参数

### 3.1 默认关闭

```text
SSPM_STATE_MERGE_MODE=none
```

### 3.2 开启 OFSM 的默认实验配置

本轮明确固定如下参数，不允许 Codex 自行选择：

```text
SSPM_STATE_MERGE_MODE=online_fourier
SSPM_STATE_MERGE_SCOPE=same_type
SSPM_STATE_MERGE_THRESHOLD=0.98
SSPM_STATE_MERGE_TRUNC_RATIO=0.50
SSPM_STATE_MERGE_USE_RFFT=1
SSPM_STATE_MERGE_USE_REAL_ONLY=1
SSPM_STATE_MERGE_CENTER_STATE=0
SSPM_STATE_MERGE_NORMALIZE=l2
SSPM_STATE_MERGE_EPS=1e-8
SSPM_STATE_MERGE_MIN_CLUSTER_SIZE=2
SSPM_STATE_MERGE_COPY_ON_WRITE=1
```

其中核心参数为：

```text
q = 0.98
tau = 0.50
```

对于 64 维状态向量：

```text
state_dim = 64
rfft_bins = 33
tau = 0.50
low_bins = ceil(0.50 * 33) = 17
```

### 3.3 后续消融参数

第一版默认只跑：

```text
q=0.98, tau=0.50
```

后续可选消融，不在本轮默认中强制执行：

```text
tau = 0.25, 0.50, 0.75
q   = 0.95, 0.98, 0.99
```

对应 64 维状态的 low_bins：

```text
tau=0.25 -> low_bins=9
tau=0.50 -> low_bins=17
tau=0.75 -> low_bins=25
```

---

## 4. 节点类型合并边界

合并必须限制在相同 node_type 内：

```text
process  只和 process 合并；
file     只和 file 合并；
netflow  只和 netflow 合并；
unknown  只和 unknown 合并。
```

禁止跨类型合并。

原因：

```text
process / file / netflow / unknown 的状态语义不同，跨类型共享 centroid 会破坏解释性和告警稳定性。
```

---

## 5. Fourier signature 计算

第一版使用 `np.fft.rfft` 计算低频 signature。

### 5.1 signature 公式

```math
sig_v = normalize(Trunc_\tau(Re(RFFT(h_v))))
```

其中：

```text
h_v:
    节点当前 64 维状态向量。

RFFT(h_v):
    对 real state 做快速傅里叶变换，长度为 33。

Re:
    取实部。

Trunc_tau:
    保留前 low_bins 个低频 bin。

normalize:
    L2 归一化，用于 cosine similarity。
```

### 5.2 固定实现

```python
spec = np.fft.rfft(h_v)              # len(spec)=33
low_bins = 17                        # tau=0.50
sig = np.real(spec[:low_bins])
sig = sig / (np.linalg.norm(sig) + 1e-8)
```

### 5.3 合并相似度

```math
sim(i,j) = cos(sig_i, sig_j)
```

如果：

```math
sim(i,j) >= 0.98
```

则允许合并。

注意：

```text
signature 只用于判断是否合并；
后续状态读取与预测使用原始状态 centroid。
```

---

## 6. Cluster centroid 定义

cluster centroid 必须由成员原始状态向量求平均得到：

```math
centroid_c = \frac{1}{|C|}\sum_{v\in C} h_v
```

禁止用 signature 均值作为状态 centroid。

需要维护：

```text
cluster_id
cluster_type
centroid_state
centroid_signature
member_count
member_node_ids 或 node_id -> cluster_id 映射
last_update_event_idx
```

第一版允许用 Python dict 实现，先验证功能；后续如果 RSS 仍高，再考虑紧凑数组。

---

## 7. 在线处理流程

对每条事件：

```text
event_t: info_src -> info_dst
```

开启 OFSM 后流程为：

```text
Step 1：读取状态
    如果 node_id 属于 cluster，则读取 cluster centroid；
    如果 node_id 不属于 cluster，则读取自身独立状态。

Step 2：score-before-update
    使用读取到的状态构造 context；
    预测 z_hat；
    计算 residual_score / residual_tail / event_score；
    若 event_score >= threshold，则写入 online_event_alerts.csv。

Step 3：状态更新
    对 info_src / info_dst 执行原有 StateStep。

Step 4：copy-on-write 剥离
    如果被更新节点原本属于某个 cluster：
        先从 cluster 中剥离该 node；
        以 cluster centroid 作为该节点更新前状态；
        更新得到该节点的新状态 h_new；
        不允许直接原地更新整个 cluster centroid。

Step 5：重新计算 signature
    对 h_new 计算 Fourier low-frequency signature。

Step 6：在线重新匹配
    只在同 node_type 的已有 cluster / singleton 中查找最相似对象；
    如果 max similarity >= 0.98，则合并到该 cluster；
    如果没有满足阈值的相似 cluster，则该节点作为 singleton 独立保存。

Step 7：更新 cluster centroid
    如果合并成功，则根据成员原始状态均值更新 centroid。
```

---

## 8. copy-on-write 规则

copy-on-write 是本模块必须实现的关键机制。

假设：

```text
cluster_c = {node_a, node_b, node_c}
centroid_c = mean(h_a, h_b, h_c)
```

当 `node_a` 参与事件并需要更新状态时：

```text
1. 不直接更新 centroid_c；
2. 先把 node_a 从 cluster_c 剥离；
3. node_a 的旧状态用 centroid_c 近似；
4. 执行 StateStep 得到 h_a_new；
5. 用 h_a_new 重新计算 Fourier signature；
6. 如果与某个同类型 cluster 相似度 >= 0.98，则合并；
7. 如果没有相似 cluster，则 node_a 独立保存。
```

目的：

```text
避免单个节点的异常更新污染整个 cluster。
```

---

## 9. 匹配复杂度控制

每条事件只处理被更新节点：

```text
info_src
info_dst
```

禁止全量逐事件聚类。

推荐第一版实现：

```text
1. 为每个 node_type 维护 cluster index；
2. 被更新节点只和同类型 cluster centroid signature 比较；
3. 第一版允许线性扫描同类型 clusters；
4. 不实现 ANN / FAISS / HNSW；
5. 不做 GPU FFT 优化。
```

---

## 10. Baseline 模式

为验证 Fourier 是否真正有效，必须支持：

```text
SSPM_STATE_MERGE_MODE=none
    不合并，当前主线 baseline。

SSPM_STATE_MERGE_MODE=online_fourier
    使用 Fourier low-frequency signature 合并。

SSPM_STATE_MERGE_MODE=online_time_domain
    直接使用原始 h_v cosine similarity 合并，作为 time-domain baseline。

SSPM_STATE_MERGE_MODE=random
    随机合并到同类型 cluster，控制 cluster 数量接近 online_fourier，作为 random baseline。
```

默认仍为：

```text
none
```

---

## 11. 告警阈值

本模块验证阶段建议使用：

```text
threshold = max(validation residual scores)
```

原因：

```text
1. 最保守；
2. validation 上近似零 FP；
3. 便于观察压缩后是否还能发现明显异常；
4. 不使用 test label；
5. 不使用 attack window；
6. 不使用 test score ranking。
```

后续可做 threshold 消融：

```text
max
q99.9
q99
```

但第一版固定使用 validation max。

---

## 12. 事件告警评价口径

主输出：

```text
online_event_alerts.csv
```

事件级 TP / FP 定义：

```text
TP:
    被告警事件是 malicious event；
    或被告警事件是 suspicious event；
    即 src/dst 至少一个节点是 malicious 或 suspicious，也算正确事件告警。

FP:
    被告警事件是 pure benign event；
    即 src 和 dst 都是 benign，事件本身也不是 suspicious/malicious。
```

输出事件级指标：

```text
event_tp
event_fp
event_precision
event_recall
event_alert_count
```

---

## 13. Node alert pool 评价口径

需要输出两种 node alert pool：

```text
online_node_alerts_strict.csv
online_node_alerts_relaxed.csv
```

### 13.1 strict node pool

```text
TP:
    被告警节点本身是 malicious。

FP:
    被告警节点不是 malicious。
```

注意：

```text
suspicious 节点在 strict 中不算 TP。
```

### 13.2 relaxed node pool

```text
TP:
    被告警节点是 malicious 或 suspicious。

Ignore:
    在 malicious/suspicious 事件中被牵连到的 benign 节点不计 FP。

FP:
    纯良性事件中出现的 benign 节点被告警。
```

要求同时输出 strict 与 relaxed 指标。

---

## 14. FP / TP 特征分析模块

为分析误报事件与强攻击事件差异，需要新增 alert feature analysis 输出。

### 14.1 事件分组

```text
TP_both_malicious:
    src 和 dst 都是 malicious 的告警事件。

TP_any_malicious:
    src 或 dst 至少一个是 malicious 的告警事件。

TP_suspicious:
    src 或 dst 至少一个是 suspicious，且没有 malicious 的告警事件。

FP_pure_benign:
    src 和 dst 都是 benign，且事件本身不是 suspicious/malicious 的告警事件。
```

重点比较：

```text
FP_pure_benign vs TP_both_malicious
```

### 14.2 alert_feature_dump.csv

新增输出：

```text
alert_feature_dump.csv
```

字段至少包含：

```text
event_idx
alert_group
raw_action
action_family
src_type
dst_type
src_label
dst_label
event_label

event_score
residual_score
residual_tail
threshold
score_margin

src_state_norm
dst_state_norm
src_event_count
dst_event_count
src_as_src_count
dst_as_dst_count

src_cluster_id
dst_cluster_id
src_cluster_size
dst_cluster_size
src_merge_similarity
dst_merge_similarity
src_is_clustered
dst_is_clustered
src_copy_on_write
dst_copy_on_write

has_tmp
has_so
has_private_ip
has_public_ip
has_loopback_ip
port_bucket

residual_l2
residual_cos
top_residual_dim_1
top_residual_dim_2
top_residual_dim_3
```

其中：

```text
score_margin = event_score - threshold
```

### 14.3 fp_tp_categorical_lift.csv

新增输出：

```text
fp_tp_categorical_lift.csv
```

比较 FP 与 TP_both_malicious 在类别特征上的差异。

至少统计：

```text
raw_action
action_family
src_type
dst_type
src_type -> dst_type
has_tmp
has_so
has_private_ip
has_public_ip
has_loopback_ip
port_bucket
```

计算：

```math
lift(feature)=\frac{P(feature|FP\_pure\_benign)}
{P(feature|TP\_both\_malicious)+\epsilon}
```

### 14.4 fp_tp_numeric_summary.csv

新增输出：

```text
fp_tp_numeric_summary.csv
```

比较 FP 与 TP_both_malicious 在数值特征上的差异。

至少统计：

```text
event_score
score_margin
residual_score
residual_l2
residual_cos
src_state_norm
dst_state_norm
src_cluster_size
dst_cluster_size
src_merge_similarity
dst_merge_similarity
```

每个字段输出：

```text
FP mean / p50 / p90 / p99
TP_both_malicious mean / p50 / p90 / p99
difference
ratio
```

### 14.5 ofsm_alert_merge_analysis.csv

新增输出：

```text
ofsm_alert_merge_analysis.csv
```

用于分析 FP/TP 是否与 OFSM cluster 相关。

字段至少包含：

```text
alert_group
src_is_clustered
dst_is_clustered
src_cluster_size
dst_cluster_size
src_merge_similarity
dst_merge_similarity
same_cluster
src_copy_on_write
dst_copy_on_write
event_score
score_margin
```

重点观察：

```text
1. FP_pure_benign 是否更多来自 clustered 节点；
2. 大 cluster 是否更容易产生 FP；
3. TP_both_malicious 是否因合并导致 score_margin 降低；
4. malicious/suspicious 是否与 benign 混入同一 cluster。
```

注意：

```text
这些分析只能在评估阶段使用标签；
不能影响训练、阈值、状态合并和告警。
```

---

## 15. Profiling 输出

新增或扩展：

```text
state_merge_profile.csv
```

字段至少包含：

```text
event_idx
state_merge_mode
merge_threshold
trunc_ratio
num_nodes_total
num_independent_states
num_clusters
num_clustered_nodes
compression_ratio
avg_cluster_size
max_cluster_size
num_copy_on_write
num_remerged
num_became_singleton
rss_mb
events_per_sec
```

同时在 `profiling_sspm.raw.csv` 中增加摘要字段：

```text
state_merge_mode
num_clusters
num_clustered_nodes
compression_ratio
num_copy_on_write
```

---

## 16. 风险诊断输出

新增：

```text
state_merge_diagnostics.csv
```

字段：

```text
event_idx
node_id
node_type
old_cluster_id
new_cluster_id
merge_similarity
action
event_score
node_label_if_available
cluster_size
cluster_label_mix_if_available
```

如果标签不可用，则 label 字段为空。

禁止使用标签参与：

```text
1. 训练；
2. 阈值选择；
3. 状态合并；
4. 在线告警。
```

---

## 17. 无泄漏要求

OFSM 只能使用在线可见信息：

```text
1. 当前节点状态；
2. 当前事件之前已经形成的 cluster；
3. 当前事件产生的状态更新；
4. validation threshold。
```

禁止使用：

```text
test label；
attack window；
未来事件；
full-test ranking；
离线全图结构。
```

标签只能用于评估阶段输出 TP/FP、strict/relaxed、FP/TP 特征分析。

---

## 18. 验证实验

至少运行：

```text
E2 + no_merge
E2 + online_time_domain
E2 + online_fourier
E2 + random
```

如果资源允许，再运行：

```text
E4 + no_merge
E4 + online_fourier
```

第一版可用：

```text
1000-event smoke
10000-event smoke
```

不要自动启动 full run。

---

## 19. 验收标准

### 19.1 功能验收

```text
1. 默认 SSPM_STATE_MERGE_MODE=none，原 E2/E3/E4/E5 行为不变。
2. online_fourier 能运行完整 smoke。
3. q=0.98、tau=0.50、low_bins=17 固定生效。
4. copy-on-write 生效。
5. 同 node_type 内合并，禁止跨类型合并。
6. 只对当前被更新节点重新匹配，不做全量逐事件重聚类。
7. online_time_domain 和 random baseline 可运行。
8. 输出 state_merge_profile.csv。
9. 输出 strict / relaxed node alert pool。
10. 输出 alert_feature_dump.csv、fp_tp_categorical_lift.csv、fp_tp_numeric_summary.csv、ofsm_alert_merge_analysis.csv。
```

### 19.2 效果验收

```text
1. RSS 低于 no_merge baseline。
2. num_independent_states 明显下降。
3. TP 不应明显下降。
4. FP 不应明显上升。
5. online_fourier 优于 random_merge。
6. online_fourier 至少不差于 online_time_domain。
7. FP_pure_benign 与 TP_both_malicious 的差异分析能产出可读结论。
```

---

## 20. 暂不做内容

本轮不要做：

```text
1. ANN / FAISS / HNSW 高级近邻索引；
2. GPU FFT 优化；
3. 训练 real_diag gamma；
4. 训练 S4D 参数；
5. 改 residual scoring / q_t / calibration；
6. 改默认 E2/E3/E4/E5 配置；
7. full run 自动执行；
8. 跨服务器脚本；
9. 根据 test label 调整合并阈值；
10. 根据 test label 调整告警阈值。
```

---

## 21. 最终回复要求

完成后请回复：

```text
1. 修改文件列表；
2. OFSM 实现摘要；
3. 固定参数 q/tau/low_bins 是否生效；
4. copy-on-write 如何实现；
5. online_fourier / online_time_domain / random baseline 是否可运行；
6. 测试结果；
7. state_merge_profile.csv 路径与摘要；
8. strict / relaxed 告警池输出说明；
9. FP/TP 特征分析输出说明；
10. 未执行项及原因；
11. 下一步建议。
```

