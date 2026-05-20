# Codex Prompt：面向端到端、泛化、实时、轻量的流式攻击检测模型改造

## 0. 本次修改的核心目标

当前项目是面向 DARPA TC / E3 溯源日志的在线攻击检测系统。现有方法已经具备：

```text
train-only semantic rarity
+ low-rank residual fusion
+ validation-only threshold calibration
+ streaming online evidence
+ bounded-delay confirmation
```

但当前方法仍存在两个方向上的问题：

```text
1. 语义层可能过度依赖 CMD、file name、remote_ip:port 等可伪造字符串。
2. 框架层仍偏向手工 evidence 加权，而不是端到端隐式学习历史行为。
```

本次修改的目标不是继续堆更多规则，也不是把攻击报告里的所有现象都手工做成字段，而是让 Codex 结合当前项目实际代码和统计结果，逐步把方法改成：

```text
语义更压缩
行为更隐式
状态更在线
模型更轻量
跨数据集更泛化
告警仍可解释
```

最终目标是构造一个：

```text
端到端
非规则驱动
泛化性强
实时流式
轻量化
可解释
```

的在线检测模型。

---

## 1. 当前必须保留的基本约束

无论如何修改，都必须保持约束

---

## 2. E3 与 E5 攻击特征：需要区分，但不要写成规则

### 2.1 E3 的主要攻击链

E3 更像固定攻击剧本，常见链路是：

```text
入口利用
-> payload drop
-> execute / elevate / inject
-> C2
-> scan / collection / exfil
```

不同数据集表现不同：

| Dataset | 典型攻击形式 | 对模型的启发 |
|---|---|---|
| CADETS / FreeBSD | Nginx backdoor → Drakon → putfile → elevate → sshd inject → crash / scan | 不要只记 nginx、sshd、/tmp、/var/log；应学习 web 服务入口后的文件写入、执行、注入、扫描链。 |
| THEIA / Linux | Firefox / browser extension → Drakon / Micro APT → sshd inject → portscan | 不要只记 firefox 或 /var/log/mail；应学习 browser entry 后的 payload drop、C2、scan。 |
| CLEARSCOPE / Android | Firefox Android → app private payload → root process → module load / inject fail | Android 路径不同，但“入口进程 → payload → root/process transition → C2”结构类似。 |


### 2.2 E5 的组织方式与 E3 不同

E5 仍然需要区分 CADETS、THEIA、TRACE、CLEARSCOPE、FiveDirections、MARPLE、TA5.2 等数据集/平台，但它不是 E3 那种固定 nation-state/common-threat 剧本。E5 更像多平台能力测试：攻击者在指定目标和日期上测试尽可能多的能力组合。

因此，E5 应按“数据集/平台 + 能力组合 + 行为链”理解，而不是只写一个全局攻击列表。

| E5 Target / Dataset | 典型能力组合 | 对模型的启发 |
|---|---|---|
| CADETS | Nginx Drakon APT、stage1 loader、C2、missed C2 connection | Web 服务入口仍重要，但 E5 中 payload 可能以 stage1 / in-memory 方式出现，不能只看落盘文件。 |
| THEIA | Firefox Drakon APT、BinFmt-Elevate、Inject | Linux 浏览器入口 + 提权 + 注入链；需要学习状态转移，不要写死 sshd。 |
| CLEARSCOPE | Metasploit APK、BarePhone Micro APT、AppStarter APK、Lockwatch Java APT、Tester Micro APT | Android 上更偏 app 安装/启动/回连/失败重试；不要依赖 APK 名字。 |
---


### 2.3 E5 是否“提前注入”？是否不涉及 payload？
E5 不能简单理解为“全部提前注入”，也不能理解为“不涉及 payload”。更准确的表述是：

```text
E5 中 payload 过程仍然存在，但表现形式比 E3 更复杂。
它不一定总是表现为“运行时写入一个文件再执行”。
有些能力是运行时下载或内存加载；
有些能力是攻击前作为 benign activity / setup 预置；
有些能力通过 SSH/SCP、BITS、APK 安装、模块加载、driver loading、LD_PRELOAD 等方式体现；
还有一些攻击是失败 payload 尝试。
```

为什么不能只说“提前注入”
E5 中确实存在“提前准备 / setup”的情况。例如某些 Linux/TRACE 攻击中，elevate driver 在攻击开始前作为 benign activity 被加载，这会导致检测系统在攻击时可能看不到完整的 driver drop/load 链。

但 E5 同时也有大量运行时 payload 行为，例如：

```text
Firefox exploit 后 loaderDrakon 在 Firefox 内存中执行并回连 C2；
Nginx backdoor 中 shellcode 触发 stage1 loader 加载 APT；
BITS 尝试下载 Micro APT；
SSH/SCP 上传 load_helper.ko 和 mchk；
Android APK / AppStarter / Lockwatch 等 app 相关载荷；
Copykatz、Sysinfo 等模块在已有 Drakon 会话中 deploy / load。
```

所以不能把 E5 的 payload 简化为“没有 payload”。

对当前项目的关键影响 
当前模型不能假设攻击链总是：

```text
write file -> chmod -> execute -> connect
```

E5 中更常见的情况可能是：

```text
entry process -> in-memory loader -> C2 -> module load -> credential access
```

或：

```text
SSH login -> SCP upload tool -> driver load / elevate -> sensitive read -> SCP exfil
```

或：

```text
preloaded driver/setup exists -> later exploit/elevate/inject -> new C2
```

或：

```text
attempted download / attempted execution -> failure -> retry
```

因此，Codex 在修改模型时需要避免“只有文件落盘才叫 payload”的假设。

对语义与框架的启发
不要把 payload 表示成固定字段或固定文件名。更合理的是让模型隐式学习多种载荷形态：

```text
file payload
in-memory payload
module payload
driver payload
APK/app payload
command payload
failed payload attempt
pre-positioned setup component
```

## 3. 当前语义构造的核心问题

当前语义可能过度依赖：

```text
完整 CMD
完整 file name / path
完整 remote_ip:port
```

这会导致模型变成：

```text
字符串稀有度检测器
```

而不是：

```text
行为传播检测器
```

### 3.1 为什么 CMD 不应作为主语义

完整 CMD 的问题：

```text
1. 参数、路径、随机字符串很多，词表容易膨胀。
2. 攻击者可以伪造命令行。
3. CMD 在不同平台差异很大。
4. 模型容易学到“某个命令罕见所以恶意”，而不是行为异常。
```

建议：

```text
不把完整 CMD 放入主词表。
只保留极少量命令形态信息，或者让 Codex 根据现有代码判断是否完全移除。
```

### 3.2 为什么 file name 不应作为强特征

攻击报告中恶意文件经常伪装成正常名字，例如：

```text
mail
sendmail
profile
cache
shared_files
XIM
memtrace.so
devc
```

如果模型记住文件名，会出现：

```text
1. 换一个文件名就失效。
2. 数据集内有效，跨数据集泛化差。
3. 文件名稀有性会压过真正的行为链。
```

建议：

```text
文件名只能作为弱 identity 或短期追踪信息。
文件节点是否可疑，应主要由上下游交互决定。
```

也就是说，重点不是：

```text
这个文件名是否罕见
```

而是：

```text
谁写了这个文件？
它是否随后被 chmod / execute？
执行后的进程是否外连？
它是否被可疑进程读取？
它是否处于 process -> file -> process -> IP 的传播链中？
```

### 3.3 为什么 remote_ip:port 不应作为大词表 token

remote IP 很重要，但完整 `remote_ip:port` 不适合作为主词表。

原因：

```text
1. 攻击 C2 可以伪装成 80 端口。
2. 完整 IP 会过拟合具体攻击基础设施。
3. 端口角色不可靠，尤其 HTTP 80 在攻击报告中被大量用于 C2 / loader / shellcode server。
```

建议：

```text
remote IP 更适合作为在线实体节点或短期 identity。
不要让模型只因为某个 IP 或 IP:80 罕见就告警。
```

重点应该是：

```text
哪个进程连接了这个 IP？
连接发生在 payload 执行前还是后？
该 IP 是否和多个异常节点交互？
风险是否通过 IP 在节点之间传播？
```

---

## 4. Codex 修改前必须先做的分析

不要直接重构。请先完成语义审计，输出以下统计：

```text
1. 当前 vocab_size。
2. CMD-like token 数量和占比。
3. file/path-like token 数量和占比。
4. ip/port-like token 数量和占比。
5. top frequent tokens。
6. top rare but alert-driving tokens。
7. 正确告警主要依赖的 token 类型。
8. 误报告警主要依赖的 token 类型。
```

目的：

```text
确认当前问题到底来自哪里。
如果某类字符串并未实际进入词表，不要强行修改。
如果某类字符串对正确告警有明显贡献，也不要直接删除，而应做消融。
```

---

## 5. 语义修改的推荐方式

本节不是要求 Codex 全部照做，而是提供修改方向。Codex 需要结合代码和实验判断采用哪些。

### 5.1 建议新增语义策略开关

建议实现：

```text
--semantic_string_policy raw
--semantic_string_policy no_identity
```

含义：

```text
raw:
  保留旧语义逻辑，作为 baseline。
no_identity:
  尽量去掉可伪造字符串。
  主要依赖 entity type、action、relation、历史状态和传播行为。
```

为什么要这样做：

```text
1. 不盲目删除信息。
2. 可以通过消融判断字符串信息到底有没有帮助。
3. 可以证明新模型不是靠手工规则调参。
```

## 6. 框架层修改方向

当前风险公式偏手工：

```text
risk =
  semantic_score
  + edge_novelty
  + temporal_burst
  + episode_support
  + chain_diversity
```

这类 evidence 可以保留为 debug / explanation / baseline，但不要长期作为最终主模型。

### 6.1 目标框架

建议新增模型分支：

```text
StreamingCausalBehaviorModel
```

整体结构：

```text
event row
  -> SemanticEventEncoder
  -> event embedding e_t

node memory:
  h_src_before
  h_dst_before

state update:
  h_src_after
  h_dst_after

risk head:
  event_risk
  src_node_risk
  dst_node_risk
  episode_risk
```

风险应更多来自：

```text
状态变化
预测残差
历史交互不可预测性
节点间风险传播
```

而不是固定规则权重。

### 6.2 轻量节点记忆

每个节点维护低维状态：

```text
h_node in R^d
```

建议：

```text
d = 32 或 64
dtype = float32
每条事件只更新 src / dst 两个端点
```

Codex 可以选择：

```text
dense array memory
lazy dict memory
LRU capped memory
```

具体实现由当前项目节点规模决定。

为什么：

```text
1. 进程、文件、IP 的恶意性应由历史交互传播产生。
2. 固定低维状态比大量 Counter / deque / list 更轻量。
3. 每条事件只更新两个节点，适合实时推理。
```

### 6.3 轻量更新器

可以实现小型 GRU / SSM / low-rank update，但不要引入过大的模型。

例如：

```text
h_src, h_dst = update(e_t, h_src, h_dst, relation, time_delta)
```

核心要求：

```text
1. 只能使用当前事件和历史状态。
2. 训练时不能使用攻击标签。
3. 推理时在线更新。
```

### 6.4 自监督训练目标

建议在 train split 上学习正常行为，不用标签。

可选目标：

```text
next action prediction
next dst type / role prediction
next object type prediction
next peer role prediction
next event embedding prediction
state transition residual
edge recurrence prediction
```

Codex 不需要一次全部实现。优先选择最容易接入当前项目的 1-3 个目标。

为什么：

```text
1. 符合无泄漏。
2. 学正常行为转移，异常表现为不可预测。
3. 避免手工设定每个 evidence 的权重。
```

---

## 7. 风险传播应该如何体现

模型应该隐式学习（信息流）：

```text
entry process
  -> writes file

file
  -> executed as process

new process
  -> connects external IP
  -> scans internal peers
  -> reads sensitive files

external IP
  -> reinforces connected process risk

sensitive file
  -> becomes suspicious because suspicious process reads it
```

关键原则：

```text
文件是否恶意，不由文件名决定，而由上下游交互决定。
进程是否恶意，不由 CMD 决定，而由历史行为决定。
IP 是否恶意，不由端口决定，而由连接上下文决定。
```

这部分不要写成规则，而要通过 node memory / event embedding / self-supervised residual 隐式学习。

---

## 8. Node alert policy 必须改进

当前“每个 node 只首次告警”可能导致：

```text
1. 早期 benign high-risk 事件占用节点告警。
2. 后续真正攻击证据无法升级该节点状态。
3. event/episode 命中了攻击，但 node recall 仍然低。
```

建议改成在线状态：

```text
normal
suspicious
confirmed
```

维护：

```text
node_risk_current
node_risk_ema
node_risk_max
last_alert_pos
last_alert_ts
evidence_count
```

触发策略：

```text
1. 首次超过阈值，输出 suspicious alert。
2. 后续风险明显更强，允许 update alert。
3. confirmation 通过后升级为 confirmed。
4. 使用 cooldown 避免同一节点刷屏。
```

为什么：

```text
攻击证据是逐步积累的，node 状态也应该能在线升级。
```

---

## 9. 解释性要求

即使主模型变成 learned risk，也不能只输出黑盒分数。

alert CSV 至少保留：

```text
event_risk
src_node_risk
dst_node_risk
episode_risk
threshold
threshold_source
semantic_string_policy
top_prediction_error
state_delta_norm
src/dst entity type
action_family
recent_interaction_summary
model_score_components
```

如果还保留旧 evidence，可以作为解释字段：

```text
edge_novelty
temporal_burst
episode_support
chain_diversity
```

但注意：

```text
旧 evidence 可以解释，不一定作为主风险公式。
```

---

## 10. 工程要求

### 10.1 保留旧 baseline

新增模型开关：

```text
--model_type causal_semantics
--model_type streaming_causal_behavior
```

旧方法必须能继续运行。

### 10.2 流式输出

alert 不要全部缓存在内存中，建议边产生边写：

```text
online_event_alerts.csv
online_node_alerts.csv
online_confirmed_event_alerts.csv
online_confirmed_node_alerts.csv
```

为什么：

```text
1. 更符合实时系统。
2. 减少内存。
3. 大规模 full test 更安全。
```

### 10.3 validation buffer 优化

如果当前 validation 保存大量 Python float list，应优化。

最低要求：

```python
del val_state
del val_scores
gc.collect()
```

更好做法：

```text
streaming quantile
reservoir sampling
numpy block buffer
```

### 10.4 模型大小和运行态内存分开统计

必须分别报告：

```text
model parameter size
node memory size
metadata size
alert buffer / output size
peak RSS
```

不能把某个小模型 head 的大小当成完整系统内存。

---

## 11. 建议实施阶段

### Phase 1：语义审计

完成：

```text
1. 统计当前词表组成。
2. 分析 CMD / file / IP token 占比。
3. 分析正确告警和误报主要由哪些 token 驱动。
```

### Phase 2：语义压缩策略

完成：

```text
1. 实现 semantic_string_policy。
2. 对 raw / compressed / no_identity 做消融。
3. 输出词表大小、速度、内存、检测指标变化。
```

### Phase 3：轻量节点状态

完成：

```text
1. 新增 node memory。
2. 每条事件只更新 src / dst。
3. 风险可由状态变化或预测残差产生。
```

### Phase 4：自监督风险

完成：

```text
1. 选择 1-3 个自监督预测任务。
2. 用 train split 学正常行为。
3. validation 校准阈值。
4. test 流式输出 event/node/episode risk。
```

### Phase 5：node alert policy

完成：

```text
1. normal / suspicious / confirmed 状态。
2. later stronger evidence update。
3. cooldown 去重。
```

### Phase 6：对比实验

至少比较：

```text
A. old causal_semantics
B. semantic_string_policy=compressed
C. semantic_string_policy=no_identity
D. + node memory
E. + self-supervised residual
F. + new node alert policy
```

---

## 12. 验收标准

Codex 完成后必须输出：

```text
1. 修改了哪些文件。
2. 新增了哪些参数。
3. 哪些建议采用了，为什么。
4. 哪些建议没有采用，为什么。
5. 词表大小变化。
6. 模型参数大小。
7. 运行态内存变化。
8. test throughput logs/s。
9. peak RSS。
10. CLEARSCOPE_E3 / CADETS_E3 / THEIA_E3 的指标。
11. old baseline vs new model 对比。
12. no-leakage 检查说明。
```

指标至少包括：

```text
event alerts / TP / FP / precision
confirmed event alerts / TP / FP / precision
node alerts / TP / FP / recall
confirmed node alerts / TP / FP / recall
P90 delay
```

---

## 13. 禁止事项

```text
1. 不要写 dataset-specific if/else。
2. 不要把 firefox/nginx/sshd/mail/sendmail 等具体名字写成恶意规则。
3. 不要把攻击报告里的例子直接翻译成检测规则。
4. 不要继续堆大量手工语义字段。
5. 不要让完整 CMD / file name / remote_ip:port 主导词表。
6. 不要使用 test label / GT node / attack window。
7. 不要根据 test ranking 调 threshold。
8. 不要删除旧 baseline。
9. 不要只输出黑盒分数。
10. 不要只报告一个数据集。
```

---

## 14. 最终判断标准

好的修改应该让模型从：

```text
字符串稀有度 + 手工 evidence 加权
```

转向：

```text
历史交互建模 + 节点状态传播 + 自监督预测残差
```

也就是说，模型应该学到：

```text
一个文件可疑，是因为它被可疑进程写入、执行并导致外连；
一个进程可疑，是因为它的历史交互发生异常转移；
一个 IP 可疑，是因为它参与了异常传播链；
一个节点需要告警，是因为它的状态在线累积到 suspicious / confirmed。
```

而不是学到：

```text
某个 CMD 稀有；
某个文件名稀有；
某个 IP:80 稀有；
所以它恶意。
```
