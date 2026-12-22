"""Network and contract configuration validation (P0-1).

The old client silently defaulted to Base-mainnet contract addresses even when
pointed at a local Anvil RPC. This module makes the network explicit:

* resolve the RPC host without substring tricks,
* probe ``eth_chainId`` after connecting,
* map chain id -> network (31337/1337 local, 84532 sepolia, 8453 mainnet),
* require an explicit mainnet opt-in AND a separate write opt-in,
* require explicit contract addresses (never silently use mainnet defaults),
* reject chain/contract mismatches.

No real funds and no mainnet writes are used anywhere in this module.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlparse

MAX_RPC_RESPONSE_BYTES = 1_048_576  # 1 MiB hard cap

from .security import GuardError, is_local_rpc, redact, redact_url, rpc_host

CHAIN_LOCAL = 31337
CHAIN_LOCAL_LEGACY = 1337
CHAIN_BASE_SEPOLIA = 84532
CHAIN_BASE_MAINNET = 8453

SUPPORTED_CHAINS = {
    CHAIN_LOCAL: "local-anvil",
    CHAIN_LOCAL_LEGACY: "local-anvil-legacy",
    CHAIN_BASE_SEPOLIA: "base-sepolia",
    CHAIN_BASE_MAINNET: "base-mainnet",
}

# Known official Base-mainnet deployment. Provided for *explicit* reference
# only; it is never used as a silent default.
KNOWN_BASE_MAINNET_ESCROW = "0x6a156bb17046cb941b79ac7691b242163f98a472"
KNOWN_BASE_MAINNET_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"

_ADDR_RE = re.compile(r"^0x[0-9a-fA-F]{40}\Z")


class NetworkConfigError(GuardError):
    """Raised when RPC/network/contract configuration is invalid or unsafe."""


def mainnet_opted_in() -> bool:
    """Match upstream SDK semantics: SIC_MAINNET in {1,true,yes}."""
    return os.getenv("SIC_MAINNET", "").strip().lower() in {"1", "true", "yes"}


def writes_opted_in() -> bool:
    """Upstream MCP semantics: SIC_MCP_ALLOW_WRITES in {1,true,yes}."""
    return os.getenv("SIC_MCP_ALLOW_WRITES", "").strip().lower() in {"1", "true", "yes"}


def probe_chain_id(rpc_url: str, timeout: float = 10.0) -> int:
    """Call eth_chainId over JSON-RPC. Raises NetworkConfigError on any failure."""
    if not rpc_host(rpc_url):
        raise NetworkConfigError(f"Malformed RPC URL: {redact_url(rpc_url)!r}")
    try:
        req = urllib.request.Request(
            rpc_url,
            data=json.dumps(
                {"jsonrpc": "2.0", "id": 1, "method": "eth_chainId", "params": []}
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                raise NetworkConfigError(
                    f"RPC redirect {code} refused (no cross-host redirect allowed)"
                )
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(req, timeout=timeout) as resp:
            final_host = (urlparse(resp.geturl()).hostname or "").lower().rstrip(".")
            if final_host != rpc_host(rpc_url):
                raise NetworkConfigError("RPC response host differs from requested host")
            body = json.loads(resp.read(MAX_RPC_RESPONSE_BYTES))
    except NetworkConfigError:
        raise  # preserve explicit refusal reasons (e.g. redirect denied)
    except Exception as exc:
        raise NetworkConfigError(f"Could not reach RPC {redact_url(rpc_url)!r}: {type(exc).__name__}") from None
    raw = body.get("result")
    if not isinstance(raw, str) or not raw.startswith("0x"):
        raise NetworkConfigError(f"RPC did not return a chain id: {redact(str(body)[:120])}")
    try:
        return int(raw, 16)
    except ValueError:
        raise NetworkConfigError(f"Invalid chain id value: {redact(repr(raw))}") from None


def _check_address(value: str | None, label: str) -> str:
    if not value or not _ADDR_RE.match(value):
        raise NetworkConfigError(f"{label} must be an explicit 0x + 20-byte address, got {redact(repr(value))}")
    return value


@dataclass(frozen=True)
class NetworkInfo:
    chain_id: int
    network: str
    escrow: str
    usdc: str
    host: str


@dataclass
class NetworkConfig:
    """Validate RPC + chain + addresses before any MCP connection."""

    rpc_url: str
    escrow: str | None = None
    usdc: str | None = None
    allow_writes: bool = False
    mainnet_opt_in: bool = field(default_factory=mainnet_opted_in)
    # Injectable for deterministic tests; never prints keys.
    _prober: Callable[[str], int] = field(default=probe_chain_id, repr=False)

    def validate(self) -> NetworkInfo:
        from urllib.parse import urlparse
        parsed = urlparse(self.rpc_url)
        host = rpc_host(self.rpc_url)
        if not host or parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise NetworkConfigError(
                f"Malformed RPC URL: only http(s) with a host are allowed, got {redact_url(self.rpc_url)!r}"
            )

        # A non-local URL needs the mainnet opt-in before we even probe it, so a
        # localhost.evil.com proxy cannot slip through in "default safe" mode.
        if not is_local_rpc(self.rpc_url) and not self.mainnet_opt_in:
            raise NetworkConfigError(
                "Non-local RPC refused unless SIC_MAINNET is set (1/true/yes)."
            )

        chain_id = self._prober(self.rpc_url)
        if chain_id not in SUPPORTED_CHAINS:
            raise NetworkConfigError(
                f"Unexpected chain id {chain_id}; allowed: "
                f"{sorted(SUPPORTED_CHAINS)} (8453 requires explicit opt-in)."
            )
        if chain_id == CHAIN_BASE_MAINNET and not self.mainnet_opt_in:
            raise NetworkConfigError("Base mainnet (8453) requires SIC_MAINNET opt-in.")
        if chain_id == CHAIN_BASE_MAINNET and self.allow_writes and not writes_opted_in():
            raise NetworkConfigError(
                "Base mainnet writes require a separate SIC_MCP_ALLOW_WRITES opt-in."
            )

        # Contract addresses must be explicit; never fall back to mainnet ones.
        escrow = _check_address(self.escrow, "escrow")
        usdc = _check_address(self.usdc, "usdc")

        lower_escrow = escrow.lower()
        if chain_id in {CHAIN_LOCAL, CHAIN_LOCAL_LEGACY} and \
                lower_escrow == KNOWN_BASE_MAINNET_ESCROW:
            raise NetworkConfigError(
                "Base-mainnet escrow address configured on a local Anvil chain; "
                "pass the address from the local deployment output."
            )
        if chain_id != CHAIN_BASE_MAINNET and lower_escrow == KNOWN_BASE_MAINNET_ESCROW:
            raise NetworkConfigError(
                "Base-mainnet escrow address configured on a non-mainnet chain."
            )

        return NetworkInfo(
            chain_id=chain_id,
            network=SUPPORTED_CHAINS[chain_id],
            escrow=escrow,
            usdc=usdc,
            host=host,
        )
