# Raw Detail Token Rules Rationale

This document explains why `docs/RAW_DETAIL_TOKEN_RULES.md` uses the current
raw detail tokenization strategy. It records the DB collision evidence that
supports the file, process, netflow, Firefox-context, and clone-propagation
rules.

## Why Use One Raw Detail Token

The failure mode we are avoiding is over-coarsening. If `/tmp/tmux-1002`,
`/tmp/vUgefal`, `/etc/firefox/native-messaging-hosts/gtcache`, and ordinary
benign paths are all collapsed into broad labels such as `tmp_file` or
`browser_file`, the model loses the exact raw identity that separates many
malicious nodes from benign nodes.

The opposite failure mode is uncontrolled token expansion. Splitting every path
and command into many tokens makes common directories dominate the vocabulary
and weakens the identity-bearing token. The current contract therefore keeps
one raw detail token per process/file node and lets event sequence/context
models combine that token with action and neighbor behavior.

## File Basename Evidence

The context-generic basename rule was chosen by observing basenames that appear
under many distinct parents. These basenames usually describe common file roles
or directory conventions. For these, `parent_basename + "_" + basename` keeps
the token raw while adding the missing local context.

### THEIA_E3 Cross-Parent Basenames

THEIA_E3 has 366,932 unique normalized basenames and 444,338 unique
`parent_basename` composites. High cross-parent basenames include:

| Basename | Total nodes | Distinct parent basenames |
| --- | ---: | ---: |
| `fd` | 11687 | 9974 |
| `oom_adj` | 10741 | 9478 |
| `stat` | 8638 | 6896 |
| `cmdline` | 5278 | 4881 |
| `maps` | 2276 | 2203 |
| `environ` | 1695 | 1651 |
| `status` | 1354 | 1274 |
| `main_cpp` | 2001 | 1263 |
| `task` | 1154 | 1135 |
| `mounts` | 1087 | 1077 |
| `mountinfo` | 1074 | 1064 |
| `build_gn` | 1970 | 1059 |
| `doc` | 943 | 897 |
| `data` | 721 | 646 |
| `src` | 1061 | 641 |
| `images` | 597 | 587 |
| `main_qml` | 1914 | 560 |
| `qmldir` | 1091 | 504 |
| `include` | 533 | 497 |
| `readme_md` | 475 | 459 |
| `init___py` | 341 | 337 |
| `manifest_json` | 340 | 335 |

These are poor identity tokens by themselves. The rule therefore allows
parent-composite tokens for these names, except for `/proc/<pid>/...` where the
numeric PID parent must not be preserved.

### CADETS_E3 Cross-Parent Basenames

CADETS_E3 has 6,801 unique normalized basenames and 7,627 unique
`parent_basename` composites. High cross-parent basenames include:

| Basename | Total nodes | Distinct parent basenames |
| --- | ---: | ---: |
| `files` | 201 | 201 |
| `index_html` | 557 | 118 |
| `img` | 96 | 39 |
| `lc_messages` | 45 | 38 |
| `2003` | 90 | 30 |
| `index_shtml` | 98 | 19 |
| `community` | 40 | 18 |
| `scripts` | 39 | 16 |
| `tests` | 17 | 16 |
| `new_c_ri` | 16 | 16 |
| `video` | 27 | 13 |
| `init___py` | 12 | 12 |
| `episode` | 23 | 8 |

This supports treating web/source-tree names such as `index_html`, `files`,
`img`, `scripts`, and `init___py` as context-generic.

## Malicious File Collision Evidence

### CADETS_E3 File Nodes

CADETS_E3 malicious file nodes: 18. Missing path: 3. Unique malicious file
details after the rule: 15. Ten of these 15 details have zero benign collision.

| Path | Detail | Benign collisions |
| --- | --- | ---: |
| `/dev/random` | `random` | 1 |
| `/var/log/salt/minion` | `salt_minion` | 0 |
| `/tmp/vUgefal` | `vugefal` | 0 |
| `/tmp/tmux-1002` | `tmux_1002` | 0 |
| `/var/cache/salt/minion/proc/20180412180113291397` | `20180412180113291397` | 0 |
| `/tmp/minions` | `minions` | 0 |
| `/tmp/font` | `font` | 0 |
| `/tmp/XIM` | `xim` | 0 |
| `/var/log/netlog` | `netlog` | 0 |
| `/var/log/sendmail` | `sendmail` | 4 |
| `/tmp/main` | `main` | 0 |
| `/tmp/test` | `test` | 1 |
| `/tmp/pEja72mA` | `peja72ma` | 0 |
| `/usr/home/user/eraseme` | `eraseme` | 194 |
| `/usr/home/user/eraseme/index.html` | `eraseme_index_html` | 85 |

Interpretation:

- Payload-like basenames such as `vugefal`, `tmux_1002`, `minions`, `xim`,
  `main`, and `peja72ma` must be preserved.
- `index_html` is context-generic. The parent composite
  `eraseme_index_html` reduces collision compared with global `index_html`,
  while still keeping a true path-derived token.
- `eraseme` remains colliding because it is a repeated campaign directory.
  Adding more path pieces would violate the one-detail-token contract and
  should be handled by event/process context.

### THEIA_E3 File Nodes

THEIA_E3 malicious file nodes: 11. Eight of 11 malicious file details have zero
benign collision.

| Path | Detail | Benign collisions |
| --- | --- | ---: |
| `/etc/firefox/native-messaging-hosts/pass_mgr` | `pass_mgr` | 0 |
| `/etc/firefox/native-messaging-hosts/passwordfile.dat` | `passwordfile_dat` | 0 |
| `/etc/firefox/native-messaging-hosts/gtcache` | `gtcache` | 0 |
| `/var/log/wdev` | `wdev` | 0 |
| `/tmp/memtrace.so` | `memtrace_so` | 0 |
| `/var/log/mail` | `mail` | 0 |
| `/etc/ld.so.cache` | `ld_so_cache` | 0 |
| `/dev/glx_alsa_675` | `glx_alsa_675` | 1 |
| `/home/admin/clean` | `clean` | 1 |
| `/home/admin/profile` | `profile` | 11 |
| `/var/log/xdev` | `xdev` | 0 |

Interpretation:

- Most THEIA campaign file artifacts are separable when basename identity is
  preserved.
- `profile` and `clean` collide because they are real common-looking names.
  They should stay visible and be judged with action and process context.

## Process Detail Evidence

### THEIA_E3 Process Nodes

THEIA_E3 malicious process nodes: 96. Unique malicious process details: 7.

| Detail | Malicious nodes | Benign collisions |
| --- | ---: | ---: |
| `clean` | 19 | 0 |
| `mail` | 3 | 0 |
| `pass_mgr` | 1 | 0 |
| `gtcache` | 35 | 1 |
| `profile` | 6 | 33 |
| `fluxbox` | 2 | 1404 |
| `firefox` | 30 | 106524 |

THEIA candidate split rules were also compared on malicious process nodes:

| Candidate rule | Unique malicious tokens | Zero collision | Colliding |
| --- | ---: | ---: | ---: |
| executable basename | 8 | 4 | 4 |
| process path basename | 10 | 6 | 4 |
| interpreter first meaningful arg, else executable | 7 | 3 | 4 |
| first meaningful arg for any command, else executable | 7 | 3 | 4 |
| last meaningful arg for any command, else executable | 8 | 4 | 4 |
| executable + first meaningful arg composite | 8 | 4 | 4 |
| process path basename + executable composite | 10 | 6 | 4 |

Key conclusions:

- Shell/interpreter wrappers must prefer meaningful script/path arguments. For
  `/bin/sh -c ./gtcache &>/dev/null &`, using `sh` gives 39,717 benign
  collisions, while using `gtcache` gives one benign collision.
- `pass_mgr` is better than `pass_mgr_json` because it names the process
  identity itself. Both are raw and zero-collision in the audited records.
- `firefox` cannot be separated by process-local tokens in THEIA_E3. The raw
  process fields do not contain a more discriminative local process identity.

### CADETS_E3 Process Nodes

CADETS_E3 malicious process nodes: 39. Unique malicious process details: 14.

| Detail | Malicious nodes | Benign collisions |
| --- | ---: | ---: |
| `vugefal` | 1 | 0 |
| `tmux_1002` | 2 | 0 |
| `minions` | 2 | 0 |
| `xim` | 2 | 0 |
| `main` | 1 | 0 |
| `test` | 4 | 0 |
| `peja72ma` | 1 | 0 |
| `nginx` | 3 | 12 |
| `sendmail` | 8 | 322 |
| `python2_7` | 3 | 805 |
| `sshd` | 9 | 4677 |
| `top` | 1 | 15617 |
| `mkdir` | 1 | 238 |
| `wget` | 1 | 195 |

CADETS process nodes usually contain compact command names, so executable,
process-path, and argument variants mostly collapse to the same token. Payload
names are separable; normal tool/service names are not. The model must use
event context and paired file/netflow behavior for colliding tokens.

## Firefox Context Evidence

THEIA Firefox process nodes are not separable by adding a second process-local
token. There are 106,554 Firefox process nodes, including 30 GT Firefox process
nodes. Process-local double-token collision results:

| Candidate | Malicious nodes | Benign nodes |
| --- | ---: | ---: |
| `firefox + path_detail` | 30 | 106524 |
| `firefox + parent` | 30 | 106524 |
| `firefox + tail2` | 30 | 106524 |
| `firefox + cmd_exe` | 30 | 106524 |
| `firefox + arg1/<none>` | 30 | 78012 |

Destination/event context is much stronger. `firefox + dst_detail` produced
10 malicious unique combinations; eight had zero benign collision:

| Combination | Malicious events | Benign events |
| --- | ---: | ---: |
| `firefox + 146_153_68_151` | 44 | 0 |
| `firefox + passwordfile_dat` | 5 | 0 |
| `firefox + 141_43_176_203` | 4 | 0 |
| `firefox + glx_alsa_675` | 2 | 0 |
| `firefox + clean` | 1 | 0 |
| `firefox + profile` | 1 | 0 |
| `firefox + gtcache` | 1 | 0 |
| `firefox + pass_mgr` | 1 | 0 |
| `firefox + na` | 474147 | 89855 |
| `firefox + firefox` | 27 | 14537 |

`firefox + action + dst_detail` is stronger: 12 of 14 malicious combinations
had zero benign collision. The two weak combinations were:

| Combination | Malicious events | Benign events |
| --- | ---: | ---: |
| `firefox + event_connect_na` | 14602 | 89855 |
| `firefox + event_clone_firefox` | 27 | 14537 |

For `event_connect_na`, source endpoint fallback reduces collision. In the
audited THEIA records this fallback may be a concrete source IP or a runtime
source category such as `LOCAL`; it is still a raw event-visible endpoint
field, not a label-derived attack rule.

| Candidate | Malicious events | Benign events |
| --- | ---: | ---: |
| `firefox + event_connect + na` | 14602 | 89855 |
| `firefox + event_connect + src_ip_fallback` | 14602 | 15 |
| `firefox + event_connect + src_ip + dst_port` | 14602 | 15 |
| `firefox + event_connect + src_ip + src_port` | 14602 | 15 |

This supports source-IP fallback as a collision reducer. It does not make the
event a complete separator, so it must remain part of model scoring rather than
a hard malicious rule.

For clone events, clone-derived Firefox tokens did not help:

| Candidate | Malicious events | Benign events |
| --- | ---: | ---: |
| `firefox + event_clone + firefox` | 28 | 14548 |
| `firefox + event_clone + process + firefox` | 28 | 14548 |
| `firefox + event_clone + firefox_clone` | 28 | 14548 |
| `firefox + event_clone + firefox_to_firefox_clone` | 28 | 14548 |

The raw source and destination process fields are both Firefox-like in benign
and malicious clone events. The clone event itself is not discriminative.

## Clone Parent Propagation Evidence

The useful clone strategy is not to make `firefox_clone` a stronger token. The
useful strategy is online parent propagation after the cloned child has already
shown high-confidence behavior.

Audited pattern:

```text
parent --EVENT_CLONE--> child
child later triggers high-confidence artifact/IP behavior
=> propagate suspicion from child back to clone parent
```

High-confidence child details used in the validation:

```text
passwordfile_dat, gtcache, clean, profile, pass_mgr, glx_alsa_675,
146_153_68_151, 141_43_176_203
```

Result:

| Variant | Flagged children | Malicious parent/child cases | Benign collisions |
| --- | ---: | ---: | ---: |
| high-confidence artifact/IP only | 25 | 25 | 0 |

Broad local/netflow triggers were unsafe:

| Variant | Flagged children | Malicious parent/child cases | Benign collisions |
| --- | ---: | ---: | ---: |
| local netflow only | 6424 | 15 | 6409 |
| artifact or local netflow | 6449 | 40 | 6409 |
| sendmsg local only | 3675 | 6 | 3669 |

This is why the rule allows clone parent propagation only after a child alert
is already supported by high-confidence file/IP/event evidence. Clone alone and
generic local/NA behavior are explicitly excluded.

## Leakage And Evaluation Boundary

All collision statistics in this document are offline audits. They can justify
rule design and report expected behavior. They cannot be used at runtime for
thresholding, filtering, alert generation, or model selection.

Runtime tokenization may use only fields visible in the event stream:

```text
process names, process paths, command lines, file paths, event action,
source/destination endpoints, and already observed clone edges
```

Ground truth, attack windows, future events, full-test rankings, and test
labels must remain outside streaming inference.
