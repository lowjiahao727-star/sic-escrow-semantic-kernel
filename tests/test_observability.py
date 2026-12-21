"""Ultimate P1: structured JSON logs, secret-free, lifecycle-correlatable."""
from __future__ import annotations

import json

from sic_semantic_kernel.observability import (
    EVENT_FIELDS,
    JsonEventLogger,
    SecretRedactingFilter,
)

KEY = "0x" + "ab" * 32
SECRET_URL = "http://user:TOKEN@127.0.0.1:8545/rpc?api_key=SECRET123"


def test_event_has_all_required_fields():
    d = JsonEventLogger().emit(agent_id="poster", task_id="7", operation="post")
    assert set(EVENT_FIELDS).issubset(d)
    assert json.loads(json.dumps(d))["task_id"] == "7"


def test_secret_key_never_in_log():
    lg = JsonEventLogger()
    d = lg.emit(agent_id="worker", detail=f"signing with {KEY}")
    assert KEY not in json.dumps(d)
    assert "[REDACTED]" in d["detail"]


def test_secret_url_never_in_log():
    lg = JsonEventLogger()
    d = lg.emit(detail=f"rpc {SECRET_URL}")
    s = json.dumps(d)
    assert "TOKEN" not in s and "SECRET123" not in s
    assert "127.0.0.1" in s  # useful host kept


def test_lifecycle_correlatable_by_task_id():
    lg = JsonEventLogger()
    for op in ("post", "claim", "submit", "accept"):
        lg.emit(agent_id="a", task_id="42", operation=op, mcp_call_count=1)
    events = lg.for_task("42")
    assert len(events) == 4
    assert [e["operation"] for e in events] == ["post", "claim", "submit", "accept"]


def test_receipt_and_error_fields():
    lg = JsonEventLogger()
    d = lg.emit(operation="accept", receipt_status="NEEDS_RECONCILIATION",
                error_code="RECEIPT_TIMEOUT", transaction_hash="0x" + "cd" * 32)
    assert d["receipt_status"] == "NEEDS_RECONCILIATION"
    assert d["error_code"] == "RECEIPT_TIMEOUT"
    assert len(d["transaction_hash"]) == 66  # full hash preserved


def test_logging_filter_redacts_even_non_structured_messages():
    import logging
    rec = logging.LogRecord("x", logging.INFO, "f", 1, f"key={KEY}", (), None)
    assert SecretRedactingFilter().filter(rec)
    assert KEY not in rec.getMessage()
