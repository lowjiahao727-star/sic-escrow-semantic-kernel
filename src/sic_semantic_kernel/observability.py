"""Structured JSON observability (Ultimate P1).

Every event is a single JSON object with a stable schema:
  timestamp, agent_id, task_id, operation, authorization_result,
  mcp_call_count, transaction_hash, receipt_status, error_code.

Secrets are redacted at emission time (URLs and known keys). No raw private
key, token, or sensitive RPC query is ever written. Events can be correlated
by task_id through the full lifecycle.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .security import redact, redact_url

_HEX64 = re.compile(r"0x[0-9a-fA-F]{64}")


def _redact_free_text(text: str) -> str:
    """Redact secret-shaped values in free text; tx hashes live in their own
    dedicated field and are intentionally preserved there."""
    # Redact URLs FIRST (structured parse), then free text. Reversing this
    # order can mutate a URL into an unparseable shape before redact_url sees
    # it, losing the host and producing '[redacted-url]'.
    out = text
    if "http://" in out or "https://" in out:
        out = re.sub(r"https?://[^\s]+", lambda m: redact_url(m.group(0)), out)
    out = redact(out)
    out = _HEX64.sub("[REDACTED]", out)
    # URL userinfo / sensitive query values even without http scheme markers.
    out = re.sub(r"(?i)(token|api_key|apikey|secret|password)=([^&\s]+)", r"\1=[REDACTED]", out)
    return out

EVENT_FIELDS = ("timestamp", "agent_id", "task_id", "operation", "authorization_result",
                "mcp_call_count", "transaction_hash", "receipt_status", "error_code")


@dataclass
class Event:
    timestamp: float = field(default_factory=time.time)
    agent_id: str = ""
    task_id: str = ""
    operation: str = ""
    authorization_result: str = ""  # allowed | denied | n/a
    mcp_call_count: int = 0
    transaction_hash: str = ""
    receipt_status: str = ""  # CONFIRMED | FAILED | NEEDS_RECONCILIATION | INVALID_HASH
    error_code: str = ""
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return {
            "timestamp": d["timestamp"],
            "agent_id": _redact_free_text(d["agent_id"]),
            "task_id": _redact_free_text(d["task_id"]),
            "operation": _redact_free_text(d["operation"]),
            "authorization_result": _redact_free_text(d["authorization_result"]),
            "mcp_call_count": d["mcp_call_count"],
            "transaction_hash": d["transaction_hash"],  # public hash, preserve
            "receipt_status": _redact_free_text(d["receipt_status"]),
            "error_code": _redact_free_text(d["error_code"]),
            "detail": _redact_free_text(d["detail"]),
        }


class SecretRedactingFilter(logging.Filter):
    """Logging filter that redacts known secrets from any formatted message."""

    def filter(self, record: logging.LogRecord) -> bool:
        safe = _redact_free_text(record.getMessage())
        record.msg = safe
        record.args = ()
        return True


class JsonEventLogger:
    """Append-only structured event sink with an in-memory list for evidence."""

    def __init__(self, known_secrets: tuple[str, ...] = ()) -> None:
        self.events: list[dict[str, Any]] = []
        self.known_secrets = tuple(known_secrets)
        self.logger = logging.getLogger("sic_semantic_kernel.observability")
        self.logger.addFilter(SecretRedactingFilter())

    def emit(self, **kwargs: Any) -> dict[str, Any]:
        ev = Event(**kwargs)
        d = ev.to_dict()
        # Final pass: redact any explicitly registered secret (e.g. a rotated
        # key not present in env) across every string field.
        for secret in self.known_secrets:
            if secret and len(secret) >= 8:
                for k, v in list(d.items()):
                    if isinstance(v, str) and k != "transaction_hash":
                        d[k] = v.replace(secret, "[REDACTED]")
        self.events.append(d)
        self.logger.info(json.dumps(d, ensure_ascii=False))
        return d

    def for_task(self, task_id: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["task_id"] == task_id]

    def dump(self) -> list[dict[str, Any]]:
        return list(self.events)
