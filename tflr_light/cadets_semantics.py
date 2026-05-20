from __future__ import annotations

import ipaddress
import re
import shlex


CADETS_SEMANTIC_RULES_VERSION = "cadets_freebsd_semantics_v1"

INTERNAL_ENV_CIDR = ipaddress.IPv4Network("128.55.12.0/24")
PRIVATE_CIDRS = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("192.168.0.0/16"),
    ipaddress.IPv4Network("172.16.0.0/12"),
)
ZERO_CIDR = ipaddress.IPv4Network("0.0.0.0/8")


def is_cadets_dataset(dataset: object) -> bool:
    """Return true when dataset uses the CADETS FreeBSD semantic policy."""
    return str(dataset or "").upper().startswith("CADETS_")


def normalize_token(value: object, max_len: int = 80) -> str:
    """Normalize one FreeBSD semantic fragment to a bounded token."""
    text = str(value or "").strip().lower()
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"[^a-z0-9_]+", "_", text).strip("_")
    return (text or "unknown")[: max(int(max_len), 1)]


def _command_token(cmd: object) -> str:
    raw = str(cmd or "").strip()
    if not raw:
        return ""
    try:
        parts = shlex.split(raw)
    except ValueError:
        parts = raw.split()
    if not parts:
        return ""
    executable = parts[0].rsplit("/", 1)[-1].lstrip("-")
    return normalize_token(executable, max_len=60)


def classify_freebsd_process_nll(cmd: object) -> str:
    """Return the CADETS FreeBSD process coarse label."""
    token = _command_token(cmd)
    if not token:
        return "unknown_process"
    if token in {"nginx", "httpd", "apache"}:
        return "web_service"
    if token in {
        "imapd",
        "sendmail",
        "mail",
        "mail_local",
        "local",
        "smtpd",
        "smtp",
        "proxymap",
        "cleanup",
        "trivial_rewrite",
        "anvil",
        "pickup",
        "bounce",
        "postmap",
        "qmgr",
        "master",
        "ipop3d",
    }:
        return "mail_service"
    if token.startswith("sshd") or token == "ssh":
        return "ssh_service"
    if token in {"cron", "crond", "atrun"}:
        return "scheduler_service"
    if token in {"sh", "bash", "csh", "tcsh", "zsh"}:
        return "shell"
    if token.startswith("python") or token in {"perl", "ruby", "php_fpm"}:
        return "script_interpreter"
    if token in {
        "lsof",
        "head",
        "tail",
        "dd",
        "mv",
        "cp",
        "rm",
        "cat",
        "chmod",
        "chown",
        "ln",
        "unlink",
        "mkdir",
        "find",
        "ls",
        "mktemp",
        "stat",
        "touch",
    }:
        return "file_util"
    if token in {
        "grep",
        "egrep",
        "awk",
        "nawk",
        "sed",
        "sort",
        "wc",
        "cmp",
        "tee",
        "tr",
        "test",
        "uniq",
        "expr",
        "basename",
        "cut",
        "diff",
        "which",
    }:
        return "text_util"
    if token in {"top", "vmstat", "ps", "netstat", "sockstat", "procstat"}:
        return "system_monitor"
    if token in {"date", "sleep", "uname", "id", "whoami", "uptime", "hostname"}:
        return "core_util"
    if token in {"mlock"}:
        return "memory_util"
    if token in {
        "sysctl",
        "adjkerntz",
        "kenv",
        "dmesg",
        "newsyslog",
        "devd",
        "ntpd",
        "syslogd",
        "init",
        "kldstat",
        "lsvfs",
    }:
        return "system_admin"
    if token in {"route", "ifconfig", "dhclient", "ping", "inetd"}:
        return "network_util"
    if token in {"pfctl", "ipfw", "ipfstat"}:
        return "firewall_util"
    if token in {"wget", "links"}:
        return "network_client"
    if token in {"pkg"}:
        return "package_manager"
    if token in {"sudo", "su"}:
        return "privilege_util"
    if token in {"mount", "df"}:
        return "filesystem_admin"
    if token in {"kill", "pwait"}:
        return "process_control"
    if token in {"bzcat", "bzip2", "xz"}:
        return "compression_util"
    if token in {"resizewin", "fortune", "alpine", "screen", "less", "msgs", "tty"}:
        return "user_interactive"
    return "process_other"


def freebsd_process_detail(cmd: object, label: str | None = None) -> str:
    """Return the CADETS FreeBSD process residual detail token."""
    actual_label = label or classify_freebsd_process_nll(cmd)
    if actual_label == "unknown_process":
        return "unknown"
    return _command_token(cmd) or normalize_token(actual_label, max_len=60)


def freebsd_process_nll_role(cmd: object) -> str:
    """Return the CADETS FreeBSD process NLL role."""
    return f"process|freebsd|{classify_freebsd_process_nll(cmd)}"


def freebsd_process_natural_tokens(cmd: object) -> tuple[str, ...]:
    """Return natural CADETS FreeBSD process residual tokens."""
    label = classify_freebsd_process_nll(cmd)
    return ("process", label, freebsd_process_detail(cmd, label))


def freebsd_file_nll_role() -> str:
    """Return the CADETS FreeBSD file NLL role."""
    return "file|freebsd|file"


def freebsd_file_natural_tokens() -> tuple[str, ...]:
    """Return natural CADETS FreeBSD file residual tokens."""
    return ("file",)


def _parse_ip(value: object) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


def freebsd_ip_scope(value: object) -> str:
    """Return the CADETS FreeBSD netflow IP scope token."""
    addr = _parse_ip(value)
    if addr is None:
        return "ip_unknown_or_zero"
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.is_loopback:
            return "ip_loopback"
        return "ip_public_or_external"
    if addr in ZERO_CIDR:
        return "ip_unknown_or_zero"
    if addr.is_loopback:
        return "ip_loopback"
    if addr in INTERNAL_ENV_CIDR:
        return "ip_internal_env"
    if any(addr in cidr for cidr in PRIVATE_CIDRS):
        return "ip_private"
    return "ip_public_or_external"


def freebsd_port_bucket(value: object) -> str:
    """Return the CADETS FreeBSD destination port bucket."""
    text = str(value or "").strip()
    if not text:
        return "port_unknown_or_zero"
    try:
        port = int(text, 10)
    except ValueError:
        return "port_unknown_or_zero"
    if port <= 0:
        return "port_unknown_or_zero"
    if port <= 1023:
        return "port_system"
    if port <= 49151:
        return "port_registered"
    if port <= 65535:
        return "port_ephemeral"
    return "port_invalid"


def freebsd_exact_ip_token(value: object) -> str:
    """Return exact CADETS FreeBSD IP residual token without a port token."""
    addr = _parse_ip(value)
    if addr is None:
        return "unknown_ip"
    text = str(addr).lower().replace(".", "_").replace(":", "_")
    token = re.sub(r"[^a-z0-9_]+", "_", text)
    return (token or "unknown_ip")[:80]


def freebsd_netflow_nll_role(dst_addr: object, dst_port: object) -> str:
    """Return the CADETS FreeBSD netflow NLL role."""
    return f"net|{freebsd_ip_scope(dst_addr)}|{freebsd_port_bucket(dst_port)}"


def freebsd_netflow_natural_tokens(dst_addr: object) -> tuple[str, ...]:
    """Return natural CADETS FreeBSD netflow residual tokens."""
    return ("netflow", freebsd_ip_scope(dst_addr), freebsd_exact_ip_token(dst_addr))
