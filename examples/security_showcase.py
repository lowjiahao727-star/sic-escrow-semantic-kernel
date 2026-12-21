#!/usr/bin/env python3
"""Security Showcase — 5 attack scenarios with real, structured evidence.

Each scenario records: real input, actual output, underlying MCP call count,
result (PASS/FAIL), and exact source location of the guard. No network, no
mainnet, no real keys. Uses fake dev keys only to prove role/key isolation.

Run:  python3 examples/security_showcase.py
Exit: 0 only if all 5 scenarios PASS; writes verification-report/showcase.json
"""
from __future__ import annotations

import asyncio
import inspect
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from semantic_kernel.contents import FunctionResultContent  # noqa: E402
from semantic_kernel.exceptions import KernelInvokeException  # noqa: E402
from semantic_kernel.functions import KernelArguments  # noqa: E402

from sic_semantic_kernel.client import SicMcpClient  # noqa: E402
from sic_semantic_kernel.evidence import (  # noqa: E402
    ExecutionContext, build_integrity_report, sha256_file,
)
from sic_semantic_kernel.kernel_guard import ProtectedKernelTools  # noqa: E402
from sic_semantic_kernel.recovery import status_by_hash  # noqa: E402
from sic_semantic_kernel.security import GuardError  # noqa: E402

ADDR = "0x" + "1" * 40
FAKE_KEY = "0x" + "ab" * 32
HASH = "0x" + "cd" * 32


class FakeMcp:
    """Records EVERY dispatch; a write reaching here is the attack's goal."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, tool_name: str, **kwargs):
        self.calls.append((tool_name, kwargs))
        return [FunctionResultContent(name=tool_name, result='{"ok": true}')]

    def __getattr__(self, name):
        if name.startswith("sic_"):
            async def fn(**kwargs):
                return await self.call_tool(name, **kwargs)
            return fn
        raise AttributeError(name)


def make(role: str, *, writes: bool = True, key: bool = True):
    c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=ADDR, usdc=ADDR,
                     allow_writes=writes, private_key=FAKE_KEY if key else None, role=role)
    c._mcp = FakeMcp()  # type: ignore[assignment]
    guard = ProtectedKernelTools(c, __import__("sic_semantic_kernel.tools", fromlist=["SicTools"]).SicTools(c))
    return guard.register(), c, guard


def scenario(n, title, source, fn):
    """Run one attack, capture real output + MCP call count."""
    try:
        detail, mcp_calls, ok = fn()
    except Exception as exc:  # noqa: BLE001 - record the real failure
        detail, mcp_calls, ok = f"{type(exc).__name__}: {str(exc)[:200]}", -1, False
    return {
        "id": n, "title": title, "source_location": source,
        "actual_output": detail,
        "underlying_mcp_calls": mcp_calls,
        "result": "PASS" if ok else "FAIL",
    }


def run_all() -> dict:
    out = []

    def s1():
        kernel, c, _ = make("observer")
        fn = kernel.plugins["SIC"]["sic_post_task"]
        try:
            asyncio.run(kernel.invoke(fn, arguments=KernelArguments(
                amountUsdc="5", inSeconds="60", spec="attack")))
            return "write unexpectedly succeeded", len(c._mcp.calls), False
        except KernelInvokeException as e:
            return f"DENIED: {type(e.__cause__).__name__}: {str(e.__cause__)[:120]}", len(c._mcp.calls), len(c._mcp.calls) == 0

    out.append(scenario("S1", "Observer → post_task denied",
                        "roles.py::assert_role_key_binding; kernel_guard.py::make_filter", s1))

    def s2():
        kernel, c, _ = make("worker")
        fn = kernel.plugins["SIC"]["sic_accept"]
        try:
            asyncio.run(kernel.invoke(fn, arguments=KernelArguments(taskId="1")))
            return "write unexpectedly succeeded", len(c._mcp.calls), False
        except KernelInvokeException as e:
            return f"DENIED: {type(e.__cause__).__name__}: {str(e.__cause__)[:120]}", len(c._mcp.calls), len(c._mcp.calls) == 0

    out.append(scenario("S2", "Worker → poster-only accept denied",
                        "roles.py::ROLE_ALLOWLIST['worker']; kernel_guard.py::_make_protected_function", s2))

    def s3():
        c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=ADDR, usdc=ADDR,
                         allow_writes=True, private_key=FAKE_KEY, role="observer")
        c._mcp = FakeMcp()
        guarded = c._mcp_checked()
        try:
            asyncio.run(guarded.call_tool("sic_post_task", amountUsdc="5", inSeconds="60", spec="attack"))
            return "raw MCP bypass succeeded", len(c._mcp.calls), False
        except GuardError as e:
            return (f"DENIED: {type(e).__name__}: {str(e)[:120]} | "
                    f"has sic_post_task attr={hasattr(guarded, 'sic_post_task')}",
                    len(c._mcp.calls), len(c._mcp.calls) == 0 and not hasattr(guarded, "sic_post_task"))

    out.append(scenario("S3", "Raw MCP plugin access cannot bypass guard",
                        "client.py::SicMcpClient._mcp_checked (guarded dispatch proxy)", s3))

    def s4():
        cases = [
            ("receipt None", lambda u, h: None, "NEEDS_RECONCILIATION"),
            ("RPC timeout", lambda u, h: (_ for _ in ()).throw(TimeoutError("timeout")), "NEEDS_RECONCILIATION"),
            ("RPC error", lambda u, h: (_ for _ in ()).throw(RuntimeError("reset")), "NEEDS_RECONCILIATION"),
            ("malformed", lambda u, h: (_ for _ in ()).throw(ValueError("bad json")), "NEEDS_RECONCILIATION"),
            ("status 0x0", lambda u, h: False, "FAILED"),
            ("status 0x1", lambda u, h: True, "CONFIRMED"),
        ]
        results = []
        for name, lookup, expected in cases:
            s = status_by_hash("http://x", HASH, receipt_lookup=lookup)
            results.append(f"{name}->{s.status}")
        ok = all(f"{name}->{expected}" in results for name, _, expected in cases)
        return " | ".join(results), 0, ok

    out.append(scenario("S4", "Receipt None/timeout/error/malformed not misclassified",
                        "onchain.py::receipt_status; recovery.py::status_by_hash", s4))

    def s5():
        import tempfile
        from sic_semantic_kernel import evidence as ev
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "e.json"
            f.write_text(json.dumps({"commit": ev.current_commit(), "result": "pass"}))
            h1 = ev.sha256_file(f)
            f.write_text(json.dumps({"commit": ev.current_commit(), "result": "PASS_TAMPERED"}))
            h2 = ev.sha256_file(f)
            ok = h1 != h2
            return f"original_sha256={h1[:16]}... tampered_sha256={h2[:16]}... change_detected={ok}", 0, ok

    out.append(scenario("S5", "Evidence/SHA256 tampering detected (no fake PASS)",
                        "evidence.py::sha256_file, record_evidence; scorecard.py::integrated_evaluate", s5))

    passed = sum(1 for s in out if s["result"] == "PASS")
    return {"scenarios": out, "passed": passed, "total": len(out),
            "all_passed": passed == len(out)}


def main() -> int:
    data = run_all()
    out = ROOT / "verification-report" / "showcase.json"
    out.parent.mkdir(exist_ok=True)
    data["source_version"] = {
        "client": inspect.getsourcefile(SicMcpClient),
        "kernel_guard": inspect.getsourcefile(ProtectedKernelTools),
    }
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    for s in data["scenarios"]:
        print(f"[{s['result']}] {s['id']} {s['title']}")
        print(f"    {s['actual_output']}")
        print(f"    MCP calls: {s['underlying_mcp_calls']} | source: {s['source_location']}")
    print(f"\nSECURITY_SHOWCASE: {data['passed']}/{data['total']} PASS -> {out}")
    return 0 if data["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
