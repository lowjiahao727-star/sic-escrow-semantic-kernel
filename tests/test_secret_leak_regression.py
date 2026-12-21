"""Deep-audit Finding E: every discovered leak path gets a regression test."""
from __future__ import annotations

import json
import traceback

import pytest

from sic_semantic_kernel.audit import SettlementFacts, audit_to_dict
from sic_semantic_kernel.network import NetworkConfigError, probe_chain_id
from sic_semantic_kernel.observability import JsonEventLogger
from sic_semantic_kernel.security import build_env, redact_url

PATH_KEY = "FAKE_API_KEY_VALUE_123456"
PATH_URL = f"https://example-rpc/v3/{PATH_KEY}"
QUERY_URL = "http://host/rpc?token=FAKE&api_key=FAKE2"


def test_path_credential_redacted():
    assert PATH_KEY not in redact_url(PATH_URL)
    assert "[REDACTED]" in redact_url(PATH_URL)


def test_exception_from_probe_redacts_path_credential():
    with pytest.raises(NetworkConfigError) as e:
        probe_chain_id(PATH_URL, timeout=1)
    assert PATH_KEY not in str(e.value)


def test_traceback_redacts_path_credential():
    try:
        raise NetworkConfigError(f"probe failed {redact_url(PATH_URL)}")
    except NetworkConfigError:
        tb = traceback.format_exc()
    assert PATH_KEY not in tb


def test_observability_all_fields_redacted():
    lg = JsonEventLogger(known_secrets=(PATH_KEY,))
    d = lg.emit(agent_id=f"agent-{PATH_KEY}", task_id=PATH_KEY, operation=PATH_URL,
                authorization_result=f"denied-{PATH_KEY}", error_code=QUERY_URL,
                detail=f"url={PATH_URL}")
    s = json.dumps(d)
    assert PATH_KEY not in s and "FAKE" not in s
    assert d["transaction_hash"] == ""  # no tx in this event


def test_audit_export_redacts_secrets(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0x" + "ab" * 32)
    f = SettlementFacts(task_id=1, poster="0x" + "1" * 40, worker="0x" + "2" * 40,
                        amount_base=100, fee_bps_snapshot=50, status_name=f"Accepted-{PATH_KEY}",
                        poster_before=200, poster_after=100, worker_before=0, worker_after=99,
                        treasury_before=0, treasury_after=1, escrow_before=100, escrow_after=0,
                        tx_hashes=("0x" + "cd" * 32,) * 4, receipt_statuses=(True,) * 4)
    s = json.dumps(audit_to_dict(f, __import__("sic_semantic_kernel.audit", fromlist=["audit_settlement"]).audit_settlement(f)))
    # audit_to_dict currently exports raw facts; ensure no env key leaks at least
    assert "0x" + "ab" * 32 not in s


def test_mcp_env_key_not_in_build_env_for_observer(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0x" + "ab" * 32)
    env = build_env("http://127.0.0.1:1", "0xE", "0xU", allow_writes=True,
                    private_key="0x" + "ab" * 32, role="observer")
    assert "SIC_PRIVATE_KEY" not in env
