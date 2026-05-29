# SSPM 节点记忆模型明确改造方案：EMA → Real Diagonal SSM → S4D-Node

## 0. 文档定位

本文档用于指导 Codex 对当前流式主机日志异常检测模型进行完整改造。

本方案固定如下核心设置：

```text
target_dim = 64
state_dim  = 64
rank       = 32

context_mode = with_action
context_action_mode = raw_orthrus10
global_context_mode = no_global

state_memory_mode = bounded
state_memory_policy = probationary_lru
```

本方案仅保留三种状态记忆模型：

```text
1. ema_fixed
2. real_diag_learnable
3. s4d_complex_node
```

其中，`s4d_complex_node` 要尽可能保留原始 S4D 的关键机制：

```text
1. complex diagonal A；
2. A = -exp(log_A_real) + i * A_imag；
3. log_dt；
4. ZOH 输入项 phi = (exp(dtA)-1)/A；
5. learnable complex B_in；
6. learnable complex C_read；
7. real readout = 2 * Re(C_read x)；
8. A_real 控制衰减；
9. A_imag 控制 event-step frequency。
```

与原始 S4D 的根本差异只有计算形态：

```text
原始 S4D：
    生成整段序列卷积核 K[0:L]；
    使用 FFT 对完整序列并行卷积。

本方案 S4D-node：
    不生成全局卷积核；
    不使用 FFT；
    每个节点维护 recurrent complex state；
    每条事件只更新 info_src / info_dst 两个节点。
```

本方案第一版不维护在线 `neighbor_count`，不使用 `shared_resource` / `hot_low_fanout` 复杂规则。状态传播强度仅由：

```text
raw action
src node type
```

共同决定，以保证实现清晰、实验可解释。

---

## 1. 当前 pipeline 中 action 的三层含义

当前系统中 action 相关逻辑必须拆成三层，不能混淆。

### 1.1 ORTHRUS10_EVENT_TYPES：数据库流过滤器

`ORTHRUS10_EVENT_TYPES` 决定哪些原始数据库事件会被读入 train / validation / test 流。当前只读 10 种原始事件：

```text
EVENT_CLONE
EVENT_CONNECT
EVENT_EXECUTE
EVENT_OPEN
EVENT_READ
EVENT_RECVFROM
EVENT_RECVMSG
EVENT_SENDMSG
EVENT_SENDTO
EVENT_WRITE
```

当前实验不是按 coarse family 过滤，而是按这 10 种原始 action 过滤。

### 1.2 RAW_ACTION_IDS：原始 action 精细身份

`RAW_ACTION_IDS` 是这 10 种原始 action 的 ID 映射，用于保留精细动作身份。

必须保留以下差异：

```text
EVENT_CONNECT != EVENT_SENDMSG
EVENT_CONNECT != EVENT_SENDTO
EVENT_RECVFROM != EVENT_RECVMSG
EVENT_EXECUTE != EVENT_CLONE
```

这些差异进入：

```text
1. row_fields.action_id；
2. residual_text / Word2Vec token；
3. SSPM context 的 raw action one-hot；
4. 简化传播门控中的 LAMBDA_ACTION / RHO_ACTION。
```

### 1.3 ACTION_FAMILIES：粗粒度语义 family

`ACTION_FAMILIES` 用于把原始动作归并成粗语义类别，主要用于 information_flow、semantic NLL 或历史兼容。

当前 ORTHRUS10 下建议 family 逻辑为：

```text
EVENT_READ                       -> read
EVENT_RECVFROM / EVENT_RECVMSG   -> recv
EVENT_SENDTO / EVENT_SENDMSG     -> send
EVENT_CONNECT                    -> connect 或 send-family
EVENT_EXECUTE / EVENT_CLONE      -> spawn
EVENT_OPEN                       -> open
EVENT_WRITE                      -> write
```

注意：

```text
ACTION_FAMILIES 不作为 SSPM 主预测 context 的 action 表示。
SSPM context 必须使用 RAW_ACTION_IDS 的 10 维 one-hot。
```

---

## 2. 四条 action 使用规则

本方案强制采用以下规则：

```text
规则 1：
数据库流过滤使用 ORTHRUS10_EVENT_TYPES。

规则 2：
SSPM context 使用 RAW_ACTION_IDS 的 10 维 one-hot。
不得使用 ACTION_FAMILIES 的 coarse family one-hot 替代。

规则 3：
information_flow 使用 ACTION_FAMILIES 或等价粗方向逻辑。
方向可以粗粒度，但 SSPM action 输入必须精细。

规则 4：
LAMBDA_ACTION / RHO_ACTION 必须对 10 个 raw action 逐项配置。
不允许 grouped fallback，不允许静默落入 other。
```

Codex 实现时必须加入 fail-fast 检查：

```python
ORTHRUS10_EVENT_TYPES = [
    "EVENT_CLONE",
    "EVENT_CONNECT",
    "EVENT_EXECUTE",
    "EVENT_OPEN",
    "EVENT_READ",
    "EVENT_RECVFROM",
    "EVENT_RECVMSG",
    "EVENT_SENDMSG",
    "EVENT_SENDTO",
    "EVENT_WRITE",
]

assert len(RAW_ACTION_IDS) == 10
assert set(RAW_ACTION_IDS.keys()) == set(ORTHRUS10_EVENT_TYPES)
assert set(LAMBDA_ACTION.keys()) == set(ORTHRUS10_EVENT_TYPES)
assert set(RHO_ACTION.keys()) == set(ORTHRUS10_EVENT_TYPES)
```

如果出现未配置 action：

```text
必须报错并打印缺失 action；
不得自动映射为 other；
不得静默跳过。
```

---

## 3. 当前系统目标

当前系统要解决的问题是：

```text
在纯良性训练日志上学习良性因果语义；
在测试流中，当真实事件 residual embedding z_t 偏离良性上下文预测 z_hat_t 时告警。
```

每条事件处理顺序必须保持：

```text
1. 读取事件 e_t；
2. 根据 information_flow() 规范化信息流方向；
3. 读取更新前的 h_src, h_dst；
4. 构造 context_t；
5. 预测 z_hat_t；
6. 与真实 z_t 比较，得到 score_t；
7. 产生 online event alert；
8. 再用真实 z_t 更新 h_src, h_dst。
```

必须保持：

```text
score-before-update；
online streaming inference；
no test label leakage；
不使用 attack window；
不使用 full-test ranking 调阈值。
```

---

## 4. 当前主要问题

### 4.1 节点状态表 RSS 过大

当前 `state_memory_mode=unbounded`，节点状态只进不出。RSS 增长根因不是单纯 32 维还是 64 维，而是：

```text
1. 节点数量持续增长；
2. file/netflow 长尾节点大量出现；
3. 许多节点只流入不流出；
4. 少数高 fanout 节点连接极多邻居；
5. Python dict、字符串 key、对象头、元数据带来额外 RSS；
6. 没有 probationary / LRU / active cap。
```

已有统计显示：

```text
CADETS_E3 train 中 <3 events 节点比例约 19.0%
CADETS_E3 test 中 <3 events 节点比例约 21.2%
```

说明低频节点需要驱逐，但它不是唯一主因。

更明显的是：

```text
test 中 p50 neighbor_count = 1，但 max = 69533；
train 中 max neighbor_count = 117050。
```

说明绝大多数节点简单，但少数高 fanout 节点会严重混合状态。

本方案第一版不维护复杂在线邻居集合，而是通过：

```text
1. file/netflow 默认 probationary；
2. active cache 有界；
3. LRU 驱逐；
4. action + src_type 的简化传播门控；
```

解决主要内存和共享节点污染问题。

### 4.2 高频共享资源节点污染

例如：

```text
file|freebsd|file 节点 event_read 可达到百万级；
攻击相关 file 节点也存在数十万次 read。
```

这类节点 action entropy 低，但 detail / neighbor 很高，更像共享资源节点。如果其混合状态强传播给 process，会污染大量下游节点状态。

本方案通过简化传播门控处理：

```text
file/netflow 作为 src 时，SRC_TYPE_SCALE=0.3；
EVENT_READ / EVENT_RECVFROM / EVENT_RECVMSG 的 LAMBDA_ACTION=0.1；
因此 file -> process 或 netflow -> process 的历史传播强度很低。
```

### 4.3 同节点良性/攻击碰撞

已有统计：

```text
test 中存在约 70536 个良性/攻击碰撞节点；
top collision 主要集中在 process|freebsd|script_interpreter；
每个节点约 2069 events，其中 2051 suspicious、18 benign；
neighbor_count 只有 2。
```

这类问题不是高 fanout，而是同一节点生命周期内良性/攻击事件直接碰撞。因此需要：

```text
1. raw action one-hot；
2. dst context；
3. residual detail；
4. q_t 异常抑制写入。
```

第一版先不引入 hot_low_fanout 规则，避免手工策略过多。

### 4.4 当前 SSPM 默认 no_action

当前 `context_mode=no_action`，导致 SSPM 主预测上下文没有 action one-hot。ACTION_FAMILIES 对 SSPM 主预测几乎没有直接作用，只在信息流方向、semantic NLL 和历史兼容中有意义。

### 4.5 global_state 可能放大背景漂移

DARPA E3 / provenance 日志存在明显 train / validation / test 背景漂移：

```text
1. 主机宕机；
2. 日志采样不连续；
3. workload 阶段差异；
4. generator 重配置；
5. background distribution shift。
```

global_state 容易学习阶段性背景，使 FP 上升或攻击链后半段分数变钝。

### 4.6 EMA 不擅长事件顺序/交替模式

当前 EMA 核为：

```math
e^{-k/\tau}
```

只能表达单调指数衰减，很难表示：

```text
open -> read -> close
connect -> send -> recv
clone -> exec -> write
```

这类 event-step 顺序、交替或周期性模式。

---

## 5. 固定基础配置

本方案固定：

```text
target_dim = 64
state_dim  = 64
rank       = 32
```

含义：

```text
target_dim:
    Word2Vec residual embedding z_t 的维度，固定为 64。

state_dim:
    每个节点状态 h_v / x_v 的维度，固定为 64。

rank:
    低秩预测器中间瓶颈维度，固定为 32。
```

不再提供：

```text
state_input_projection = identity / learned / fixed_random / pca
```

原因：

```text
target_dim == state_dim == 64；
状态写入直接使用 64 维消息；
避免不必要的不明确选项。
```

---

## 6. 信息流方向

继续使用现有 `information_flow()`。

推荐方向逻辑：

```text
EVENT_READ:
    object/file -> process

EVENT_RECVFROM / EVENT_RECVMSG:
    netflow/object -> process

EVENT_OPEN:
    process -> process self-loop

EVENT_WRITE:
    process -> file

EVENT_CONNECT:
    process -> netflow

EVENT_SENDMSG / EVENT_SENDTO:
    process -> netflow

EVENT_EXECUTE:
    process -> process 或 process -> executable/process，保持当前代码已有逻辑

EVENT_CLONE:
    process -> child process 或 process -> process，保持当前代码已有逻辑
```

原则：

```text
信息流方向可以使用 coarse family；
SSPM context 必须使用 raw action one-hot。
```

---

## 7. Context 设计

### 7.1 默认不使用 global_state

固定默认：

```text
global_context_mode = no_global
```

### 7.2 固定使用 raw ORTHRUS10 action one-hot

新增并固定：

```text
SSPM_CONTEXT_ACTION_MODE = raw_orthrus10
```

raw action one-hot 顺序必须与 RAW_ACTION_IDS 一致：

```text
EVENT_CLONE
EVENT_CONNECT
EVENT_EXECUTE
EVENT_OPEN
EVENT_READ
EVENT_RECVFROM
EVENT_RECVMSG
EVENT_SENDMSG
EVENT_SENDTO
EVENT_WRITE
```

### 7.3 Context 公式

对于任意状态模型，给预测器使用的 real memory 均为：

```math
h_{src}^{read}\in R^{64}
```

```math
h_{dst}^{read}\in R^{64}
```

对 EMA / real_diag：

```math
h_v^{read}=h_v
```

对 S4D-node：

```math
h_v^{read}=2Re(C_{read}x_v)
```

context：

```math
c_t=[
h_{src}^{read},
h_{dst}^{read},
type_{src},
type_{dst},
raw\_action\_onehot
]
```

维度：

```text
64 + 64 + 4 + 4 + 10 = 146
```

---

## 8. 预测头

使用低秩预测器：

```math
\hat z_t=c_tW_1W_2+b
```

参数形状：

```text
W1: 146 x 32
W2: 32 x 64
b : 64
```

训练损失：

```math
L_t=
1-\cos(\hat z_t,z_t)
+
\lambda_{mse}\|\hat z_t-z_t\|_2^2
```

固定：

```text
lambda_mse = 0.25
```

要求：

```text
cosine 使用 normalized vector；
MSE 使用 raw vector；
不要只对 normalized vector 做 MSE。
```

---

## 9. 三种状态模型

# 9.1 ema_fixed

## 9.1.1 理论形式

连续一阶稳定 SSM：

```math
h_i'(t)
=
-\frac{1}{\tau_i}h_i(t)
+
\frac{1}{\tau_i}u_i(t)
```

其中：

```math
A_i=-1/\tau_i
```

```math
B_i=1/\tau_i
```

在事件步长：

```math
\Delta=1
```

下 ZOH 离散化：

```math
h_{i,k+1}
=
e^{-1/\tau_i}h_{i,k}
+
(1-e^{-1/\tau_i})u_{i,k}
```

## 9.1.2 参数

```text
tau = [2,4,8,16,32,64,128,256]
```

重复到 64 维：

```text
tau_64 = repeat(tau, 8)
```

```math
a_i=e^{-1/\tau_i}
```

```math
g_i=1-a_i
```

更新：

```math
h^{+}=a\odot h^{-}+g\odot u
```

---

# 9.2 real_diag_learnable

## 9.2.1 理论形式

将固定衰减率改为可学习稳定参数：

```math
A_i=-\gamma_i
```

其中：

```math
\gamma_i=softplus(\theta_i)+\gamma_{min}
```

为了保持单位稳态增益：

```math
B_i=\gamma_i
```

连续系统：

```math
h_i'(t)
=
-\gamma_i h_i(t)
+
\gamma_i u_i(t)
```

ZOH 离散化：

```math
h_{i,k+1}
=
e^{-\gamma_i}h_{i,k}
+
(1-e^{-\gamma_i})u_{i,k}
```

## 9.2.2 初始化

用 EMA 时间尺度初始化：

```math
\gamma_i^0=1/\tau_i
```

tau 重复到 64 维。

## 9.2.3 约束

```text
gamma_min = 1e-4
gamma_max = 1.0
```

实现：

```python
gamma = softplus(theta) + gamma_min
gamma = clamp(gamma, gamma_min, gamma_max)
a = exp(-gamma)
g = 1 - a
h_new = a * h_old + g * u
```

---

# 9.3 s4d_complex_node

## 9.3.1 定位

`s4d_complex_node` 是本方案中的 S4D 节点记忆上限版本。

它不是原始 S4D 的 FFT 卷积层，但必须保留原始 S4D 的核心思想：

```text
1. complex diagonal A；
2. A = -exp(log_A_real) + i * A_imag；
3. log_dt；
4. ZOH 输入离散化项 phi=(exp(dtA)-1)/A；
5. learnable complex B_in；
6. learnable complex C_read；
7. real output = 2*Re(C_read x)；
8. A_real 控制衰减；
9. A_imag 控制 event-step frequency。
```

唯一根本差异：

```text
原始 S4D:
    生成 K[0:L]；
    使用 FFT 对整段序列卷积。

S4D-node:
    不生成全局卷积核；
    不使用 FFT；
    每个节点维护 recurrent complex state；
    每条事件只更新 src/dst 节点。
```

## 9.3.2 状态表示

固定：

```text
state_dim = 64
num_modes = 32
```

内部状态：

```math
x_v \in C^{32}
```

实际存储：

```text
state[v] ∈ R^64
```

映射：

```text
state[2i]   = real(x_i)
state[2i+1] = imag(x_i)
```

## 9.3.3 参数定义

### A 参数

```math
A_i=-\exp(log\_A\_real_i)+jA\_imag_i
```

其中：

```text
log_A_real ∈ R^32
A_imag     ∈ R^32
```

初始化与原始 S4D 对齐：

```text
log_A_real_i = log(0.5)
A_imag_i = pi * i, i=0,...,31
```

配置：

```text
S4D_A_REAL_LEARNABLE=1
S4D_A_IMAG_LEARNABLE=0
```

### dt 参数

每个 mode 一个 dt：

```text
log_dt ∈ R^32
```

初始化：

```math
log\_dt_i \sim Uniform(log(0.001),log(0.1))
```

```math
dt_i=e^{log\_dt_i}
```

配置：

```text
S4D_DT_LEARNABLE=1
S4D_DT_MIN=0.001
S4D_DT_MAX=0.1
```

### B_in 参数

定义 complex input projection：

```math
B_{in}\in C^{32\times64}
```

输入消息：

```math
m_t\in R^{64}
```

映射：

```math
b_t=B_{in}m_t
```

其中：

```math
b_t\in C^{32}
```

B_in 可学习：

```text
S4D_B_IN_LEARNABLE=1
```

### C_read 参数

定义 complex readout：

```math
C_{read}\in C^{64\times32}
```

从 complex state 读出 real memory：

```math
h_v^{read}=2Re(C_{read}x_v)
```

其中：

```math
h_v^{read}\in R^{64}
```

C_read 可学习：

```text
S4D_C_READ_LEARNABLE=1
```

### ZOH 离散化

对每个 mode：

```math
dtA_i=dt_iA_i
```

```math
\bar A_i=e^{dtA_i}
```

```math
\phi_i=\frac{e^{dtA_i}-1}{A_i}
```

状态更新：

```math
x^{+}
=
\bar A\odot x^{-}
+
scale\cdot q_t\cdot\phi\odot(B_{in}m_t)
```

---

## 10. 简化传播门控：lambda_t 与 rho_t

本方案第一版不维护在线 `neighbor_count`，不使用 `shared_resource` / `hot_low_fanout` 规则。传播强度只由 raw action 和 src_type 决定，目的是用更少规则抑制 file/netflow 共享节点污染，同时保留 process 主体行为的因果传播能力。

对每条事件，先通过 `information_flow()` 得到：

```text
info_src -> info_dst
```

然后根据当前 raw action 和 src_type 计算：

```math
\lambda_t = LAMBDA\_ACTION[raw\_action] \cdot SRC\_TYPE\_SCALE[src\_type]
```

```math
\rho_t = RHO\_ACTION[raw\_action] \cdot SRC\_TYPE\_SCALE[src\_type]
```

其中：

```text
lambda_t:
    控制 src 历史状态进入 dst 更新消息的强度。

rho_t:
    控制 src 自身吸收当前事件语义的强度。
```

### 10.1 LAMBDA_ACTION

`LAMBDA_ACTION` 必须覆盖 ORTHRUS10 的 10 个 raw action，不允许 grouped fallback。

```text
LAMBDA_ACTION.EVENT_CLONE=0.4
LAMBDA_ACTION.EVENT_CONNECT=0.5
LAMBDA_ACTION.EVENT_EXECUTE=0.5
LAMBDA_ACTION.EVENT_OPEN=0.1
LAMBDA_ACTION.EVENT_READ=0.1
LAMBDA_ACTION.EVENT_RECVFROM=0.1
LAMBDA_ACTION.EVENT_RECVMSG=0.1
LAMBDA_ACTION.EVENT_SENDMSG=0.5
LAMBDA_ACTION.EVENT_SENDTO=0.5
LAMBDA_ACTION.EVENT_WRITE=0.5
```

### 10.2 RHO_ACTION

`RHO_ACTION` 必须覆盖 ORTHRUS10 的 10 个 raw action，不允许 grouped fallback。

```text
RHO_ACTION.EVENT_CLONE=0.2
RHO_ACTION.EVENT_CONNECT=0.2
RHO_ACTION.EVENT_EXECUTE=0.2
RHO_ACTION.EVENT_OPEN=0.05
RHO_ACTION.EVENT_READ=0.05
RHO_ACTION.EVENT_RECVFROM=0.05
RHO_ACTION.EVENT_RECVMSG=0.05
RHO_ACTION.EVENT_SENDMSG=0.2
RHO_ACTION.EVENT_SENDTO=0.2
RHO_ACTION.EVENT_WRITE=0.2
```

### 10.3 SRC_TYPE_SCALE

```text
SRC_TYPE_SCALE.process=1.0
SRC_TYPE_SCALE.file=0.3
SRC_TYPE_SCALE.netflow=0.3
SRC_TYPE_SCALE.unknown=0.1
```

### 10.4 设计解释

对于 process 主动写文件、执行、连接、发送等行为，src_type 通常是 process，因此传播强度较高。

例如：

```text
process -> file
EVENT_WRITE
```

此时：

```math
\lambda_t = 0.5 \times 1.0 = 0.5
```

说明 process 历史可以较明显地影响 file 状态。

对于 file 被 process read 的情况，信息流为：

```text
file -> process
EVENT_READ
```

此时：

```math
\lambda_t = 0.1 \times 0.3 = 0.03
```

说明共享 file 的历史不会强污染 process 状态。

对于 netflow 被 process recv 的情况，信息流为：

```text
netflow -> process
EVENT_RECVFROM / EVENT_RECVMSG
```

此时：

```math
\lambda_t = 0.1 \times 0.3 = 0.03
```

说明共享网络端点不会强污染 process 状态。

对于 process 主动 send/connect 的情况：

```text
process -> netflow
EVENT_SENDMSG / EVENT_SENDTO / EVENT_CONNECT
```

此时：

```math
\lambda_t = 0.5 \times 1.0 = 0.5
```

说明 process 主体行为可以较强传播到 netflow 状态。

### 10.5 fail-fast 检查

实现时必须检查：

```python
assert set(LAMBDA_ACTION.keys()) == set(ORTHRUS10_EVENT_TYPES)
assert set(RHO_ACTION.keys()) == set(ORTHRUS10_EVENT_TYPES)
```

如果存在未配置 raw action，程序必须直接报错并打印缺失 action，不允许静默映射到 other。

---

## 11. 状态更新公式

对事件：

```text
info_src -> info_dst
```

读取更新前状态：

```math
h_{src}^{read}, h_{dst}^{read}
```

先预测：

```math
\hat z_t=f_\theta([h_{src}^{read},h_{dst}^{read},type_{src},type_{dst},raw\_action])
```

计算 residual score 后，再计算：

```math
\lambda_t = LAMBDA\_ACTION[raw\_action]\cdot SRC\_TYPE\_SCALE[src\_type]
```

```math
\rho_t = RHO\_ACTION[raw\_action]\cdot SRC\_TYPE\_SCALE[src\_type]
```

构造 dst 消息：

```math
m_{dst}=normalize(z_t+\lambda_t h_{src}^{read})
```

构造 src 消息：

```math
m_{src}=z_t
```

dst 主更新：

```math
state_{dst}^{+}=StateStep(state_{dst}^{-},q_t m_{dst})
```

src 弱更新：

```math
state_{src}^{+}=StateStep(state_{src}^{-},q_t\rho_t m_{src})
```

如果关闭 q_t，则：

```math
q_t=1
```

如果：

```text
info_src == info_dst
```

则只执行一次 self-loop 更新：

```math
m_{self}=normalize(z_t+\lambda_t h_{old}^{read})
```

```math
state^{+}=StateStep(state^{-},q_t m_{self})
```

不要同时执行 dst 主更新和 src 弱更新。

---

## 12. q_t anomaly-aware update gate

默认 E2/E3/E4 阶段可关闭：

```text
SSPM_UPDATE_GATE_MODE=none
```

最终增强 E5 开启：

```text
SSPM_UPDATE_GATE_MODE=quantile
```

validation split 上得到：

```text
q99
```

测试时：

```math
q_t=1,\quad s_t\le q99
```

否则：

```math
q_t=max(q_{min}, exp(-\eta(s_t-q99)))
```

固定：

```text
q_min = 0.05
eta = 1.0
quantile = 0.95
```

注意：

```text
q_t 只用于状态写入；
不改变当前事件 score；
q99 只能来自 validation split。
```

---

## 13. residual variance calibration

最终增强阶段开启：

```text
SSPM_RESIDUAL_SCORE_MODE=var_calibrated
SSPM_RESIDUAL_CALIBRATION=action_diag
```

validation 上按 raw action 统计残差方差：

```math
\sigma^2_{a,j}=Var(z_{t,j}-\hat z_{t,j})
```

其中：

```text
a 是 10 类 raw ORTHRUS action；
j 是 64 维 embedding 的维度下标。
```

测试分数：

```math
s_{var}
=
\sum_{j=1}^{64}
\frac{(z_{t,j}-\hat z_{t,j})^2}
{\sigma^2_{a_t,j}+\epsilon}
```

总分：

```math
s_t=
\alpha_{cos}(1-\cos(\hat z_t,z_t))
+
\beta_{var}s_{var}
```

固定：

```text
alpha_cos = 1.0
beta_var = 0.25
epsilon = 1e-6
```

---

## 14. 节点状态表与 RSS 控制（简化版）

本方案采用 bounded active cache + probationary cache，不引入复杂 neighbor_count、shared_resource、hot_low_fanout 规则。第一版目标是控制 RSS、保证在线协议正确，并为 EMA / real_diag / S4D-node 提供统一状态管理。

### 14.1 节点生命周期

节点生命周期为：

```text
unseen -> probationary -> active -> evicted
```

规则：

```text
1. process 节点首次出现时直接 active。
2. file / netflow / unknown 节点首次出现时进入 probationary。
3. file / netflow / unknown 节点满足晋升条件后进入 active。
4. active 节点超过容量后按 LRU 驱逐。
5. probationary 节点超过容量后按 LRU 删除 metadata。
```

### 14.2 probationary node

probationary node 不分配完整 64 维状态，只保存轻量 metadata：

```text
node_id
node_type
first_seen_event_idx
last_seen_event_idx
event_count
as_src_count
as_dst_count
last_score
recent_score_max
ever_alerted
```

probationary 节点参与预测时返回 type prior state。第一版 type prior state 固定为 0 向量。

### 14.3 active node

active node 分配完整状态：

```text
ema_fixed / real_diag_learnable:
    h_v ∈ R^64

s4d_complex_node:
    x_v ∈ C^32，实际存储 R^64
```

active node 额外记录：

```text
last_seen_event_idx
touch_count
update_count
recent_score_max
alerted_flag
```

### 14.4 晋升 active 条件

probationary node 满足任一条件即晋升 active：

```text
1. node_type == process
2. event_count >= SSPM_PROBATIONARY_MIN_COUNT
3. as_src_count >= 1
4. ever_alerted == true
5. recent_score_max >= validation_score_q99
```

默认：

```text
SSPM_PROBATIONARY_MIN_COUNT=2
```

注意：

```text
晋升必须发生在当前事件 score 之后，不能在预测前用当前事件信息创建并写入状态。
```

### 14.5 active 初始化

晋升 active 时，状态初始化为 0 向量。

如果晋升发生在当前事件 score 之后，则允许当前事件作为首次状态更新写入。

### 14.6 LRU 驱逐

active_nodes 超过 `SSPM_ACTIVE_MAX_NODES` 时，触发 LRU 驱逐。

默认：

```text
SSPM_ACTIVE_MAX_NODES=500000
SSPM_LRU_EVICT_BATCH=10000
```

驱逐时优先删除：

```text
1. unknown
2. netflow
3. file
4. process
```

同类型内按 `last_seen_event_idx` 从早到晚驱逐。

以下节点暂不驱逐：

```text
1. 当前事件 src/dst
2. alerted_flag == true 且仍在保护窗口内
```

默认：

```text
SSPM_ALERT_PROTECT_EVENTS=100000
```

### 14.7 probationary LRU

probationary_nodes 超过 `SSPM_PROBATIONARY_MAX_NODES` 时，按 `last_seen_event_idx` 从早到晚删除。

默认：

```text
SSPM_PROBATIONARY_MAX_NODES=500000
```

### 14.8 self-loop

如果：

```text
info_src == info_dst
```

只执行一次状态更新：

```math
m_{self}=normalize(z_t+\lambda_t h_{old}^{read})
```

```math
state_{new}=StateStep(state_{old},q_t m_{self})
```

不要同时执行 dst 主更新和 src 弱更新。

### 14.9 状态读取规则

```text
如果节点在 active_nodes 中：
    返回真实状态 readout。

如果节点在 probationary_nodes 中：
    返回 node_type 对应的 zero prior state。

如果节点从未出现：
    创建 probationary metadata；
    返回 zero prior state。

process 例外：
    process 首次出现直接 active，并返回其初始状态。
```

### 14.10 profiling

必须记录：

```text
event_idx
active_nodes
probationary_nodes
promoted_nodes_total
evicted_active_nodes_total
evicted_probationary_nodes_total
rss_mb
state_memory_mb_est
avg_lambda_t
avg_rho_t
avg_q_t
events_per_sec
```

---

## 15. 实验路线

### E0：当前旧基线复现

```text
state_model=ema_fixed
context_mode=no_action
global_context_mode=with_global
state_memory_mode=unbounded
rank=8
```

目的：

```text
复现旧结果。
```

### E1：只改内存管理

```text
state_model=ema_fixed
context_mode=no_action
global_context_mode=with_global
state_memory_mode=bounded
state_memory_policy=probationary_lru
rank=8
```

目的：

```text
确认 RSS 是否由节点生命周期管理导致。
```

### E2：新 EMA 主线

```text
state_model=ema_fixed
context_mode=with_action
context_action_mode=raw_orthrus10
global_context_mode=no_global
state_memory_mode=bounded
state_memory_policy=probationary_lru
target_dim=64
state_dim=64
rank=32
simplified_lambda_rho=on
```

目的：

```text
验证 raw action/no_global/rank/simple propagation 的收益。
```

### E3：real_diag_learnable

```text
state_model=real_diag_learnable
context_mode=with_action
context_action_mode=raw_orthrus10
global_context_mode=no_global
state_memory_mode=bounded
rank=32
simplified_lambda_rho=on
```

目的：

```text
验证可学习时间尺度是否优于固定 EMA。
```

### E4：最佳 S4D-node 上限实验

```text
state_model=s4d_complex_node
context_mode=with_action
context_action_mode=raw_orthrus10
global_context_mode=no_global
state_memory_mode=bounded
rank=32
simplified_lambda_rho=on
```

必须启用：

```text
complex diagonal A
log_dt
ZOH phi=(exp(dtA)-1)/A
complex B_in
complex C_read
2*Re(C_read x)
```

目的：

```text
验证 S4D event-step frequency / oscillatory memory 是否优于 EMA 和 real_diag。
```

### E5：最终增强

在 E2/E3/E4 最优模型上开启：

```text
update_gate_mode=quantile
residual_score_mode=var_calibrated
residual_calibration=action_diag
```

目的：

```text
验证 q_t 是否减少攻击状态污染；
验证 action-conditioned 方差校准是否降低 FP。
```

---

## 16. 新增配置项

```text
SSPM_TARGET_DIM=64
SSPM_STATE_DIM=64
SSPM_RANK=32

SSPM_CONTEXT_MODE=with_action
SSPM_CONTEXT_ACTION_MODE=raw_orthrus10
SSPM_GLOBAL_CONTEXT_MODE=no_global

SSPM_STATE_MODEL=ema_fixed / real_diag_learnable / s4d_complex_node

SSPM_STATE_MEMORY_MODE=bounded / unbounded
SSPM_STATE_MEMORY_POLICY=probationary_lru / lru

SSPM_ACTIVE_MAX_NODES=500000
SSPM_PROBATIONARY_MAX_NODES=500000
SSPM_PROBATIONARY_MIN_COUNT=2
SSPM_LRU_EVICT_BATCH=10000
SSPM_ALERT_PROTECT_EVENTS=100000

LAMBDA_ACTION.EVENT_CLONE=0.4
LAMBDA_ACTION.EVENT_CONNECT=0.5
LAMBDA_ACTION.EVENT_EXECUTE=0.5
LAMBDA_ACTION.EVENT_OPEN=0.1
LAMBDA_ACTION.EVENT_READ=0.1
LAMBDA_ACTION.EVENT_RECVFROM=0.1
LAMBDA_ACTION.EVENT_RECVMSG=0.1
LAMBDA_ACTION.EVENT_SENDMSG=0.5
LAMBDA_ACTION.EVENT_SENDTO=0.5
LAMBDA_ACTION.EVENT_WRITE=0.5

RHO_ACTION.EVENT_CLONE=0.2
RHO_ACTION.EVENT_CONNECT=0.2
RHO_ACTION.EVENT_EXECUTE=0.2
RHO_ACTION.EVENT_OPEN=0.05
RHO_ACTION.EVENT_READ=0.05
RHO_ACTION.EVENT_RECVFROM=0.05
RHO_ACTION.EVENT_RECVMSG=0.05
RHO_ACTION.EVENT_SENDMSG=0.2
RHO_ACTION.EVENT_SENDTO=0.2
RHO_ACTION.EVENT_WRITE=0.2

SRC_TYPE_SCALE.process=1.0
SRC_TYPE_SCALE.file=0.3
SRC_TYPE_SCALE.netflow=0.3
SRC_TYPE_SCALE.unknown=0.1

SSPM_UPDATE_GATE_MODE=none / quantile
SSPM_UPDATE_GATE_QUANTILE=0.95
SSPM_UPDATE_GATE_Q_MIN=0.05
SSPM_UPDATE_GATE_ETA=1.0

SSPM_RESIDUAL_SCORE_MODE=legacy / raw_mse / var_calibrated
SSPM_RESIDUAL_CALIBRATION=none / action_diag
SSPM_RESIDUAL_ALPHA_COS=1.0
SSPM_RESIDUAL_BETA_VAR=0.25
SSPM_RESIDUAL_VAR_EPS=1e-6

REAL_DIAG_GAMMA_MIN=1e-4
REAL_DIAG_GAMMA_MAX=1.0

S4D_DT_MIN=0.001
S4D_DT_MAX=0.1
S4D_A_REAL_INIT=0.5
S4D_A_IMAG_INIT=pi_arange
S4D_A_REAL_LEARNABLE=1
S4D_A_IMAG_LEARNABLE=0
S4D_DT_LEARNABLE=1
S4D_B_IN_LEARNABLE=1
S4D_C_READ_LEARNABLE=1
```

---

## 17. 建议新增/修改文件

新增：

```text
scripts/tflr_light/sspm_state_models.py
scripts/tflr_light/sspm_state_memory.py
scripts/tflr_light/sspm_calibration.py
scripts/tflr_light/sspm_simple_gates.py
scripts/run/run_sspm_ablation_e3.sh
scripts/run/pack_sspm_experiment.sh
scripts/run/sync_sspm_to_server.sh
scripts/run/check_remote_sspm_env.sh
scripts/run/collect_sspm_results.sh
```

修改：

```text
scripts/tflr_light/causal_semantics_slim.py
scripts/tflr_light/lowrank_slim.py
configs/process_semantics.yaml
scripts/run/run_causal_semantics_slim_e3_full.sh
```

模块职责：

```text
sspm_state_models.py:
    ema_fixed / real_diag_learnable / s4d_complex_node

sspm_state_memory.py:
    bounded / probationary / LRU 状态表

sspm_simple_gates.py:
    LAMBDA_ACTION / RHO_ACTION / SRC_TYPE_SCALE
    lambda_t / rho_t

sspm_calibration.py:
    q_t threshold
    residual variance calibration

lowrank_slim.py:
    low-rank predictor and loss

causal_semantics_slim.py:
    streaming orchestration
```

---

## 18. S4D-node 实现伪代码

```python
class S4DNodeMemory(nn.Module):
    def __init__(self, target_dim=64, state_dim=64):
        super().__init__()
        assert target_dim == 64
        assert state_dim == 64
        self.num_modes = 32

        self.log_A_real = nn.Parameter(torch.log(0.5 * torch.ones(self.num_modes)))
        self.A_imag = nn.Parameter(math.pi * torch.arange(self.num_modes), requires_grad=False)

        log_dt = torch.empty(self.num_modes).uniform_(math.log(0.001), math.log(0.1))
        self.log_dt = nn.Parameter(log_dt)

        B = torch.randn(self.num_modes, target_dim, dtype=torch.cfloat) * 0.02
        self.B_in = nn.Parameter(torch.view_as_real(B))

        C = torch.randn(target_dim, self.num_modes, dtype=torch.cfloat) * 0.02
        self.C_read = nn.Parameter(torch.view_as_real(C))

    def _complex_params(self):
        A = -torch.exp(self.log_A_real) + 1j * self.A_imag
        dt = torch.exp(self.log_dt)
        dtA = dt * A
        Abar = torch.exp(dtA)
        phi = (torch.exp(dtA) - 1.0) / A
        B_in = torch.view_as_complex(self.B_in)
        C_read = torch.view_as_complex(self.C_read)
        return Abar, phi, B_in, C_read

    def read(self, x_real):
        x = torch.view_as_complex(x_real.reshape(*x_real.shape[:-1], 32, 2).contiguous())
        _, _, _, C_read = self._complex_params()
        h = 2.0 * torch.real(torch.einsum("mn,...n->...m", C_read, x))
        return h

    def step(self, x_real, m_real, q=1.0, scale=1.0):
        x = torch.view_as_complex(x_real.reshape(*x_real.shape[:-1], 32, 2).contiguous())
        Abar, phi, B_in, _ = self._complex_params()
        b = torch.einsum("nf,...f->...n", B_in, m_real.to(B_in.real.dtype))
        x_new = Abar * x + (scale * q) * phi * b
        return torch.view_as_real(x_new).reshape_as(x_real)
```

---

## 19. Profiling 要求

必须输出：

```text
profiling_sspm.raw.csv
```

字段：

```text
event_idx
active_nodes
probationary_nodes
promoted_nodes_total
evicted_active_nodes_total
evicted_probationary_nodes_total
rss_mb
state_memory_mb_est
state_model
state_dim
target_dim
rank
context_mode
context_action_mode
global_context_mode
avg_lambda_t
avg_rho_t
avg_q_t
num_q_suppressed
events_per_sec
```

---


## 20. 无泄漏要求

必须遵守：

```text
1. 不使用 test labels 训练、调参、阈值、q_t、方差校准。
2. 不使用 attack windows。
3. 不使用 full-test ranking。
4. q_t 的 q99 只来自 validation。
5. sigma^2_{a,j} 只来自 validation 良性残差。
6. online node alerts 只能由 online event alerts 累积。
7. raw detail tokenization 只能使用事件流可见字段。
8. ACTION_FAMILIES 不得替代 RAW_ACTION_IDS 进入 SSPM context。
9. LAMBDA_ACTION / RHO_ACTION 必须覆盖全部 10 个 ORTHRUS raw action。
```

---

## 21. 验收标准

### 21.1 功能验收

```text
1. 三种 state_model 均可运行；
2. bounded/probationary_lru 可运行；
3. SSPM context 使用 raw_orthrus10 action one-hot；
4. no_global 默认开启；
5. 简化 lambda_t/rho_t 生效；
6. q_t 可开启/关闭；
7. residual calibration 可开启/关闭；
8. S4D-node 包含 complex A、dt、phi、B_in、C_read、2*Re readout；
9. RAW_ACTION_IDS / LAMBDA_ACTION / RHO_ACTION 覆盖同一组 10 个 action。
```

### 21.2 内存验收

```text
1. active_nodes 不超过 SSPM_ACTIVE_MAX_NODES；
2. probationary_nodes 不超过 SSPM_PROBATIONARY_MAX_NODES；
3. bounded 模式下 RSS 不再无界增长；
4. profiling 能看到 promotion/eviction。
```

### 21.3 检测验收

至少比较：

```text
event TP/FP
node TP/FP
attack chain coverage
early detection position
max RSS
events/sec
10 类 raw action 的 residual score 分布
```

不能只看训练 loss。

---

## 22. 最终一句话任务

请在不破坏当前流式、无泄漏、score-before-update 评估协议的前提下，将 SSPM 改造成固定 target_dim=64、state_dim=64、rank=32 的节点记忆模型，SSPM context 使用 ORTHRUS10 原始 action one-hot，information_flow 继续使用粗 family 方向逻辑；支持 ema_fixed、real_diag_learnable 和尽可能保留原始 S4D 核心机制的 s4d_complex_node；同时实现 bounded/probationary/LRU 状态表、简化 lambda_t/rho_t 传播门控、q_t 异常抑制更新、action-conditioned residual variance calibration，以及跨服务器打包部署和 profiling 支持。