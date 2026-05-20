# Linux / THEIA 全节点 NLL 与 Residual Semantic 需求文档

## 1. 适用范围

本文档面向 Linux OS provenance 数据集，当前重点是 `THEIA_E3`，涉及三类节点：

```text
process_node_table
file_node_table
netflow_node_table
```

该规则不直接复用 ClearScope / Android 的 `com.android.*`、`/data/data/<package>/` 语义，而是基于 Linux 的 `process cmd`、`file path` 和 `netflow dst_addr / dst_port` 构造统一的 NLL 与 residual semantic。

---

## 2. 总体目标

采用双通道语义设计：

```text
NLL semantic:
  使用 coarse label，学习泛化分布。

Residual semantic:
  使用 coarse label + 1 个核心 detail token，保留轻量细节语义。


核心约束：

```text
1. NLL 不使用完整命令行、完整文件路径、完整 IP。
2. Residual detail 不包含 PID、随机编号、完整 path。
3. Netflow exact IP 只能作为 identity channel，不作为恶意标签。
4. 128.55.12.x 必须作为实验内部网段 ip_internal_env。
```

---

## 3. Process 节点语义

### 3.1 设计原则

为保持不同 OS / 不同 TA1 采集器之间的一致性，process 主语义优先只看：

```text
process_node_table.cmd
```

原因：

```text
1. 并非每个 OS / 数据源都能稳定提供 process path。
2. 同一进程可能出现 path 与 cmd 不一致。
3. 如果 NLL 直接使用完整 path，会把同一类进程行为拆散，增加噪声。
```

因此：

```text
Process NLL:
  只使用 cmd 派生出的 coarse label。

Process residual:
  使用 cmd 派生出的 coarse label + 1 个 detail token。


如果 `cmd` 缺失，可 fallback 到 `path` 的 basename，但 fallback 结果只用于补全，不应成为默认主规则。

---

### 3.2 Process NLL role

格式：

```text
process|linux|<process_coarse_label>
```

推荐 coarse label：

```text
shell
browser
mail_client
ssh_service
package_manager
core_util
session_service
desktop_env
update_notifier
audio_service
database_process
browser_helper
system_user_bin
system_helper
core_binary
process_other
unknown_process
```

### 3.3 Process coarse label 规则

```python
def classify_linux_process_nll(cmd: str) -> str:
    if cmd is None:
        return ""

    c = cmd.strip().lower()
    if not c:
        return ""

    if re.search(r"(^|/|-)(bash|dash|sh|zsh|csh|tcsh)(\s|$)", c):
        return "shell"

    if "firefox" in c or "mozilla" in c:
        return "browser"

    if "thunderbird" in c:
        return "mail_client"

    if c.startswith("sshd") or "/sshd" in c:
        return "ssh_service"

    if c.startswith("apt-config") or c.startswith("apt-get") or c.startswith("apt ") or "dpkg" in c:
        return "package_manager"

    if c.startswith("stat ") or c.startswith("uname") or c.startswith("grep ") or c.startswith("sed ") or c.startswith("date "):
        return "core_util"

    if "console-kit-daemon" in c:
        return "session_service"

    if c == "fluxbox" or "fluxbox" in c:
        return "desktop_env"

    if "update-notifier" in c or "update-motd" in c:
        return "update_notifier"

    if "pulseaudio" in c or "gconf-helper" in c:
        return "audio_service"

    if "postgres" in c or "psql" in c:
        return "database_process"

    if "chromium" in c:
        return "browser_helper"

    if c.startswith("/usr/bin/"):
        return "system_user_bin"

    if c.startswith("/usr/lib/"):
        return "system_helper"

    if c.startswith("/bin/"):
        return "core_binary"

    return "process_other"
```

### 3.4 Process residual semantic

格式：

```text
linux_cmd_label:<process_coarse_label>
linux_cmd_detail:<detail_token>
```

示例：

```text
cmd = /usr/bin/firefox
NLL:
  process|linux|browser
Residual:
  linux_cmd_label:browser
  linux_cmd_detail:firefox

cmd = -bash
NLL:
  process|linux|shell
Residual:
  linux_cmd_label:shell
  linux_cmd_detail:bash

cmd = /bin/sh /usr/lib/update-notifier/update-motd-fsck-at-reboot
NLL:
  process|linux|shell
Residual:
  linux_cmd_label:shell
  linux_cmd_detail:update_motd

cmd = /usr/sbin/sshd -D
NLL:
  process|linux|ssh_service
Residual:
  linux_cmd_label:ssh_service
  linux_cmd_detail:sshd

cmd = apt-config shell StateDir Dir::State
NLL:
  process|linux|package_manager
Residual:
  linux_cmd_label:package_manager
  linux_cmd_detail:apt_config

cmd = stat -c %Y /var/lib/apt/lists/...
NLL:
  process|linux|core_util
Residual:
  linux_cmd_label:core_util
  linux_cmd_detail:stat

cmd = /usr/sbin/console-kit-daemon --no-daemon
NLL:
  process|linux|session_service
Residual:
  linux_cmd_label:session_service
  linux_cmd_detail:console_kit

cmd = fluxbox
NLL:
  process|linux|desktop_env
Residual:
  linux_cmd_label:desktop_env
  linux_cmd_detail:fluxbox
```

detail token 只保留命令核心，不保留完整参数。

---

## 4. File 节点 NLL coarse label

### 4.1 File NLL role

格式：

```text
file|linux|<file_coarse_label>
```

### 4.2 File coarse label

推荐 label：

```text
filesystem_root
linux_root_dir
proc_cmdline
proc_file
pseudo_proc_file
browser_cache_file
browser_profile_file
user_download_file
user_source_or_dev_file
user_home_file
shared_memory_file
runtime_state_file
tmp_file
replay_log_file
database_state_file
system_cache_file
system_log_file
var_state_file
system_config_file
native_library_file
system_binary_file
system_library_file
system_share_file
usr_file
core_binary_file
core_library_file
system_sbin_file
device_file
sysfs_file
root_home_file
boot_file
relative_or_special_file
unknown_file
file_other
```

### 4.3 File coarse label 规则

```python
def classify_linux_file_nll(path: str) -> str:
    if path is None:
        return ""

    path = path.strip()
    if not path:
        return ""

    p = path.lower()

    if path == "/":
        return "filesystem_root"

    if path in {
        "/bin", "/boot", "/cdrom", "/data", "/dev", "/etc",
        "/lib", "/lost+found", "/proc", "/root", "/sbin",
        "/tmp", "/usr", "/var", "/home", "/run"
    }:
        return "linux_root_dir"

    if re.match(r"^/proc/[0-9]+/cmdline$", path):
        return "proc_cmdline"

    if re.match(r"^/proc/[0-9]+(/|$)", path):
        return "proc_file"

    if path.startswith("/proc/"):
        return "proc_file"

    if re.match(r"^/[0-9]+(/|$)", path):
        return "pseudo_proc_file"

    if path.startswith("/home/admin/.cache/mozilla/"):
        return "browser_cache_file"

    if path.startswith("/home/admin/.mozilla/"):
        return "browser_profile_file"

    if path.startswith("/home/admin/Downloads/"):
        return "user_download_file"

    if path.startswith("/home/admin/Qt"):
        return "user_source_or_dev_file"

    if path.startswith("/home/theia/"):
        return "user_source_or_dev_file"

    if path.startswith("/home/admin/") or path.startswith("/home/"):
        return "user_home_file"

    if path.startswith("/run/shm/"):
        return "shared_memory_file"

    if path.startswith("/run/"):
        return "runtime_state_file"

    if path.startswith("/tmp/"):
        return "tmp_file"

    if path.startswith("/data/replay_logdb/"):
        return "replay_log_file"

    if path.startswith("/var/lib/postgresql/"):
        return "database_state_file"

    if path.startswith("/var/cache/"):
        return "system_cache_file"

    if path.startswith("/var/log/"):
        return "system_log_file"

    if path.startswith("/var/"):
        return "var_state_file"

    if path.startswith("/etc/"):
        return "system_config_file"

    if p.endswith(".so"):
        return "native_library_file"

    if path.startswith("/usr/bin/"):
        return "system_binary_file"

    if path.startswith("/usr/lib/"):
        return "system_library_file"

    if path.startswith("/usr/share/"):
        return "system_share_file"

    if path.startswith("/usr/"):
        return "usr_file"

    if path.startswith("/bin/"):
        return "core_binary_file"

    if path.startswith("/lib/"):
        return "core_library_file"

    if path.startswith("/sbin/"):
        return "system_sbin_file"

    if path.startswith("/dev/"):
        return "device_file"

    if path.startswith("/sys/"):
        return "sysfs_file"

    if path.startswith("/root/"):
        return "root_home_file"

    if path.startswith("/boot/"):
        return "boot_file"

    if not path.startswith("/"):
        return "relative_or_special_file"

    return "file_other"
```

---

## 5. File 节点 Residual detail 规则

### 5.1 格式

```text
linux_file_label:<file_coarse_label>
linux_file_detail:<detail_token>
```

### 5.2 规则原则

```text
1. detail token 只表达 coarse label 内部的核心差异。
2. 不重复 coarse label。
3. 不保留 PID、随机 ID、完整文件名哈希、完整 path。
4. 每个 file 节点最多 1 个 detail token。
```

### 5.3 完整 detail 示例表

| coarse label               | detail token 规则         | 示例                                                         |
| -------------------------- | ------------------------- | ------------------------------------------------------------ |
| `filesystem_root`          | 固定 `root`               | `/` -> `root`                                                |
| `linux_root_dir`           | root 名 + `_root`         | `/bin` -> `bin_root`; `/etc` -> `etc_root`; `/proc` -> `proc_root`; `/var` -> `var_root` |
| `proc_cmdline`             | 固定 `cmdline`            | `/proc/25614/cmdline` -> `cmdline`                           |
| `proc_file`                | `/proc/<pid>/` 后核心对象 | `/proc/15532/stat` -> `stat`; `/proc/6897/maps` -> `maps`; `/proc/1558/auxv` -> `auxv`; `/proc/1234/fd/5` -> `fd`; `/proc/1234/task/1234/maps` -> `task_maps`; `/proc/1234/oom_adj` -> `oom_adj`; `/proc/1234/oom_score_adj` -> `oom_score_adj`; `/proc/1234/environ` -> `environ`; `/proc/1234/status` -> `status`; `/proc/1234/mounts` -> `mounts`; `/proc/1234/mountinfo` -> `mountinfo` |
| `pseudo_proc_file`         | 伪 proc 类路径            | `/18598/...` -> `pseudo_proc`                                |
| `browser_cache_file`       | Mozilla cache 内部类型    | `cache2/entries` -> `cache2_entries`; `safebrowsing` -> `safebrowsing_cache`; `sessionstore` -> `sessionstore`; `xulstore` -> `xulstore`; `prefs.js` -> `prefs`; 其他 -> `mozilla_other` |
| `browser_profile_file`     | Firefox profile 状态      | `sessionCheckpoints.json.tmp` -> `session_checkpoints`; `sessionstore` -> `sessionstore`; `xulstore` -> `xulstore`; `prefs.js` -> `prefs`; 其他 -> `profile_file` |
| `user_download_file`       | 用户下载文件              | `/home/admin/Downloads/firefox/firefox` -> `firefox_download`; 其他 -> `download_file` |
| `user_source_or_dev_file`  | 开发源码/工程文件         | `/home/admin/Qt5.10.1/...` -> `qt_source`; `/home/theia/.../linux-lts-quantal...` -> `linux_source`; `.cpp` -> `cpp_source`; `.qml` -> `qml_source`; 其他 -> `dev_source` |
| `user_home_file`           | 用户 home 下普通文件      | `/home/admin/...` -> `home_file`                             |
| `shared_memory_file`       | `/run/shm` 共享内存       | `/run/shm/org.chromium.*` -> `chromium_shm`; 其他 -> `shm_other` |
| `runtime_state_file`       | `/run` 运行态文件         | `/run/lock/...` -> `run_lock`; `/run/user/...` -> `run_user`; 其他 -> `runtime_state` |
| `tmp_file`                 | 临时文件                  | `/tmp/...` -> `tmp_file`                                     |
| `replay_log_file`          | replay logdb              | `/data/replay_logdb/rec_29365` -> `replay_record`            |
| `database_state_file`      | PostgreSQL 状态           | `/var/lib/postgresql/.../pg_stat_tmp/pgstat.tmp` -> `postgres_stat_tmp`; 其他 -> `postgres_state` |
| `system_cache_file`        | 系统 cache                | `/var/cache/man/...` -> `man_cache`; `/var/cache/apt/...` -> `apt_cache`; 其他 -> `system_cache` |
| `system_log_file`          | 系统日志                  | `/var/log/upstart/*.log` -> `upstart_log`; 其他 -> `system_log` |
| `var_state_file`           | `/var` 下其他状态         | `/var/lib/...` -> `var_lib`; `/var/run/...` -> `var_run`; 其他 -> `var_state` |
| `system_config_file`       | `/etc` 配置文件           | `/etc/passwd` -> `passwd`; `/etc/group` -> `group`; `/etc/apt/...` -> `apt_config`; 其他 -> `config_file` |
| `native_library_file`      | `.so` 动态库              | `/usr/lib/...so` -> `usr_lib_so`; `/lib/...so` -> `core_lib_so`; 其他 -> `native_lib` |
| `system_binary_file`       | `/usr/bin` 可执行文件     | `/usr/bin/firefox` -> `firefox`; 其他取 basename             |
| `system_library_file`      | `/usr/lib` 文件           | `/usr/lib/...` -> `usr_lib`                                  |
| `system_share_file`        | `/usr/share` 共享资源     | `/usr/share/app-install/...` -> `app_install_share`; 其他 -> `usr_share` |
| `usr_file`                 | `/usr` 其他文件           | 默认 `usr_file`                                              |
| `core_binary_file`         | `/bin` 核心二进制         | `/bin/bash` -> `bash`; `/bin/dash` -> `dash`; 其他取 basename |
| `core_library_file`        | `/lib` 核心库             | 默认 `core_lib`                                              |
| `system_sbin_file`         | `/sbin` 系统管理命令      | 取 basename；默认 `sbin_file`                                |
| `device_file`              | `/dev` 设备文件           | `/dev/null` -> `null_device`; `/dev/urandom` -> `urandom`; 其他 -> `device` |
| `sysfs_file`               | `/sys` 虚拟文件系统       | CPU 相关 -> `cpu_sysfs`; 其他 -> `sysfs`                     |
| `root_home_file`           | `/root` 下文件            | 默认 `root_home`                                             |
| `boot_file`                | `/boot` 下文件            | 默认 `boot_file`                                             |
| `relative_or_special_file` | 相对路径/特殊路径         | 默认 `relative_or_special`                                   |
| `unknown_file`             | 空路径                    | `unknown`                                                    |
| `file_other`               | 兜底                      | `other`                                                      |

---

## 6. Netflow 节点语义

### 6.1 IP scope

推荐规则：

```text
127.x.x.x                   -> ip_loopback
10.x.x.x                    -> ip_private
192.168.x.x                 -> ip_private
172.16.x.x - 172.31.x.x     -> ip_private
0.x.x.x                     -> ip_zero
128.55.12.x                 -> ip_internal_env
其他                        -> ip_public_or_external
```

注意：`128.55.12.x` 是 DARPA 实验内网/环境地址，不能归为公网。

### 6.2 Port bucket

推荐规则：

```text
port <= 0 or missing      -> port_unknown_or_zero
1 <= port <= 1023         -> port_system
1024 <= port <= 49151     -> port_registered
49152 <= port <= 65535    -> port_ephemeral
port > 65535              -> port_invalid
```

### 6.3 Netflow NLL semantic

格式：

```text
net|<ip_scope>|<port_bucket>
```

示例：

```text
128.55.12.10:53
  -> net|ip_internal_env|port_system

208.75.170.1:80
  -> net|ip_public_or_external|port_system
```

### 6.4 Netflow residual semantic

格式：

```text
net_label:<ip_scope>
net_identity:<exact_ip_token>
```

示例：

```text
208.75.170.1
  -> net_label:ip_public_or_external
  -> net_identity:208_75_170_1

128.55.12.10
  -> net_label:ip_internal_env
  -> net_identity:128_55_12_10
```

不使用 exact port 作为 residual semantic。

---

## 7. Exact IP residual 的风险与约束

Residual 使用全量 IP token 有价值，因为 THEIA 攻击中外部恶意基础设施常使用 `:80` 伪装成正常 HTTP，端口本身不可靠。保留 exact IP 可以帮助追踪同一外部实体是否持续参与攻击链。

但需要约束：

```text
1. exact IP 只能作为 identity channel。
2. exact IP 不能作为恶意标签。
3. 风险必须来自 process / file / netflow 行为链和 residual score。
4. 论文或实验中建议提供 residual_ip_policy 消融：
   scope / exact / hash。
```

潜在风险：

```text
1. 记住固定攻击 IP，变成数据集内 IP blacklist。
2. 攻击者换 IP 后泛化下降。
3. 新的良性公网 IP 可能导致误报。
4. 记住 DARPA 实验拓扑，例如 128.55.12.*。
5. 增加 residual token 词表和状态规模。
```

---



## 8. 审计 SQL

### 8.1 File label 分布

```sql
WITH labeled AS (
  SELECT
    index_id,
    path,
    CASE
      WHEN path IS NULL OR btrim(path) = '' THEN 'unknown_file'
      WHEN path = '/' THEN 'filesystem_root'
      WHEN path IN (
        '/bin', '/boot', '/cdrom', '/data', '/dev', '/etc',
        '/lib', '/lost+found', '/proc', '/root', '/sbin',
        '/tmp', '/usr', '/var', '/home', '/run'
      ) THEN 'linux_root_dir'
      WHEN path ~ '^/proc/[0-9]+/cmdline$' THEN 'proc_cmdline'
      WHEN path ~ '^/proc/[0-9]+(/|$)' THEN 'proc_file'
      WHEN path LIKE '/proc/%' THEN 'proc_file'
      WHEN path ~ '^/[0-9]+(/|$)' THEN 'pseudo_proc_file'
      WHEN path LIKE '/home/admin/.cache/mozilla/%' THEN 'browser_cache_file'
      WHEN path LIKE '/home/admin/.mozilla/%' THEN 'browser_profile_file'
      WHEN path LIKE '/home/admin/Downloads/%' THEN 'user_download_file'
      WHEN path LIKE '/home/admin/Qt%' THEN 'user_source_or_dev_file'
      WHEN path LIKE '/home/theia/%' THEN 'user_source_or_dev_file'
      WHEN path LIKE '/home/admin/%' OR path LIKE '/home/%' THEN 'user_home_file'
      WHEN path LIKE '/run/shm/%' THEN 'shared_memory_file'
      WHEN path LIKE '/run/%' THEN 'runtime_state_file'
      WHEN path LIKE '/tmp/%' THEN 'tmp_file'
      WHEN path LIKE '/data/replay_logdb/%' THEN 'replay_log_file'
      WHEN path LIKE '/var/lib/postgresql/%' THEN 'database_state_file'
      WHEN path LIKE '/var/cache/%' THEN 'system_cache_file'
      WHEN path LIKE '/var/log/%' THEN 'system_log_file'
      WHEN path LIKE '/var/%' THEN 'var_state_file'
      WHEN path LIKE '/etc/%' THEN 'system_config_file'
      WHEN lower(path) LIKE '%.so' THEN 'native_library_file'
      WHEN path LIKE '/usr/bin/%' THEN 'system_binary_file'
      WHEN path LIKE '/usr/lib/%' THEN 'system_library_file'
      WHEN path LIKE '/usr/share/%' THEN 'system_share_file'
      WHEN path LIKE '/usr/%' THEN 'usr_file'
      WHEN path LIKE '/bin/%' THEN 'core_binary_file'
      WHEN path LIKE '/lib/%' THEN 'core_library_file'
      WHEN path LIKE '/sbin/%' THEN 'system_sbin_file'
      WHEN path LIKE '/dev/%' THEN 'device_file'
      WHEN path LIKE '/sys/%' THEN 'sysfs_file'
      WHEN path LIKE '/root/%' THEN 'root_home_file'
      WHEN path LIKE '/boot/%' THEN 'boot_file'
      WHEN path NOT LIKE '/%' THEN 'relative_or_special_file'
      ELSE 'file_other'
    END AS file_label
  FROM file_node_table
),
total AS (
  SELECT COUNT(*) AS n FROM labeled
)
SELECT
  file_label,
  COUNT(*) AS cnt,
  ROUND(COUNT(*) * 100.0 / (SELECT n FROM total), 4) AS pct
FROM labeled
GROUP BY file_label
ORDER BY cnt DESC;
```

### 8.2 Netflow scope 分布，注意 dst_port 是 varchar 时要安全转换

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