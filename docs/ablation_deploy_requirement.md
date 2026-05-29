# Phase3C 需求文档

## 1. 本轮目标

本轮不是 smoke，不是 1K/10K 小规模测试，而是 **CADETS_E3 全量 Full Run 消融实验**。

需要完成：

```text
1. 在当前服务器启动 CADETS_E3 full run；
2. 跑 E2/E3/E4/E5 与 OFSM 的组合消融；
3. OFSM 输出状态表压缩指标；
4. OFSM 输出真实部署推理 RSS 指标；
5. E5 的 q_t 阈值 Q 改为 validation max；
6. OFSM merge threshold 做 0.85 / 0.90 / 0.95 / 0.98 消融；
7. 打包代码、配置、脚本、文档和 Word2Vec pkl 到另一台服务器；
8. 打包文件中不包含 outputs/results 和历史输出结果。
```

本轮不要做：

```text
ANN / FAISS / HNSW
GPU FFT
修改 residual scoring 主逻辑
训练 S4D 参数
使用 test label 调 threshold
使用 label 参与 OFSM merge
打包数据库密码
打包 outputs/results
```

---

## 2. validation max 的明确要求

旧逻辑：

```text
sspm_update_gate_quantile = 0.99
Q = validation scores 的 99% 分位数
```

新需求：

```text
Q = max(validation update-gate scores)
```

必须新增或启用：

```text
sspm_update_gate_threshold_mode = validation_max
```

当：

```text
sspm_update_gate_threshold_mode = validation_max
```

时：

```text
sspm_update_gate_quantile 不生效。
```

必须在以下文件中记录：

```text
config_effective.yaml
metrics.json
run.log
```

记录字段：

```text
update_gate_threshold_mode = validation_max
update_gate_threshold = max(validation update-gate scores)
```

注意区分两个 validation max：

```text
event_threshold_mode=validation_max:
    用于判断当前事件是否告警。

sspm_update_gate_threshold_mode=validation_max:
    用于计算 q_t，决定异常事件写入状态的强弱。
```

---

## 3. Full Run 公共参数

所有 full run 使用：

```text
dataset = CADETS_E3

max_train_events = 0
max_ref_events   = 0
max_test_events  = 0
```

说明：

```text
max_*_events=0 表示 full scan / unlimited。
```

公共配置：

```text
event_score_mode = res_only
event_threshold_mode = validation_max

state_memory_mode = bounded
sspm_state_memory_policy = probationary_lru

sspm_context_mode = with_action
sspm_context_action_mode = raw_orthrus10
sspm_global_context_mode = no_global

sspm_target_dim = 64
sspm_state_dim  = 64
rank = 32

semantic_embedding_method = word2vec
word2vec_window = 3

pretrained_residual_embedder_path =
outputs/models/residual_word2vec/CADETS_E3_RAW_DETAIL_RULES_V1_LATENT64_word2vec_window3.pkl

progress_interval_events = 100000
print_summary = true
RSS_PROFILE_MODE = deploy_light
```

---

## 4. 需要运行的 13 组 Full Run

### 4.1 实际运行列表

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

共 13 组 full run。

### 4.2 对照关系

E2 方法消融：

```text
E2_NONE
E2_OFSM_TIME_DOMAIN_T098
E2_OFSM_RANDOM
E2_OFSM_FOURIER_T085
E2_OFSM_FOURIER_T090
E2_OFSM_FOURIER_T095
E2_OFSM_FOURIER_T098
```

E2/E3/E4/E5 主模型消融：

```text
E2_NONE vs E2_OFSM_FOURIER_T098
E3_NONE vs E3_OFSM_FOURIER_T098
E4_NONE vs E4_OFSM_FOURIER_T098
E5_NONE vs E5_OFSM_FOURIER_T098
```

Threshold 消融：

```text
E2_OFSM_FOURIER_T085
E2_OFSM_FOURIER_T090
E2_OFSM_FOURIER_T095
E2_OFSM_FOURIER_T098
```

---

## 5. E2/E3/E4/E5 配置

### 5.1 E2

```text
sspm_state_model = ema_fixed
sspm_update_gate_mode = none
sspm_residual_score_mode = legacy
sspm_residual_calibration = none
real_diag_train_gamma = false
```

E2 是固定 EMA 状态模型，只训练低秩预测头，不训练状态更新参数。

---

### 5.2 E3

```text
sspm_state_model = real_diag_learnable
sspm_update_gate_mode = none
sspm_residual_score_mode = legacy
sspm_residual_calibration = none

real_diag_train_gamma = true
real_diag_gamma_lr = 0.001
real_diag_gamma_weight_decay = 0.0
real_diag_gamma_grad_clip = 1.0
real_diag_sensitivity_mode = online_stop_message
real_diag_gamma_min = 1e-4
real_diag_gamma_max = 1.0
real_diag_max_sensitivity_nodes = 500000
```

要求：

```text
1. E3 使用 streaming train path；
2. 训练 W1/W2/b + theta/gamma；
3. validation/test 不维护 sensitivity；
4. validation/test 不更新 gamma。
```

E3 的目的：验证可学习对角状态衰减参数是否优于固定 EMA。

---

### 5.3 E4

```text
sspm_state_model = s4d_complex_node
sspm_update_gate_mode = none
sspm_residual_score_mode = legacy
sspm_residual_calibration = none
real_diag_train_gamma = false
```

要求：

```text
1. S4D 参数固定；
2. 不训练 A/log_dt/B_in/C_read；
3. 只训练低秩预测头。
```

E4 的目的：验证 S4D-style 复数状态记忆是否优于 EMA 状态记忆。

---

### 5.4 E5

```text
sspm_state_model = ema_fixed

sspm_update_gate_mode = quantile
sspm_update_gate_threshold_mode = validation_max
sspm_update_gate_q_min = 0.05
sspm_update_gate_eta = 1.0

sspm_residual_score_mode = var_calibrated
sspm_residual_calibration = action_diag
sspm_residual_calibration_min_count = 100

real_diag_train_gamma = false
```

要求：

```text
1. validation two-pass 拟合 action_diag variance；
2. q_t 的 Q 使用 validation max；
3. q_t 只在 test/online state update 生效；
4. event threshold 使用 validation_max。
```

---

## 6. OFSM 配置

### 6.1 none

```text
sspm_state_merge_mode = none
```

### 6.2 online_fourier

```text
sspm_state_merge_mode = online_fourier
sspm_state_merge_threshold = 0.85 / 0.90 / 0.95 / 0.98
sspm_state_merge_trunc_ratio = 0.50
sspm_state_merge_use_rfft = 1
sspm_state_merge_use_real_only = 1
sspm_state_merge_normalize = l2
sspm_state_merge_eps = 1e-8
state_merge_scope = same_type
```

固定关系：

```text
state_dim = 64
rfft_bins = 33
low_bins = 17
```

### 6.3 online_time_domain

```text
sspm_state_merge_mode = online_time_domain
sspm_state_merge_threshold = 0.98
sspm_state_merge_normalize = l2
state_merge_scope = same_type
```

### 6.4 random

```text
sspm_state_merge_mode = random
sspm_state_merge_random_prob = 0.02
sspm_state_merge_random_seed = 0
state_merge_scope = same_type
```

---

## 7. RSS 统计标准

### 7.1 官方 RSS 指标

本轮官方 RSS 只统计：

```text
真实部署推理阶段 detector 进程 RSS 峰值。
```

字段：

```text
deploy_rss_valid
deploy_infer_rss_peak_mb
deploy_infer_rss_final_mb
deploy_infer_events_per_sec
```

### 7.2 不计入官方 RSS 的内容

以下内容不计入部署 RSS：

```text
PostgreSQL 全量读取 buffer
DB cursor / fetch buffer
训练阶段内存
validation two-pass 统计阶段内存
大量分析 CSV 输出开销
online_event_alerts.raw.csv 写入开销
alert_feature_dump.csv 写入开销
fp_tp_categorical_lift.csv 写入开销
fp_tp_numeric_summary.csv 写入开销
ofsm_alert_merge_analysis.csv 写入开销
strict / relaxed 离线评估内存
label attach 内存
历史 outputs/results 文件
```

### 7.3 真实部署轻量推理流程

部署 RSS 只覆盖以下流程：

```text
日志事件一条一条进入
residual embedding encode
读取 src/dst 状态
模型预测 z_hat
计算 event_score
判断事件告警
更新 node pool
更新 src/dst 状态
OFSM copy-on-write / merge
输出轻量事件告警和节点告警
```

### 7.4 deploy_light 模式

新增或完善：

```text
RSS_PROFILE_MODE = deploy_light
```

或等价 CLI：

```text
--rss_profile_mode deploy_light
```

`deploy_light` 要求：

```text
1. 不把 test events 全量加载进内存；
2. 不生成大规模分析 CSV；
3. 只保留轻量在线输出；
4. 以流式方式处理事件；
5. 测量 detector 进程自身 RSS 峰值；
6. 如果 DB producer 与 detector 无法剥离，必须设置 deploy_rss_valid=false。
```

### 7.5 deploy_light 只输出

```text
metrics.json
config_effective.yaml
run.log
online_event_alerts.csv
online_node_alerts.csv
state_merge_profile.csv
ofsm_deploy_rss_summary.csv
```

### 7.6 deploy_light 默认关闭以下输出

```text
online_event_alerts.raw.csv
state_merge_diagnostics.csv
alert_feature_dump.csv
fp_tp_categorical_lift.csv
fp_tp_numeric_summary.csv
ofsm_alert_merge_analysis.csv
```

如果代码中仍有这些输出，必须提供开关关闭：

```text
write_raw_alerts = false
write_analysis_outputs = false
sspm_state_merge_write_diagnostics = false
```

### 7.7 analysis RSS 与 deploy RSS 必须区分

允许保留：

```text
analysis_rss_peak_mb
analysis_rss_final_mb
```

但主表和论文使用：

```text
deploy_infer_rss_peak_mb
deploy_infer_rss_final_mb
```

如果某组 run 没有有效 deploy RSS：

```text
deploy_rss_valid = false
```

---

## 8. 状态表压缩指标

每组 run 必须输出：

```text
logical_node_count
num_singleton_states
num_clusters
num_clustered_nodes
num_physical_states
compression_ratio

state_dim
state_dtype
estimated_state_mb_no_merge
estimated_state_mb_after_merge
estimated_state_mb_saved
```

计算：

```text
num_physical_states =
num_singleton_states + num_clusters

compression_ratio =
logical_node_count / max(num_physical_states, 1)

estimated_state_mb_no_merge =
logical_node_count * state_dim * 4 / 1024 / 1024

estimated_state_mb_after_merge =
num_physical_states * state_dim * 4 / 1024 / 1024

estimated_state_mb_saved =
estimated_state_mb_no_merge - estimated_state_mb_after_merge
```

说明：

```text
estimated_state_mb_saved 是状态向量本体理论节省；
deploy_infer_rss_peak_mb 是真实部署推理 RSS；
二者必须同时输出，但不要求数值一致。
```

---

## 9. 汇总 CSV

必须生成：

```text
ofsm_ablation_e2_comparison.csv
ofsm_model_ablation_comparison.csv
ofsm_threshold_e2_comparison.csv
```

### 9.1 ofsm_ablation_e2_comparison.csv

包含：

```text
E2_NONE
E2_OFSM_TIME_DOMAIN_T098
E2_OFSM_RANDOM
E2_OFSM_FOURIER_T085
E2_OFSM_FOURIER_T090
E2_OFSM_FOURIER_T095
E2_OFSM_FOURIER_T098
```

baseline：

```text
E2_NONE
```

### 9.2 ofsm_model_ablation_comparison.csv

包含：

```text
E2_NONE
E2_OFSM_FOURIER_T098
E3_NONE
E3_OFSM_FOURIER_T098
E4_NONE
E4_OFSM_FOURIER_T098
E5_NONE
E5_OFSM_FOURIER_T098
```

baseline：

```text
每个模型自己的 NONE。
```

### 9.3 ofsm_threshold_e2_comparison.csv

包含：

```text
E2_OFSM_FOURIER_T085
E2_OFSM_FOURIER_T090
E2_OFSM_FOURIER_T095
E2_OFSM_FOURIER_T098
```

baseline：

```text
E2_NONE
```

### 9.4 汇总字段

三个 CSV 至少包含：

```text
run_name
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
num_singleton_states
num_clusters
num_clustered_nodes
compression_ratio

estimated_state_mb_no_merge
estimated_state_mb_after_merge
estimated_state_mb_saved

baseline_run_name
baseline_deploy_infer_rss_peak_mb
deploy_rss_peak_saved_mb
deploy_rss_peak_saved_pct

baseline_num_physical_states
physical_states_saved
physical_states_saved_pct
```

---

## 10. Full Run 脚本

新增或完善：

```text
scripts/run/run_cadets_e3_ofsm_ablation_full.sh
```

必须支持：

```text
RUN_ONLY=E2_NONE
RUN_ONLY=E2_OFSM_TIME_DOMAIN_T098
RUN_ONLY=E2_OFSM_RANDOM
RUN_ONLY=E2_OFSM_FOURIER_T085
RUN_ONLY=E2_OFSM_FOURIER_T090
RUN_ONLY=E2_OFSM_FOURIER_T095
RUN_ONLY=E2_OFSM_FOURIER_T098
RUN_ONLY=E3_NONE
RUN_ONLY=E3_OFSM_FOURIER_T098
RUN_ONLY=E4_NONE
RUN_ONLY=E4_OFSM_FOURIER_T098
RUN_ONLY=E5_NONE
RUN_ONLY=E5_OFSM_FOURIER_T098
RUN_ONLY=ALL
```

脚本要求：

```text
1. 默认 full：max_train_events=0, max_ref_events=0, max_test_events=0；
2. 显式 event_threshold_mode=validation_max；
3. E5 显式 sspm_update_gate_threshold_mode=validation_max；
4. 支持 RSS_PROFILE_MODE=deploy_light；
5. 不硬编码数据库密码；
6. 不打印数据库密码。
```

---

## 11. 当前服务器 nohup 启动

实现完成后，直接在当前服务器启动 full run。

启动命令：

```bash
mkdir -p outputs/results/nohup_logs

nohup bash -c '
  export RUN_ONLY=ALL
  export RSS_PROFILE_MODE=deploy_light
  bash scripts/run/run_cadets_e3_ofsm_ablation_full.sh
' > outputs/results/nohup_logs/cadets_e3_ofsm_full_$(date +%Y%m%d_%H%M%S).log 2>&1 &

echo $! > outputs/results/nohup_logs/cadets_e3_ofsm_full.pid
```

最终回复必须给出：

```text
nohup PID
nohup 日志路径
输出结果根目录
```

---

## 12. 跨服务器打包

新增或完善：

```text
scripts/run/pack_ofsm_full_experiment.sh
scripts/run/remote_preflight_ofsm.sh
scripts/run/collect_ofsm_results.sh
dist/README_RUN_OFSM_FULL_ON_REMOTE.md
```

运行 pack 后生成：

```text
dist/ofsm_full_experiment_YYYYMMDD_HHMMSS.tar.gz
dist/ofsm_full_experiment_manifest.txt
dist/README_RUN_OFSM_FULL_ON_REMOTE.md
```

### 12.1 打包内容

只打包：

```text
tflr_light/
scripts/tflr_light/
scripts/run/
configs/
docs/
outputs/models/residual_word2vec/*.pkl
```

### 12.2 禁止打包

```text
outputs/results/
数据库 dump
.env
.git
__pycache__
password / secret / token / key 文件
历史 online_event_alerts / metrics / profiling / csv 输出
```

说明：

```text
outputs 目录中只允许包含 outputs/models/residual_word2vec/*.pkl；
outputs/results 必须排除。
```

### 12.3 README 必须包含

`dist/README_RUN_OFSM_FULL_ON_REMOTE.md` 必须包含：

```text
上传压缩包命令
解压命令
conda/python 环境检查
数据库环境变量设置
remote_preflight_ofsm.sh 运行命令
单组 full run 命令
RUN_ONLY=ALL full run 命令
comparison CSV 生成命令
collect_ofsm_results.sh 收集命令
```

不得写真实密码。

---

## 13. 其他数据集支持

run 脚本必须支持：

```text
DATASET
PRETRAINED_RESIDUAL_EMBEDDER_PATH
```

默认：

```text
DATASET=CADETS_E3
```

示例：

```bash
DATASET=THEIA_E3 \
PRETRAINED_RESIDUAL_EMBEDDER_PATH=outputs/models/residual_word2vec/THEIA_E3_xxx.pkl \
RUN_ONLY=E2_NONE \
RSS_PROFILE_MODE=deploy_light \
bash scripts/run/run_cadets_e3_ofsm_ablation_full.sh
```

如果目标数据集缺少 Word2Vec pkl，必须 fail-fast。

---

## 14. secret-policy 修复

修复两个已知失败：

```text
scripts/run/run_cadets_e3_sspm_e2_e3_e4_e5_full.sh
scripts/run/run_cadets_e3_sspm_fulltrain_valmax.sh
```

要求：

```text
不硬编码密码
不打印密码
不使用测试会误判的 ${CLAD_DB_PASSWORD:-} 写法
保持环境变量语义
相关 tests 通过
```

---

## 15. 允许执行

```text
compileall
unit tests
synthetic smoke
comparison script smoke
pack script dry-run
remote_preflight 本地 dry-run
CADETS_E3 full run
nohup 启动当前服务器 full run
```

---

## 16. 最终回复必须包含

```text
1. 修改文件列表
2. 新增脚本列表
3. 13 组 full run 矩阵
4. 当前服务器 nohup PID
5. nohup 日志路径
6. 每组 run 输出目录
7. ofsm_ablation_e2_comparison.csv 路径
8. ofsm_model_ablation_comparison.csv 路径
9. ofsm_threshold_e2_comparison.csv 路径
10. 每组 compression_ratio
11. 每组 estimated_state_mb_saved
12. 每组 deploy_infer_rss_peak_mb
13. 每组 deploy_rss_peak_saved_mb
14. 每组 event_tp / event_fp
15. pack 包路径
16. manifest 路径
17. README_RUN_OFSM_FULL_ON_REMOTE.md 路径
18. secret-policy 是否修复
19. compileall / unit / smoke / preflight 结果
20. 未完成项及原因
```