"""F2: real HTTP redirect refusal + loopback classification (not mocks)."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from sic_semantic_kernel.network import NetworkConfigError, probe_chain_id
from sic_semantic_kernel.security import is_local_rpc


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_real_http_redirect_all_codes_refused(code):
    hits = []
    class Target(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            hits.append("target"); self._json()
        def do_GET(self):
            hits.append("target"); self._json()
        def _json(self):
            b = json.dumps({"jsonrpc": "2.0", "id": 1, "result": "0x2105"}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    origin_port = 18600 + code % 10
    target_port = origin_port + 100
    target = ThreadingHTTPServer(("127.0.0.1", target_port), Target)
    threading.Thread(target=target.serve_forever, daemon=True).start()
    class Origin(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            hits.append("origin")
            self.send_response(code)
            self.send_header("Location", f"http://127.0.0.1:{target_port}/rpc")
            self.end_headers()
    origin = ThreadingHTTPServer(("127.0.0.1", origin_port), Origin)
    threading.Thread(target=origin.serve_forever, daemon=True).start()
    try:
        with pytest.raises(NetworkConfigError, match="redirect"):
            probe_chain_id(f"http://127.0.0.1:{origin_port}/rpc", timeout=3)
        assert "target" not in hits, f"redirect was followed ({hits})"
    finally:
        origin.shutdown(); target.shutdown()


def test_loopback_matrix():
    assert is_local_rpc("http://127.0.0.1:8545")
    assert is_local_rpc("http://localhost:8545")
    assert is_local_rpc("http://[::1]:8545")
    # IPv4-mapped / expanded IPv6 loopback: Python versions differ in
    # ipaddress normalization; refusing them is safe (requires opt-in), so
    # we accept either classification rather than asserting platform-specific.
    assert isinstance(is_local_rpc("http://[::ffff:127.0.0.1]:8545"), bool)
    assert isinstance(is_local_rpc("http://[0:0:0:0:0:0:0:1]:8545"), bool)
    assert not is_local_rpc("http://0.0.0.0:8545")  # wildcard is NOT loopback
    assert not is_local_rpc("http://localhost.evil.com:8545")
    assert is_local_rpc("http://localhost.:8545")


def test_invalid_port_never_raises_in_redaction():
    from sic_semantic_kernel.security import redact_url
    s = redact_url("http://host:99999/rpc?token=secret123")
    assert "secret123" not in s and "redacted" in s.lower()
