# CADETS / FreeBSD 全节点 NLL 与 Residual Semantic 需求文档

## 1. 适用范围

本文档面向 DARPA E3 中的 CADETS 数据集，对应平台为 FreeBSD OS。涉及三类节点：

```text
process_node_table
file_node_table
netflow_node_table
```

与 ClearScope / Android、THEIA / Linux 不同，CADETS 的数据特征是：

```text
1. process_node_table.path 基本为空，process 语义主要来自 cmd。
2. file_node_table.path 大量为空，当前统计中 empty_path = 98.16%。
3. 因此 file path 不适合作为 NLL 或 residual semantic。
4. CADETS 的主语义应以 process cmd + netflow 为核心。
```

---

## 2. 总体目标

采用双通道语义设计：

```text
NLL semantic:
  使用 coarse label，学习泛化分布。

Residual semantic:
  使用 coarse label + 1 个核心 detail token，保留轻量细节语义。

Online state:
  保留 raw cmd / node_id / raw IP / file uuid / hash_id，用于解释和节点追踪。
```

核心约束：

```text
1. Process NLL 只使用 cmd 派生的 coarse label。
2. Process residual 使用 coarse label + 1 个 cmd detail token。
3. File 节点不使用 path semantic。
4. File 节点只保留结构身份，不进入 NLL / residual 语义。
5. Netflow NLL 使用 ip_scope + port_bucket。
6. Netflow residual 可保留 exact IP identity，但不使用 exact port。
```

---

## 3. Process 节点语义

### 3.1 输入字段

使用：

```text
process_node_table.cmd
process_node_table.index_id
process_node_table.node_uuid
```

不使用：

```text
process_node_table.path
```

原因是 CADETS 的 process path 基本为空，不能作为稳定语义来源。

---

## 4. Process NLL Semantic

### 4.1 NLL role 格式

```text
process|freebsd|<cmd_coarse_label>
```

### 4.2 推荐 coarse label

```text
web_service
mail_service
ssh_service
scheduler_service
shell
script_interpreter
file_util
text_util
system_monitor
core_util
memory_util
system_admin
network_util
firewall_util
network_client
package_manager
privilege_util
filesystem_admin
process_control
compression_util
user_interactive
process_other
unknown_process
```

### 4.3 Process coarse label 规则

```python
def classify_freebsd_process_nll(cmd: str) -> str:
    if cmd is None:
        return ""

    c = cmd.strip().lower()
    if not c:
        return ""

    if c in {"nginx", "httpd", "apache"}:
        return "web_service"

    if c in {
        "imapd", "sendmail", "mail",
        "local", "smtpd", "smtp", "proxymap", "cleanup",
        "trivial-rewrite", "anvil", "pickup", "bounce", "postmap"
    }:
        return "mail_service"

    if c.startswith("sshd"):
        return "ssh_service"

    if c in {"cron", "crond", "atrun"}:
        return "scheduler_service"

    if c in {"sh", "bash", "csh", "tcsh", "zsh"}:
        return "shell"

    if c.startswith("python") or c in {"perl", "ruby"}:
        return "script_interpreter"

    if c in {
        "lsof", "head", "tail", "dd", "mv", "cp", "rm", "cat",
        "chmod", "chown", "ln", "unlink", "mkdir", "find", "ls"
    }:
        return "file_util"

    if c in {
        "grep", "egrep", "awk", "nawk", "sed", "sort", "wc",
        "cmp", "tee", "tr", "test", "uniq", "expr", "basename"
    }:
        return "text_util"

    if c in {"top", "vmstat", "ps", "netstat", "sockstat"}:
        return "system_monitor"

    if c in {"date", "sleep", "uname", "id", "whoami", "uptime", "hostname"}:
        return "core_util"

    if c in {"mlock"}:
        return "memory_util"

    if c in {"sysctl", "adjkerntz", "kenv", "dmesg", "newsyslog"}:
        return "system_admin"

    if c in {"route", "ifconfig", "dhclient", "ping"}:
        return "network_util"

    if c in {"pfctl", "ipfw", "ipfstat"}:
        return "firewall_util"

    if c in {"wget", "links"}:
        return "network_client"

    if c in {"pkg"}:
        return "package_manager"

    if c in {"sudo"}:
        return "privilege_util"

    if c in {"mount", "df"}:
        return "filesystem_admin"

    if c in {"kill"}:
        return "process_control"

    if c in {"bzcat", "bzip2", "xz"}:
        return "compression_util"

    if c in {"resizewin", "fortune", "alpine", "screen", "less", "msgs", "tty"}:
        return "user_interactive"

    return "process_other"
```

---

## 5. Process Residual Semantic

### 5.1 Residual 格式

```text
freebsd_cmd_label:<cmd_coarse_label>
freebsd_cmd_detail:<cmd_detail_token>
```

### 5.2 detail token 原则

```text
1. detail token 使用归一化后的 cmd。
2. 只保留命令核心，不保留参数。
3. 不使用 process uuid / hash_id 作为语义 token。
4. 每个 process 节点最多 1 个 detail token。
```

### 5.3 示例

```text
cmd = imapd

NLL:
  process|freebsd|mail_service

Residual:
  freebsd_cmd_label:mail_service
  freebsd_cmd_detail:imapd
```

```text
cmd = smtpd

NLL:
  process|freebsd|mail_service

Residual:
  freebsd_cmd_label:mail_service
  freebsd_cmd_detail:smtpd
```

```text
cmd = lsof

NLL:
  process|freebsd|file_util

Residual:
  freebsd_cmd_label:file_util
  freebsd_cmd_detail:lsof
```

```text
cmd = vmstat

NLL:
  process|freebsd|system_monitor

Residual:
  freebsd_cmd_label:system_monitor
  freebsd_cmd_detail:vmstat
```

```text
cmd = sysctl

NLL:
  process|freebsd|system_admin

Residual:
  freebsd_cmd_label:system_admin
  freebsd_cmd_detail:sysctl
```

```text
cmd = wget

NLL:
  process|freebsd|network_client

Residual:
  freebsd_cmd_label:network_client
  freebsd_cmd_detail:wget
```

```text
cmd = sh

NLL:
  process|freebsd|shell

Residual:
  freebsd_cmd_label:shell
  freebsd_cmd_detail:sh
```

```text
cmd = atrun

NLL:
  process|freebsd|scheduler_service

Residual:
  freebsd_cmd_label:scheduler_service
  freebsd_cmd_detail:atrun
```

---

## 6. File 节点语义

### 6.1 输入字段

```text
file_node_table.path
file_node_table.index_id
file_node_table.node_uuid
file_node_table.hash_id
```

### 6.2 当前数据特征

当前数据库统计结果：

```text
file_node_table total      = 2,303,164
empty_path                 = 2,260,767
empty_pct                  = 98.16%
```

这说明 CADETS 的 file path 基本不可用。如果强行使用 file path 构造语义，会导致：

```text
1. 绝大多数 file 节点都变成 unknown。
2. 少量非空 path 可能形成异常的稀有路径记忆。
3. 不利于与其他数据集保持一致的泛化语义。
4. 容易让 residual 学到 file uuid / hash_id 这类不可泛化身份。
```

### 6.3 File NLL Semantic

默认：

```text
file|freebsd|file_unknown
```

或者：

```text
file|freebsd|generic_file
```

推荐使用：

```text
file|freebsd|file_unknown
```

### 6.4 File Residual Semantic

默认不构造：

```text
freebsd_file_label
freebsd_file_detail
```

也就是说，file 节点不进入 residual semantic text token,如果file是在dst那么示例<src_node_type> <src_coarse> <src_detail><event_action><dst_node_type> 。


---

## 7. Netflow 节点语义

### 7.1 输入字段

```text
netflow_node_table.src_addr
netflow_node_table.src_port
netflow_node_table.dst_addr
netflow_node_table.dst_port
netflow_node_table.index_id
netflow_node_table.node_uuid
```

### 7.2 IP scope

推荐规则：

```text
127.x.x.x                   -> ip_loopback
10.x.x.x                    -> ip_private
192.168.x.x                 -> ip_private
172.16.x.x - 172.31.x.x     -> ip_private
0.x.x.x                     -> ip_zero
128.55.12.x                 -> ip_internal_env
其他                        -> ip_public_or_external
```

注意：

```text
128.55.12.x 是 DARPA 实验环境内部网段，应归为 ip_internal_env，而不是公网。
```

### 7.3 Port bucket

推荐规则：

```text
port <= 0 or missing      -> port_unknown_or_zero
1 <= port <= 1023         -> port_system
1024 <= port <= 49151     -> port_registered
49152 <= port <= 65535    -> port_ephemeral
port > 65535              -> port_invalid
```

### 7.4 Netflow NLL semantic

格式：

```text
net|<ip_scope>|<port_bucket>
```

示例：

```text
200.36.109.214:80

NLL:
  net|ip_public_or_external|port_system
```

```text
128.55.12.10:53

NLL:
  net|ip_internal_env|port_system
```

### 7.5 Netflow Residual semantic

格式：

```text
net_label:<ip_scope>
net_identity:<exact_ip_token>
```

示例：

```text
200.36.109.214

Residual:
  net_label:ip_public_or_external
  net_identity:200_36_109_214
```

```text
128.55.12.10

Residual:
  net_label:ip_internal_env
  net_identity:128_55_12_10
```

### 7.6 Netflow residual 约束

```text
1. 可保留 exact IP identity。
2. 不保留 exact port。
3. exact IP 只能作为 identity channel，不是恶意标签。
4. 风险必须来自 process / netflow / event 行为链和 residual score。
```

---

## 8. 审计 SQL

### 8.1 Process label 分布

```sql
WITH labeled AS (
  SELECT
    index_id,
    cmd,
    CASE
      WHEN cmd IS NULL OR btrim(cmd) = '' THEN 'unknown_process'

      WHEN lower(cmd) IN ('nginx', 'httpd', 'apache') THEN 'web_service'

      WHEN lower(cmd) IN (
        'imapd', 'sendmail', 'mail',
        'local', 'smtpd', 'smtp', 'proxymap', 'cleanup',
        'trivial-rewrite', 'anvil', 'pickup', 'bounce', 'postmap'
      ) THEN 'mail_service'

      WHEN lower(cmd) LIKE 'sshd%' THEN 'ssh_service'
      WHEN lower(cmd) IN ('cron', 'crond', 'atrun') THEN 'scheduler_service'
      WHEN lower(cmd) IN ('sh', 'bash', 'csh', 'tcsh', 'zsh') THEN 'shell'
      WHEN lower(cmd) LIKE 'python%' OR lower(cmd) IN ('perl', 'ruby') THEN 'script_interpreter'

      WHEN lower(cmd) IN (
        'lsof', 'head', 'tail', 'dd', 'mv', 'cp', 'rm', 'cat',
        'chmod', 'chown', 'ln', 'unlink', 'mkdir', 'find', 'ls'
      ) THEN 'file_util'

      WHEN lower(cmd) IN (
        'grep', 'egrep', 'awk', 'nawk', 'sed', 'sort', 'wc',
        'cmp', 'tee', 'tr', 'test', 'uniq', 'expr', 'basename'
      ) THEN 'text_util'

      WHEN lower(cmd) IN ('top', 'vmstat', 'ps', 'netstat', 'sockstat') THEN 'system_monitor'
      WHEN lower(cmd) IN ('date', 'sleep', 'uname', 'id', 'whoami', 'uptime', 'hostname') THEN 'core_util'
      WHEN lower(cmd) IN ('mlock') THEN 'memory_util'
      WHEN lower(cmd) IN ('sysctl', 'adjkerntz', 'kenv', 'dmesg', 'newsyslog') THEN 'system_admin'
      WHEN lower(cmd) IN ('route', 'ifconfig', 'dhclient', 'ping') THEN 'network_util'
      WHEN lower(cmd) IN ('pfctl', 'ipfw', 'ipfstat') THEN 'firewall_util'
      WHEN lower(cmd) IN ('wget', 'links') THEN 'network_client'
      WHEN lower(cmd) IN ('pkg') THEN 'package_manager'
      WHEN lower(cmd) IN ('sudo') THEN 'privilege_util'
      WHEN lower(cmd) IN ('mount', 'df') THEN 'filesystem_admin'
      WHEN lower(cmd) IN ('kill') THEN 'process_control'
      WHEN lower(cmd) IN ('bzcat', 'bzip2', 'xz') THEN 'compression_util'
      WHEN lower(cmd) IN ('resizewin', 'fortune', 'alpine', 'screen', 'less', 'msgs', 'tty') THEN 'user_interactive'

      ELSE 'process_other'
    END AS process_label
  FROM process_node_table
),
total AS (
  SELECT COUNT(*) AS n FROM labeled
)
SELECT
  process_label,
  COUNT(*) AS cnt,
  ROUND(COUNT(*) * 100.0 / (SELECT n FROM total), 2) AS pct
FROM labeled
GROUP BY process_label
ORDER BY cnt DESC;
```

### 8.2 Process other 样例

```sql
WITH labeled AS (
  SELECT
    index_id,
    cmd,
    CASE
      WHEN cmd IS NULL OR btrim(cmd) = '' THEN 'unknown_process'
      WHEN lower(cmd) IN ('nginx', 'httpd', 'apache') THEN 'web_service'
      WHEN lower(cmd) IN (
        'imapd', 'sendmail', 'mail',
        'local', 'smtpd', 'smtp', 'proxymap', 'cleanup',
        'trivial-rewrite', 'anvil', 'pickup', 'bounce', 'postmap'
      ) THEN 'mail_service'
      WHEN lower(cmd) LIKE 'sshd%' THEN 'ssh_service'
      WHEN lower(cmd) IN ('cron', 'crond', 'atrun') THEN 'scheduler_service'
      WHEN lower(cmd) IN ('sh', 'bash', 'csh', 'tcsh', 'zsh') THEN 'shell'
      WHEN lower(cmd) LIKE 'python%' OR lower(cmd) IN ('perl', 'ruby') THEN 'script_interpreter'
      WHEN lower(cmd) IN (
        'lsof', 'head', 'tail', 'dd', 'mv', 'cp', 'rm', 'cat',
        'chmod', 'chown', 'ln', 'unlink', 'mkdir', 'find', 'ls'
      ) THEN 'file_util'
      WHEN lower(cmd) IN (
        'grep', 'egrep', 'awk', 'nawk', 'sed', 'sort', 'wc',
        'cmp', 'tee', 'tr', 'test', 'uniq', 'expr', 'basename'
      ) THEN 'text_util'
      WHEN lower(cmd) IN ('top', 'vmstat', 'ps', 'netstat', 'sockstat') THEN 'system_monitor'
      WHEN lower(cmd) IN ('date', 'sleep', 'uname', 'id', 'whoami', 'uptime', 'hostname') THEN 'core_util'
      WHEN lower(cmd) IN ('mlock') THEN 'memory_util'
      WHEN lower(cmd) IN ('sysctl', 'adjkerntz', 'kenv', 'dmesg', 'newsyslog') THEN 'system_admin'
      WHEN lower(cmd) IN ('route', 'ifconfig', 'dhclient', 'ping') THEN 'network_util'
      WHEN lower(cmd) IN ('pfctl', 'ipfw', 'ipfstat') THEN 'firewall_util'
      WHEN lower(cmd) IN ('wget', 'links') THEN 'network_client'
      WHEN lower(cmd) IN ('pkg') THEN 'package_manager'
      WHEN lower(cmd) IN ('sudo') THEN 'privilege_util'
      WHEN lower(cmd) IN ('mount', 'df') THEN 'filesystem_admin'
      WHEN lower(cmd) IN ('kill') THEN 'process_control'
      WHEN lower(cmd) IN ('bzcat', 'bzip2', 'xz') THEN 'compression_util'
      WHEN lower(cmd) IN ('resizewin', 'fortune', 'alpine', 'screen', 'less', 'msgs', 'tty') THEN 'user_interactive'
      ELSE 'process_other'
    END AS process_label
  FROM process_node_table
)
SELECT cmd, COUNT(*) AS cnt
FROM labeled
WHERE process_label = 'process_other'
GROUP BY cmd
ORDER BY cnt DESC, cmd
LIMIT 100;
```

### 8.3 File path 缺失率

```sql
SELECT
  COUNT(*) AS total,
  SUM(CASE WHEN path IS NULL OR btrim(path) = '' THEN 1 ELSE 0 END) AS empty_path,
  ROUND(
    SUM(CASE WHEN path IS NULL OR btrim(path) = '' THEN 1 ELSE 0 END) * 100.0 / COUNT(*),
    2
  ) AS empty_pct
FROM file_node_table;
```

### 8.4 Netflow scope 分布，注意端口字段可能是 varchar

```sql
WITH norm AS (
  SELECT
    index_id,
    src_addr,
    src_port,
    dst_addr,
    dst_port,
    CASE
      WHEN dst_port IS NOT NULL AND dst_port ~ '^[0-9]+$'
      THEN dst_port::int
      ELSE NULL
    END AS dst_port_i
  FROM netflow_node_table
),
labeled AS (
  SELECT
    index_id,
    CASE
      WHEN dst_addr IS NULL OR dst_addr IN ('0', '0.0.0.0', '::', 'NA') THEN 'ip_unknown_or_zero'
      WHEN dst_addr LIKE '127.%' THEN 'ip_loopback'
      WHEN dst_addr LIKE '0.%' THEN 'ip_zero'
      WHEN dst_addr LIKE '10.%' THEN 'ip_private'
      WHEN dst_addr LIKE '192.168.%' THEN 'ip_private'
      WHEN dst_addr ~ '^172\.[0-9]+\.'
        AND split_part(dst_addr, '.', 2)::int BETWEEN 16 AND 31 THEN 'ip_private'
      WHEN dst_addr LIKE '128.55.12.%' THEN 'ip_internal_env'
      ELSE 'ip_public_or_external'
    END AS dst_ip_scope,
    CASE
      WHEN dst_port_i IS NULL OR dst_port_i <= 0 THEN 'port_unknown_or_zero'
      WHEN dst_port_i BETWEEN 1 AND 1023 THEN 'port_system'
      WHEN dst_port_i BETWEEN 1024 AND 49151 THEN 'port_registered'
      WHEN dst_port_i BETWEEN 49152 AND 65535 THEN 'port_ephemeral'
      ELSE 'port_invalid'
    END AS dst_port_bucket
  FROM norm
)
SELECT
  dst_ip_scope,
  dst_port_bucket,
  COUNT(*) AS cnt
FROM labeled
GROUP BY dst_ip_scope, dst_port_bucket
ORDER BY cnt DESC;
```

---

## 9. 设计总结

```text
CADETS 是 FreeBSD provenance 数据。
Process 节点 path 基本不可用，因此 process 语义只看 cmd。
File 节点 path 缺失率为 98.16%，因此 file 不进入 NLL / residual semantic。
Netflow 节点继续使用 ip_scope + port_bucket，residual 可保留 exact IP identity。
NLL 负责泛化分布，residual 保留轻量身份，online state 负责结构追踪和解释。
```

