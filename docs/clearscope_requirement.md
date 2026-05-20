# ClearScope 全节点 NLL / Residual Semantic 需求文档

## 1. 目标

本需求面向 `CLEARSCOPE_E3` 的三类节点：

```text
process_node_table
file_node_table
netflow_node_table
```

总体采用双通道语义：

```text
NLL semantic:
  使用 coarse label，学习泛化分布。

Residual semantic:
  使用 coarse label + 1 个核心 detail token，保留轻量细节语义。

Online state:
  保留 raw cmd / raw path / node_id / raw netflow 字段，用于解释和节点追踪。
```

核心约束：

```text
1. NLL 不使用完整 Android 包名。
2. NLL 不使用完整文件路径。
3. NLL 不使用 remote IP / remote port。
4. Residual detail 不包含 PID、图片编号、task 编号、随机 tmp 编号、完整 path。
5. Residual detail 不重复 coarse label。
```

---

## 2. Process 节点语义

### 2.1 NLL process role

ClearScope 的 `cmd` 多为 Android 包名或原生进程名。NLL 只使用粗粒度类别：

```python
def classify_android_cmd_nll(cmd: str) -> str:
    if cmd is None:
        return ""

    cmd = cmd.strip()
    if not cmd:
        return ""

    if cmd.startswith("com.android.providers."):
        return "providers"

    if cmd.startswith("com.android."):
        return "com_android"

    if cmd.startswith("android.process."):
        return "android_process"

    if cmd.startswith("org.mozilla."):
        return "org_mozilla"

    if cmd.startswith("com.google."):
        return "com_google"

    if cmd.startswith("com."):
        return "com_other"

    if "." in cmd:
        return "package_other"

    return "native_process"
```

NLL role：

```text
process|android|<cmd_coarse_label>
```

示例：

```text
org.mozilla.fennec_firefox_dev -> process|android|org_mozilla
com.android.email              -> process|android|com_android
com.android.providers.media    -> process|android|providers
android.process.acore          -> process|android|android_process
zygote                         -> process|android|native_process
```

### 2.2 Residual process semantic

Residual 使用：

```text
token1:<cmd_coarse_label>
token2:<cmd_detail_token>
```

示例：

```text
com.android.inputmethod.latin
  -> android_cmd_label:com_android
  -> android_cmd_detail:inputmethod_latin

com.android.providers.media
  -> android_cmd_label:providers
  -> android_cmd_detail:media

android.process.acore
  -> android_cmd_label:android_process
  -> android_cmd_detail:acore

org.mozilla.fennec_firefox_dev
  -> android_cmd_label:org_mozilla
  -> android_cmd_detail:fennec_firefox_dev

com.google.android.gms
  -> android_cmd_label:com_google
  -> android_cmd_detail:android_gms

com.example.app
  -> android_cmd_label:com_other
  -> android_cmd_detail:example_app

zygote
  -> android_cmd_label:native_process
  -> android_cmd_detail:zygote
```

---

## 3. File 节点 NLL coarse label

NLL file role：

```text
file|android|<file_coarse_label>
```

推荐 coarse label 规则：

```python
def classify_android_file_nll(path: str) -> str:
    if path is None:
        return ""

    path = path.strip()
    if not path:
        return ""

    p = path.lower()

    if p.endswith(".apk"):
        return "android_apk_file"

    if p.endswith(".so"):
        return "native_library_file"

    if re.match(r"^/data/data/[^/]+/cache(/|$)", path):
        return "android_app_cache_file"

    if re.match(r"^/data/data/[^/]+(/|$)", path):
        return "android_app_private_file"

    if re.match(r"^/storage/emulated/0/android/data/[^/]+/cache(/|$)", p):
        return "android_external_app_cache_file"

    if path.startswith("/storage/emulated/0/DCIM/") or path.startswith("/data/media/0/DCIM/"):
        return "android_user_media_file"

    if path.startswith("/storage/emulated/0/"):
        return "android_user_storage_file"

    if path.startswith("/data/local/tmp/"):
        return "android_tmp_file"

    if path.startswith("/data/app/"):
        return "android_app_install_file"

    if path.startswith("/data/dalvik-cache/"):
        return "android_dalvik_cache_file"

    if path.startswith("/data/misc/"):
        return "android_misc_file"

    if path.startswith("/data/backup/"):
        return "android_backup_file"

    if path.startswith("/data/tombstones/"):
        return "android_tombstone_file"

    if path.startswith("/data/system/recent_tasks/"):
        return "android_recent_task_file"

    if path.startswith("/data/system/recent_images/"):
        return "android_recent_image_file"

    if path.startswith("/data/system/dropbox/"):
        return "android_system_dropbox_file"

    if path.startswith("/data/system/procstats/"):
        return "android_procstats_file"

    if path.startswith("/data/system/usagestats/"):
        return "android_usagestats_file"

    if path.startswith("/data/system/users/"):
        return "android_user_state_file"

    if path.startswith("/data/system/"):
        return "android_system_state_file"

    if re.match(r"^/proc/[0-9]+/cmdline$", path):
        return "proc_cmdline"

    if re.match(r"^/proc/[0-9]+(/|$)", path):
        return "proc_file"

    if path.startswith("/proc/"):
        return "proc_file"

    if path == "/system" or path.startswith("/system/"):
        return "android_system_file"

    if path == "/vendor" or path.startswith("/vendor/"):
        return "android_vendor_file"

    if path.startswith("/dev/socket/"):
        return "android_socket_file"

    if path.startswith("/dev/"):
        return "android_device_file"

    if path.startswith("/sys/"):
        return "android_sysfs_file"

    if path.startswith("/cache/"):
        return "android_cache_file"

    if path == "/ashmem":
        return "android_ashmem_file"

    if path == "/seapp_contexts":
        return "android_policy_file"

    if path == "/":
        return "filesystem_root"

    if path in {"/data", "/data/data", "/data/system", "/storage", "/storage/emulated", "/storage/emulated/0", "/cache"}:
        return "android_root_dir"

    return "file_other"
```

---

## 4. File 节点 Residual detail 规则

### 4.1 格式

Residual file semantic 固定为：

```text
token1:<file_coarse_label>
token2:<detail_token>
```

`detail_token` 只表达 coarse label 内部的核心细节。

### 4.2 完整 detail 示例表

| coarse label                      | detail token 规则                        | 示例                                                         |
| --------------------------------- | ---------------------------------------- | ------------------------------------------------------------ |
| `proc_cmdline`                    | 固定 `cmdline`                           | `/proc/25614/cmdline` -> `cmdline`                           |
| `proc_file`                       | 取 `/proc/<pid>/` 后核心对象，不保留 PID | `/proc/15532/stat` -> `stat`; `/proc/6897/maps` -> `maps`; `/proc/1558/auxv` -> `auxv`; `/proc/24837/task/24837/maps` -> `task_maps`; `/proc/24837/task/24837/stat` -> `task_stat`; `/proc/1234/fd/5` -> `fd` |
| `android_app_cache_file`          | app 家族 + cache 类型                    | `/data/data/org.mozilla.fennec_firefox_dev/cache/...` -> `org_mozilla_cache`; `/data/data/com.android.email/cache/...` -> `com_android_email_cache`; 其他 -> `app_cache` |
| `android_app_private_file`        | app 私有目录核心对象                     | `/data/data/com.android.email/files/body/1/59` -> `email_body`; `/data/data/org.mozilla.fennec_firefox_dev/shared_files` -> `shared_files`; `/data/data/org.mozilla.fennec_firefox_dev/csb.tracee.27331.27355` -> `tracee_file`; 其他 -> `app_private` |
| `android_external_app_cache_file` | 外部存储 app cache                       | `/storage/emulated/0/Android/data/com.android.email/cache/xxx.eml` -> `email_eml`; `/storage/emulated/0/Android/data/org.mozilla.fennec_firefox_dev/cache/...` -> `org_mozilla_cache`; 其他 -> `external_cache` |
| `android_user_media_file`         | 用户媒体文件                             | `/storage/emulated/0/DCIM/Camera/IMG_20180410_172006.jpg` -> `camera_image`; `/data/media/0/DCIM/Camera/IMG_20180403_171552.jpg.tc-md` -> `camera_metadata` |
| `android_user_storage_file`       | 用户外部存储目录或文件                   | `/storage/emulated/0/Download/contacts.vcf.tc-md` -> `contacts_metadata`; `/storage/emulated/0/Android/data/org.mozilla.fennec_firefox_dev/files/Download` -> `org_mozilla_download`; `/storage/emulated/0/Android/data/org.mozilla.fennec_firefox_dev/files/temp` -> `org_mozilla_temp`; `/storage/emulated/0/Alarms` -> `alarms_dir`; `/storage/emulated/0/Podcasts` -> `podcasts_dir` |
| `android_tmp_file`                | Android 临时目录                         | `/data/local/tmp/a` -> `tmp_file`; `/data/local/tmp/drakon` -> `tmp_file`; `/data/local/tmp/x.so` 若先命中 `.so` 则归 `native_library_file` |
| `android_app_install_file`        | APK 安装与 app 落盘痕迹                  | `/data/app/com.metasploit.stage-1` -> `metasploit_stage`; `/data/app/com.TA5.android.Blue-1` -> `ta5_android_blue`; `/data/app/vmdl1505469308.tmp` -> `vmdl_tmp`; `/data/app/vmdl1505469308.tmp/lib` -> `vmdl_tmp_lib`; `/data/app/org.mozilla.fennec_firefox_dev-1/lib` -> `org_mozilla_lib` |
| `android_dalvik_cache_file`       | Dalvik / ART 编译缓存                    | `/data/dalvik-cache/arm/system@framework@boot.oat` -> `boot_oat`; `/data/dalvik-cache/arm/data@app@xxx.dex` -> `app_dex_cache`; 其他 -> `dalvik_cache` |
| `native_library_file`             | `.so` 库文件来源                         | `/system/lib/libnativehelper.so` -> `system_lib`; `/system/lib/hw/bluetooth.default.so` -> `hardware_lib`; `/data/app/org.mozilla.fennec_firefox_dev-1/lib/arm/libmozglue.so` -> `app_lib`; `/system/lib/libwebviewchromium_plat_support.so` -> `webview_lib`; 其他 `.so` -> `native_lib` |
| `android_system_file`             | `/system` 下系统文件                     | `/system/bin/sh` -> `system_bin`; `/system/etc/hosts` -> `system_etc`; `/system/framework/...` -> `system_framework`; `/system/lib/...` 若是 `.so` 先归 `native_library_file` |
| `android_vendor_file`             | `/vendor` 下厂商文件                     | `/vendor/lib/...` -> `vendor_lib`; `/vendor/firmware/...` -> `vendor_firmware`; `/vendor/etc/...` -> `vendor_etc`; 其他 -> `vendor_file` |
| `android_system_dropbox_file`     | Android dropbox 日志                     | `/data/system/dropbox/system_app_anr@xxx.txt.gz` -> `system_app_anr`; `/data/system/dropbox/system_server_lowmem@xxx.txt.gz` -> `system_server_lowmem`; `/data/system/dropbox/drop2368.tmp` -> `dropbox_tmp`; 其他 -> `dropbox_log` |
| `android_recent_task_file`        | 最近任务记录                             | `/data/system/recent_tasks/685_task.xml` -> `task_xml`; `/data/system/recent_tasks/685_task.xml.bak` -> `task_backup` |
| `android_recent_image_file`       | 最近任务缩略图                           | `/data/system/recent_images/89_task_thumbnail.png` -> `thumbnail` |
| `android_procstats_file`          | Android procstats 状态                   | `/data/system/procstats/state-2018-04-05-20-12-19.bin` -> `state_bin` |
| `android_usagestats_file`         | Android usage stats                      | `/data/system/usagestats/0/daily/1522972800000` -> `daily`   |
| `android_user_state_file`         | Android 用户状态文件                     | `/data/system/users/0/settings_system.xml` -> `settings_system`; `/data/system/users/0/settings_secure.xml` -> `settings_secure`; `/data/system/users/0/settings_global.xml.bak` -> `settings_global_backup`; `/data/system/users/0/accounts.db` -> `accounts_db`; `/data/system/users/0/runtime-permissions.xml` -> `runtime_permissions`; `/data/system/users/0/package-restrictions.xml` -> `package_restrictions`; `/data/system/users/0/wallpaper_info.xml` -> `wallpaper_info` |
| `android_system_state_file`       | `/data/system` 下其他系统状态            | `/data/system/packages.xml` -> `packages_xml`; `/data/system/sync/accounts.xml` -> `sync_state`; `/data/system/locksettings.db` -> `locksettings_db`; 其他 -> `system_state` |
| `android_misc_file`               | `/data/misc` 下系统杂项                  | `/data/misc/shared_relro/libwebviewchromium32.relro.xxx` -> `shared_relro`; `/data/misc/wifi/networkHistory.txt` -> `wifi_config`; `/data/misc/bluedroid/bt_config.conf.new` -> `bluetooth_config`; 其他 -> `misc_state` |
| `android_backup_file`             | `/data/backup` 相关                      | `/data/backup/pending/journal-462264872.tmp` -> `backup_journal`; `/data/backup/pending` -> `backup_pending`; `/data/backup/fb-schedule` -> `backup_schedule`; 其他 -> `backup_state` |
| `android_tombstone_file`          | native crash / tombstone                 | `/data/tombstones` -> `tombstone_dir`; `/data/tombstones/modem` -> `modem`; `/data/tombstones/wcnss` -> `wcnss`; `/data/tombstones/dsps` -> `dsps`; 其他 -> `tombstone` |
| `android_socket_file`             | `/dev/socket`                            | `/dev/socket/fwmarkd` -> `fwmarkd`; 其他 socket -> `socket`  |
| `android_device_file`             | `/dev` 设备文件                          | `/dev/null` -> `null_device`; `/dev/urandom` -> `urandom`; 其他 -> `device` |
| `android_sysfs_file`              | `/sys` 虚拟文件系统                      | `/sys/devices/system/cpu/cpu0/cpufreq/stats/time_in_state` -> `cpu_cpufreq`; `/sys/class/...` -> `sys_class`; 其他 -> `sysfs` |
| `android_cache_file`              | `/cache` 根目录文件                      | `/cache` -> `cache_root`; `/cache/...` -> `cache_file`       |
| `android_apk_file`                | APK 文件                                 | `xxx.apk` -> `apk`                                           |
| `android_policy_file`             | Android policy 文件                      | `/seapp_contexts` -> `seapp_contexts`                        |
| `android_ashmem_file`             | Android ashmem                           | `/ashmem` -> `ashmem`                                        |
| `filesystem_root`                 | 根目录                                   | `/` -> `root`                                                |
| `android_root_dir`                | Android 根目录类路径                     | `/data` -> `data_root`; `/data/data` -> `data_data_root`; `/data/system` -> `data_system_root`; `/storage` -> `storage_root`; `/storage/emulated/0` -> `emulated_storage_root`; `/cache` -> `cache_root` |
| `unknown_file`                    | 空路径                                   | `NULL` 或空字符串 -> `unknown`                               |
| `file_other`                      | 兜底                                     | 其他未覆盖路径 -> `other`                                    |

---

## 5. Netflow 节点语义

### 5.1 NLL netflow role

ClearScope 的 netflow 远端字段缺失较多，因此 NLL 默认不使用 remote IP/port。

默认：

```text
net|android|netflow
```

### 5.2 Residual netflow semantic

Residual 默认：

```text
netflow
```

---

## 6. Event / Relation 语义

### 6.1 Action family

保留并归一化 event action：

```text
EVENT_READ      -> read
EVENT_WRITE     -> write
EVENT_OPEN      -> open
EVENT_EXECUTE   -> execute
EVENT_CONNECT   -> connect
EVENT_SEND      -> send
EVENT_RECV      -> recv
EVENT_ACCEPT    -> accept
EVENT_FORK      -> fork
EVENT_CLONE     -> clone
EVENT_MMAP      -> mmap
EVENT_UNLINK    -> delete
```

### 6.2 Relation

Relation 使用节点类型和信息流方向构造：

```text
process_to_file
file_to_process
process_to_net
net_to_process
process_to_process
process_to_unknown
```

即使 ClearScope 不使用 netflow IP/port，也应保留 netflow 节点类型和网络交互关系，因为网络交互仍是攻击链结构证据。

---

## 7. Online state 保留字段

NLL / residual 不使用完整原始字符串，但 online state 和输出解释中应保留：

```text
process_node_id
process_raw_cmd
file_node_id
file_raw_path
netflow_node_id
raw_src_addr
raw_src_port
raw_dst_addr
raw_dst_port
event_uuid
timestamp
```

用途：

```text
1. 节点状态更新。
2. event alert 解释。
3. node-pool 累计。
4. forensic top-events 输出。
```

---

## 8. 验收标准

修改完成后应满足：

```text
1. ClearScope NLL 不使用完整 Android 包名。
2. ClearScope NLL 不使用完整文件路径。
3. ClearScope NLL 不使用 remote IP / remote port。
4. Process NLL role = process|android|cmd_coarse_label。
5. File NLL role = file|android|file_coarse_label。
6. Netflow NLL role = net|android|netflow。
7. Process residual 包含 android_cmd_label 与 android_cmd_detail。
8. File residual 包含 android_file_label 与 android_file_detail。
9. File residual detail 不重复 coarse label。
10. File residual detail 不包含 PID、图片编号、task 编号、随机 tmp 编号、完整 path。
11. Netflow residual 不包含 ip_xxx 或 port_xxx。
12. file_other 占比应保持很低；若超过 1%，输出样例路径供人工检查。
```

---

## 9. 设计总结

```text
ClearScope 是 Android provenance 数据。
Process 节点重点是 Android cmd/package。
File 节点重点是 Android path coarse label + 1 个核心 detail token。
Netflow 节点不使用 remote IP/port 作为语义，只保留网络结构关系。
NLL 学泛化分布，Residual 保留轻量细节，Online state 负责实体追踪和解释。
```