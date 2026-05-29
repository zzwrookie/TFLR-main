# Raw Detail Token Rules

This file is the concise rule contract for raw detail tokenization. The
evidence and collision tables behind these choices are in
`docs/RAW_DETAIL_TOKEN_RULES_RATIONALE.md`.

## Runtime Contract

Residual semantic tokens must preserve one discriminative raw detail token for
each process/file node when that detail exists. The detail token must come from
the original command, path, endpoint, or event-visible object. Do not replace
real detail with rule-only labels such as `tmp`, `home_file`, or `system_log`.

Target node surfaces:

```text
file <coarse_file_label> <one_real_path_detail>
process <coarse_process_label> <one_real_cmd_or_path_detail>
netflow <ip_scope> <exact_ip_or_src_fallback>
```

The coarse label is context only. The raw detail token is the identity-bearing
semantic token.

## Normalization

Apply the same normalization to command, path, and endpoint detail:

1. Lowercase.
2. Replace non-alphanumeric separators with `_`.
3. Collapse repeated `_`.
4. Trim leading/trailing `_`.
5. Cap very long tokens with a deterministic limit.
6. Preserve long numeric, timestamp, and random-looking basename identities.

Examples:

```text
/tmp/tmux-1002 -> tmux_1002
/tmp/vUgefal -> vugefal
/etc/ld.so.cache -> ld_so_cache
146.153.68.151 -> 146_153_68_151
```

## File Detail Rule

Return no detail token when path is missing, empty, or equivalent to:

```text
none, null, na, n/a, unknown, path_none
```

Otherwise:

1. For `/proc/<pid>/...`, ignore the PID. Use the semantic suffix basename:

   ```text
   /proc/20432/oom_adj -> oom_adj
   /proc/21207/environ -> environ
   /proc/.../mountinfo -> mountinfo
   ```

2. Default to normalized basename:

   ```text
   /tmp/tmux-1002 -> tmux_1002
   /tmp/vUgefal -> vugefal
   /tmp/main -> main
   /var/log/sendmail -> sendmail
   ```

3. If basename is context-generic, use normalized
   `parent_basename + "_" + basename`:

   ```text
   /usr/home/user/eraseme/index.html -> eraseme_index_html
   /var/log/salt/minion -> salt_minion
   ```

4. If basename is a long numeric, timestamp, or random-looking identifier,
   keep basename because it is the identity:

   ```text
   /var/cache/salt/minion/proc/20180412180113291397
   -> 20180412180113291397
   ```

5. If the parent basename is empty, numeric PID-like, or unavailable, do not
   create a parent composite. Keep basename.

## Context-Generic Basename Rule

A basename is context-generic only when basename alone is likely to describe a
role, directory convention, generated build artifact, procfs field, or common
web/source-tree file rather than a specific object identity.

The approved initial generic basename set is derived from observed high
cross-parent collision basenames in THEIA_E3 and CADETS_E3:

```text
index, index_html, index_shtml,
minion, proc, files, file, img, images, template,
cache, log, logs,
fd, task, stat, cmdline, maps, environ, status, mounts, mountinfo,
main_cpp, main_qml, build_gn, qmldir,
include, readme, readme_md, init___py, manifest_json,
doc, data, src, scripts, css, lib, resources,
community, video, episode, cast, lc_messages
```

Do not add a basename to this set just because it appears often. Add it only
after an offline benign-versus-malicious collision audit shows that:

1. Basename appears under many distinct parents.
2. `parent_basename + "_" + basename` reduces collision or adds needed context.
3. The composite remains a real raw path-derived token.
4. The rule does not hide known malicious payload identities.

Known payload-like basenames must stay as basename unless a later audit proves
otherwise:

```text
main, test, tmux_1002, vugefal, peja72ma, minions, xim,
gtcache, pass_mgr, clean, profile, wdev, xdev, memtrace_so
```

## Process Detail Rule

Return no detail token when command and process path are both missing.

Otherwise:

1. Parse command with shell-like splitting when possible.
2. Build normalized raw candidates from:
   - command executable basename;
   - process path basename;
   - meaningful command path/script arguments.
3. For shell/interpreter wrappers, prefer the first meaningful script/path
   argument over the interpreter executable:

   ```text
   /bin/sh -c ./gtcache &>/dev/null & -> gtcache
   /usr/bin/python /usr/bin/salt-minion -> salt_minion
   /bin/bash /sbin/dhclient-script -> dhclient_script
   ```

4. For ordinary commands, use executable basename when it names the process:

   ```text
   firefox -> firefox
   postgres -> postgres
   sshd -> sshd
   ```

5. If command executable is missing or generic while process path has a real
   basename, fall back to process path detail.
6. If no meaningful argument/path exists, use executable basename.

Shell/interpreter executables:

```text
python, python2, python2_7, python3, perl, ruby, bash, sh, dash, zsh, csh,
tcsh, php, node
```

Known weak but true process details must remain visible and must not be hidden:

```text
THEIA_E3: firefox, fluxbox, profile
CADETS_E3: sshd, top, sendmail, python2_7, mkdir, wget, nginx
```

These tokens are not sufficient as process-only discriminators. Let event,
file, netflow, and sequential behavior supply the missing context.

## Netflow And Endpoint Detail Rule

For netflow node detail:

1. Prefer valid remote/destination IP.
2. Normalize exact IP as the detail token:

   ```text
   128.55.12.10 -> 128_55_12_10
   ```

3. If destination is missing/invalid but source endpoint is runtime-visible,
   use source fallback with a direction marker. This may be a concrete source
   IP or a runtime endpoint category such as `local`:

   ```text
   src_128_55_12_10
   src_local
   ```

4. If both destination and source are missing, zero, or unknown, use no exact
   endpoint detail and keep only the coarse netflow/context label.

For event-context scoring, `process_detail + event_action + endpoint_detail`
is allowed because all fields are runtime-visible on the event.

## Firefox And Other Weak Process Context

Do not invent extra process-local tokens for weak process names such as
`firefox`. For weak process details, use event context:

```text
<process_detail> + <event_action> + <file_or_netflow_detail>
```

For THEIA Firefox `event_connect` records whose destination endpoint is `na`,
apply the source endpoint fallback rule above. This is a collision reducer, not
a standalone separator.

## Clone Parent Propagation Rule

Clone/fork events are not treated as standalone malicious evidence. A clone
edge can propagate an already observed child alert back to the parent.

Maintain an online clone map:

```text
child_process_id -> parent_process_id, clone_event_id, clone_timestamp
```

When a child process later triggers an online alert, propagate suspicion to the
clone parent only if all conditions hold:

1. The clone edge was observed at or before the child alert time.
2. The child alert was generated by the online model or online node pool.
3. The child alert explanation contains high-confidence file/IP/event evidence.
4. The trigger is not generic local netflow, `na` endpoint behavior, or clone
   behavior alone.
5. Propagation is one-hop by default.
6. The propagated parent alert keeps the child score, child evidence, clone
   edge id, and propagation reason in the explanation.

Valid propagation example:

```text
parent firefox --EVENT_CLONE--> child firefox
child firefox --EVENT_CONNECT--> 146_153_68_151
=> emit propagated suspicion for parent firefox with child evidence attached
```

Invalid propagation examples:

```text
firefox --EVENT_CLONE--> firefox
=> no propagated alert

child firefox --EVENT_CONNECT--> na/local
=> no propagated alert unless another high-confidence child alert exists
```

This rule is online-safe only when it uses observed clone edges and child alerts
available at or before the current event time. Ground truth, attack windows,
future child behavior, and test rankings must not be used at runtime.

## Acceptance Criteria

Before implementing or changing these rules:

1. Recompute malicious-versus-benign collision statistics for THEIA_E3 and
   CADETS_E3 process/file nodes.
2. Preserve known raw malicious details:

   ```text
   CADETS: tmux_1002, vugefal, salt_minion, 20180412180113291397,
           minions, xim, netlog, peja72ma
   THEIA:  pass_mgr, passwordfile_dat, gtcache, wdev, memtrace_so,
           mail, ld_so_cache, xdev, clean
   ```

3. Report high-collision malicious tokens explicitly.
4. Keep exactly one real detail token per process/file node.
5. Use ground truth only for offline rule audits and reporting, never for
   runtime tokenization, thresholding, model selection, or streaming alerts.
