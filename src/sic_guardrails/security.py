"""Security guards for the SIC Semantic Kernel integration.

All safety decisions live here so they can be tested in isolation:
read-only by default, live-network opt-in, no key leakage, and redaction of
any secret-looking material in tool output.
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlparse

# The 15 tools published by sic-escrow-mcp (v0.1.0).
READ_TOOLS = (
    "sic_config",
    "sic_quote",
    "sic_list_tasks",
    "sic_read_task",
    "sic_preview_resolve",
)
WRITE_TOOLS = (
    "sic_post_task",
    "sic_assign_worker",
    "sic_claim",
    "sic_submit",
    "sic_accept",
    "sic_finalize",
    "sic_dispute",
    "sic_resolve",
    "sic_refund",
    "sic_cancel",
)
ALL_TOOLS = frozenset(READ_TOOLS) | frozenset(WRITE_TOOLS)

_HEX64 = re.compile(r"0x[0-9a-fA-F]{64}")


class GuardError(PermissionError):
    """Raised when a tool call is rejected by a safety guard."""


def rpc_host(rpc_url: str) -> str:
    """Parse and return the normalized hostname (never a substring match)."""
    try:
        return (urlparse(rpc_url).hostname or "").lower().rstrip(".")
    except Exception:
        return ""


def is_local_rpc(rpc_url: str) -> bool:
    """True only for a *parsed* loopback host or an explicit testnet host.

    We parse the hostname rather than substring-matching the raw URL, so
    ``http://localhost.evil.com`` and ``https://anvil.attacker.io`` are NOT
    treated as local. This closes the mainnet-gate bypass.
    """
    host = rpc_host(rpc_url)
    if host in {"127.0.0.1", "localhost"}:
        return True
    # Numeric loopback detection (IPv4/IPv6/IPv4-mapped IPv6), but NOT the
    # unspecified wildcard 0.0.0.0 (INADDR_ANY is not a loopback peer).
    import ipaddress
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback:
            return True
    except ValueError:
        pass
    # Known testnet hosts (exact host or exact subdomain suffix).
    return host == "sepolia.base.org" or host.endswith(".sepolia.base.org")


def assert_rpc_allowed(rpc_url: str, *, mainnet_authorized: bool | None = None) -> None:
    """Refuse a live RPC unless BOTH the policy flag and SIC_MAINNET opt in.

    ``mainnet_authorized=False`` is an explicit policy denial and always
    refuses a non-local RPC, even when the environment opt-in is set. When
    the flag is omitted (None) the legacy environment-only gate applies.
    """
    if is_local_rpc(rpc_url):
        return
    if mainnet_authorized is False:
        raise GuardError(
            "Live network RPC refused: mainnet_authorized=False "
            "(set GuardPolicy(mainnet_authorized=True) to authorize)."
        )
    opted_in = os.getenv("SIC_MAINNET", "").strip().lower() in {"1", "true", "yes"}
    if not opted_in:
        raise GuardError(
            "Live network RPC refused unless SIC_MAINNET is set (1/true/yes). "
            "SIC is unaudited; opt in deliberately."
        )


def assert_tool_allowed(tool: str, *, allow_writes: bool) -> None:
    """Deny unknown tools and write tools while read-only."""
    if tool not in ALL_TOOLS:
        raise GuardError(f"Unknown SIC tool denied: {tool}")
    if tool in WRITE_TOOLS and not allow_writes:
        raise GuardError(f"{tool} is a write tool; construct with allow_writes=True.")


def resolve_key(private_key: str | None = None) -> str | None:
    """Single source of truth for signing key resolution.

    Explicit per-instance key takes precedence; SIC_PRIVATE_KEY env is the
    fallback. ALL authorization decisions and subprocess env must use this.
    """
    return private_key or os.getenv("SIC_PRIVATE_KEY") or None


def build_env(
    rpc_url: str,
    escrow: str,
    usdc: str,
    *,
    allow_writes: bool,
    private_key: str | None = None,
    role: str = "observer",
) -> dict[str, str]:
    """Build the MCP subprocess env.

    Observer NEVER receives a key, even if allow_writes=True. A key is
    forwarded only for write-capable roles with writes explicitly enabled.
    """
    env = {
        "SIC_RPC_URL": rpc_url,
        "SIC_ESCROW_ADDRESS": escrow,
        "SIC_USDC_ADDRESS": usdc,
        "SIC_MCP_ALLOW_WRITES": "true" if allow_writes else "false",
    }
    # Optional upstream spend cap (e.g. "100" for a 100 USDC audit demo).
    if os.getenv("SIC_MCP_MAX_TASK_USDC"):
        env["SIC_MCP_MAX_TASK_USDC"] = os.environ["SIC_MCP_MAX_TASK_USDC"].strip()
    from .roles import KEY_BEARING_ROLES
    key = resolve_key(private_key)
    # Observer cannot ever receive a key, regardless of allow_writes.
    if allow_writes and role in KEY_BEARING_ROLES and key:
        env["SIC_PRIVATE_KEY"] = key
    return env


def redact(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Mask secrets while preserving public tx/payload hashes.

    Masks: explicitly known secrets, env keys, and key/token/secret values
    appearing with a keyword context (e.g. token=SECRET, api_key: SECRET).
    Public 0x + 32-byte hashes are NOT masked unless explicitly listed.
    """
    import re as _re
    result = text
    candidates = list(secrets)
    for name in ("SIC_PRIVATE_KEY", "PRIVATE_KEY"):
        val = os.getenv(name, "").strip()
        if val:
            candidates.append(val)
    hex_like = _re.compile(r"(?:0x)?[0-9a-fA-F]{16,}")
    for secret in candidates:
        if len(secret) < 8:
            continue
        variants = [secret, secret[2:] if secret.startswith("0x") else "0x" + secret]
        for v in variants:
            if len(v) < 8:
                continue
            if hex_like.fullmatch(v):
                # F13: hex secrets must be masked regardless of letter case
                # (0xAB.. / 0xAb.. / AB.. are the same key).
                result = _re.sub(_re.escape(v), "[REDACTED]", result, flags=_re.IGNORECASE)
            else:
                result = result.replace(v, "[REDACTED]")
    # Keyword-context values (unknown keys) — but never 0x+64 hex (public hash).
    kw = r"(?i)(api[_-]?key|access[_-]?token|auth[_-]?token|project[_-]?id|token|secret|password|passwd|authorization)([=:\s]+)([A-Za-z0-9_\-]{8,})"
    def _sub(m):
        val = m.group(3)
        if _re.fullmatch(r"0x[0-9a-fA-F]{64}", val):
            return m.group(0)  # public hash, keep
        return m.group(1) + m.group(2) + "[REDACTED]"
    result = _re.sub(kw, _sub, result)
    # F14: bearer tokens ("Authorization: Bearer xxx") are not keyword=value.
    result = _re.sub(r"(?i)(bearer\s+)([A-Za-z0-9._\-+/=]{8,})", r"\1[REDACTED]", result)
    # URL userinfo: scheme://user:password@host -> redact credentials
    # URL userinfo only when credentials precede '@' (host:port has no '@').
    result = _re.sub(r"(?i)(://)([^/@\s:]+:[^/@\s]+)@", r"\1[REDACTED]@", result)
    return result

def redact_url(url: str) -> str:
    """Log-safe URL: host (with IPv6 brackets), redacted userinfo/query/path.

    Never raises on malformed ports or encodings. Keeps public tx hashes in
    query values; redacts credential-like keys and path segments.
    """
    import re as _re
    from urllib.parse import unquote, urlparse, urlunparse
    try:
        p = urlparse(url)
        host = p.hostname or ""
        try:
            port = p.port
        except ValueError:
            port = None  # invalid port -> omit, never raise
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"  # IPv6 bracket
        netloc = f"{host}:{port}" if port else host
        sensitive = {
            "token", "key", "api_key", "apikey", "access_token", "auth_token",
            "project_id", "x-api-key", "secret", "password", "passwd", "auth",
        }
        query = []
        for pair in (p.query or "").split("&"):
            if not pair:
                continue
            name = unquote(pair.split("=", 1)[0]).lower()
            if name in sensitive:
                query.append(f"{name}=[REDACTED]")
            else:
                query.append(pair)
        safe_query = "&".join(query)
        path = p.path
        # Path credentials: /token/X, /rpc/X, /project/X, /api/X, /vN/X, /.../token/X
        path = _re.sub(
            r"(?i)(/(?:token|rpc|project|api|v\d+)/)([A-Za-z0-9_\-]{8,})",
            r"\1[REDACTED]", path)
        path = _re.sub(
            r"(?i)(/(?:token|api_key|access_token|secret)/)([^/]+)",
            r"\1[REDACTED]", path)
        # Multi-segment credentials: /api/v3/token/KEY/extra
        path = _re.sub(
            r"(?i)(/token/)([^/]+)(/|$)", r"\1[REDACTED]\3", path)
        for name in ("SIC_PRIVATE_KEY", "PRIVATE_KEY"):
            val = os.getenv(name, "").strip()
            if val and len(val) >= 8:
                path = path.replace(val, "[REDACTED]")
                safe_query = safe_query.replace(val, "[REDACTED]")
        return urlunparse((p.scheme, netloc, path, "", safe_query, ""))
    except Exception:
        return "[redacted-url]"