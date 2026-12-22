"""One-time, operation-bound, expiring approval tokens (final review).

Static shared secrets allow replay across operations, tools and parameters.
ApprovalManager signs (expiry, tool, canonical parameter digest) with an
HMAC key held by the operator. A token is consumed on first successful use.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time


class ApprovalError(RuntimeError):
    """Raised when an approval token is missing, invalid, reused or expired."""


def _digest(tool: str, params: dict) -> str:
    # Exclude approval_token itself from the canonical parameter digest.
    clean = {k: v for k, v in params.items() if k != "approval_token"}
    canonical = json.dumps({"tool": tool, "params": clean}, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


class ApprovalManager:
    def __init__(self, secret: str, *, ttl_seconds: float = 60.0) -> None:
        if not secret or len(secret) < 8:
            raise ValueError("approval secret must be at least 8 chars")
        self._secret = secret.encode()
        self.ttl_seconds = ttl_seconds
        self._used: set[str] = set()

    def _sign(self, payload: str) -> str:
        return hmac.new(self._secret, payload.encode(), hashlib.sha256).hexdigest()

    def issue(self, tool: str, params: dict, *, ttl_seconds: float | None = None) -> str:
        """Issue a one-time token bound to tool + exact parameters + expiry."""
        exp = int(time.time() + (ttl_seconds if ttl_seconds is not None else self.ttl_seconds))
        payload = f"{exp}.{tool}.{_digest(tool, params)}"
        return f"{exp}.{self._sign(payload)}"

    def verify_and_consume(self, tool: str, params: dict, token: str | None) -> None:
        """Verify and consume a token; raises ApprovalError on ANY mismatch."""
        if not token or "." not in token:
            raise ApprovalError("missing approval token")
        exp_s, sig = token.split(".", 1)
        try:
            exp = int(exp_s)
        except ValueError:
            raise ApprovalError("malformed approval token") from None
        if exp < time.time():
            raise ApprovalError("approval token expired")
        payload = f"{exp}.{tool}.{_digest(tool, params)}"
        expected = self._sign(payload)
        if not hmac.compare_digest(sig, expected):
            raise ApprovalError("approval token does not match tool/parameters")
        if token in self._used:
            raise ApprovalError("approval token already consumed")
        self._used.add(token)
