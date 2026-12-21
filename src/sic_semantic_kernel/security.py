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
    if host in {"127.0.0.1", "localhost", "::1", "0.0.0.0"}:
        return True
    # Known testnet hosts (exact host or exact subdomain suffix).
    return host == "sepolia.base.org" or host.endswith(".sepolia.base.org")


def assert_rpc_allowed(rpc_url: str) -> None:
    """Refuse a live RPC unless SIC_MAINNET opts in (1/true/yes, like upstream)."""
    opted_in = os.getenv("SIC_MAINNET", "").strip().lower() in {"1", "true", "yes"}
    if not is_local_rpc(rpc_url) and not opted_in:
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
    key = private_key or os.getenv("SIC_PRIVATE_KEY")
    # Observer cannot ever receive a key, regardless of allow_writes.
    if allow_writes and role in KEY_BEARING_ROLES and key:
        env["SIC_PRIVATE_KEY"] = key
    return env


def redact(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Mask only *known* secret keys, never public tx/spec hashes.

    Transaction hashes and payload hashes are 0x + 32 bytes too, but they are
    public and must stay readable. We therefore do NOT blanket-match 64 hex
    chars; we redact only keys we actually hold (explicit args or env).
    """
    result = text
    candidates = list(secrets)
    for name in ("SIC_PRIVATE_KEY", "PRIVATE_KEY"):
        val = os.getenv(name, "").strip()
        if val:
            candidates.append(val)
    for secret in candidates:
        if len(secret) >= 8:
            result = result.replace(secret, "[REDACTED]")
            if secret.startswith("0x"):
                result = result.replace(secret[2:], "[REDACTED]")
            else:
                result = result.replace("0x" + secret, "[REDACTED]")
    return result


def redact_url(url: str) -> str:
    """Return a log-safe URL: keep host/path, drop userinfo and sensitive query.

    Used in repr() and exception messages so API keys embedded in RPC URLs
    (e.g. https://user:pass@host/rpc?api_key=xxx) never appear in output.
    """
    from urllib.parse import urlparse, urlunparse
    try:
        p = urlparse(url)
    except Exception:
        return "[redacted-url]"
    host = p.hostname or ""
    port = f":{p.port}" if p.port else ""
    sensitive = {"token", "key", "api_key", "apikey", "secret", "password", "passwd", "auth"}
    query = []
    for pair in (p.query or "").split("&"):
        if not pair:
            continue
        name = pair.split("=", 1)[0].lower()
        query.append(f"{name}=[REDACTED]" if name in sensitive else pair)
    safe_query = "&".join(query)
    # Path-based credentials: e.g. https://rpc.example/v3/FAKE_API_KEY_VALUE.
    # Redact long high-entropy-looking path segments after a version marker,
    # and any segment matching a known secret exactly.
    import re as _re
    path = _re.sub(r"(/v\d+/)([A-Za-z0-9_\-]{16,})", r"\1[REDACTED]", p.path)
    for name in ("SIC_PRIVATE_KEY", "PRIVATE_KEY"):
        val = os.getenv(name, "").strip()
        if val and len(val) >= 8:
            path = path.replace(val, "[REDACTED]")
            path = path.replace(val.removeprefix("0x"), "[REDACTED]")
    return urlunparse((p.scheme, f"{host}{port}", path, "", safe_query, ""))
