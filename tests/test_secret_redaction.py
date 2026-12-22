"""Round-2 P1: fake keys/tokens must never appear in repr/str/errors/logs/JSON."""

from __future__ import annotations

import json

import pytest

from sic_semantic_kernel.client import SicMcpClient
from sic_semantic_kernel.network import NetworkConfigError, probe_chain_id
from sic_semantic_kernel.security import build_env, redact, redact_url

FAKE_KEY = "0x" + "ab" * 32
FAKE_TOKEN = "FAKE_TOKEN_123456"
FAKE_API_KEY = "FAKE_APIKEY_987654"
RPC_WITH_SECRET = f"http://user:{FAKE_TOKEN}@127.0.0.1:18545/rpc?api_key={FAKE_API_KEY}&chain=31337"


def test_url_userinfo_and_query_hidden():
    safe = redact_url(RPC_WITH_SECRET)
    assert FAKE_TOKEN not in safe and FAKE_API_KEY not in safe
    assert "127.0.0.1" in safe and "chain=31337" in safe  # useful info kept


def test_client_repr_hides_url_and_key():
    c = SicMcpClient(rpc_url=RPC_WITH_SECRET, escrow="0x" + "1" * 40,
                     usdc="0x" + "2" * 40, private_key=FAKE_KEY, allow_writes=True, role="poster")
    r = repr(c)
    assert FAKE_KEY not in r and FAKE_TOKEN not in r and FAKE_API_KEY not in r
    assert "private_key=<redacted>" in r


def test_exception_hides_url_secret(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", FAKE_KEY)
    with pytest.raises(NetworkConfigError) as e:
        probe_chain_id("http://127.0.0.1:1?token=" + FAKE_TOKEN, timeout=1)
    msg = str(e.value)
    assert FAKE_TOKEN not in msg and FAKE_KEY not in msg


def test_build_env_no_key_for_observer(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", FAKE_KEY)
    env = build_env("http://127.0.0.1:1", "0xE", "0xU", allow_writes=True,
                    private_key=FAKE_KEY, role="observer")
    assert "SIC_PRIVATE_KEY" not in env
    assert FAKE_KEY not in json.dumps(env)


def test_redact_keeps_public_hash():
    tx = "0x" + "cd" * 32
    out = redact(f"key={FAKE_KEY} tx={tx}", secrets=(FAKE_KEY,))
    assert FAKE_KEY not in out and tx in out


def test_json_report_no_secret():
    c = SicMcpClient(rpc_url=RPC_WITH_SECRET, escrow="0x" + "1" * 40,
                     usdc="0x" + "2" * 40, private_key=FAKE_KEY, allow_writes=True, role="poster")
    d = {"repr": repr(c), "url": redact_url(c.rpc_url)}
    s = json.dumps(d)
    for secret in (FAKE_KEY, FAKE_TOKEN, FAKE_API_KEY):
        assert secret not in s


def test_agent_key_not_forwarded_to_other_agent(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", FAKE_KEY)
    e_poster = build_env("http://127.0.0.1:1", "0xE", "0xU", allow_writes=True,
                         private_key="0x" + "11" * 32, role="poster")
    e_worker = build_env("http://127.0.0.1:1", "0xE", "0xU", allow_writes=True,
                         private_key="0x" + "22" * 32, role="worker")
    assert e_poster["SIC_PRIVATE_KEY"] != e_worker["SIC_PRIVATE_KEY"]
    assert FAKE_KEY not in e_poster.values() and FAKE_KEY not in e_worker.values()


def test_agent_plugin_repr_and_str_hide_url_secret():
    from sic_semantic_kernel import SicSemanticKernelPlugin
    p = SicSemanticKernelPlugin(rpc_url=RPC_WITH_SECRET, escrow="0x" + "1" * 40,
                                usdc="0x" + "2" * 40)
    for s in (repr(p), str(p)):
        assert FAKE_TOKEN not in s and FAKE_API_KEY not in s
        assert "127.0.0.1" in s  # useful host kept for debugging


def test_key_resolution_consistent_between_frozen_and_env(monkeypatch):
    from sic_semantic_kernel.client import SicMcpClient
    from sic_semantic_kernel.security import build_env, resolve_key
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0x" + "ab" * 32)
    c = SicMcpClient(rpc_url="http://127.0.0.1:1", escrow="0x" + "1" * 40,
                     usdc="0x" + "2" * 40, role="poster", allow_writes=True, private_key=None)
    assert bool(resolve_key(c.private_key)) is True
    env = build_env(c.rpc_url, c.escrow, c.usdc, allow_writes=True,
                    private_key=c.private_key, role=c.role)
    assert "SIC_PRIVATE_KEY" in env  # frozen has_key must match this
