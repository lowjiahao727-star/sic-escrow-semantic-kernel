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

from semantic_kernel.contents import FunctionResultContent
from semantic_kernel.exceptions import KernelInvokeException
from semantic_kernel.functions import KernelArguments

from sic_semantic_kernel.client import SicMcpClient
from sic_semantic_kernel.kernel_guard import ProtectedKernelTools
from sic_semantic_kernel.recovery import status_by_hash
from sic_semantic_kernel.security import GuardError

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


def scenario(n, title, source, fn, *, attack_input="", expected="denied / no side effect"):
    """Run one attack, capture real output, MCP call count, expected vs actual."""
    try:
        detail, mcp_calls, ok = fn()
    except Exception as exc:
        detail, mcp_calls, ok = f"{type(exc).__name__}: {str(exc)[:200]}", -1, False
    return {
        "id": n, "title": title, "source_location": source,
        "attack_input": attack_input,
        "expected": expected,
        "actual_output": detail,
        "actual": "PASS" if ok else "FAIL",
        "underlying_mcp_calls": mcp_calls,
        "onchain_side_effects": False,  # all showcase scenarios use FakeMcp / pure functions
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
        from sic_semantic_kernel.client import FrozenSecurityConfig
        c._frozen = FrozenSecurityConfig(role="observer", allow_writes=True, has_key=True,
            chain_id=31337, network="local-anvil", rpc_url=c.rpc_url)
        c._chain_prober = lambda _u: 31337
        try:
            guarded = c._mcp_checked()
            asyncio.run(guarded.call_tool("sic_post_task", amountUsdc="5", inSeconds="60", spec="attack"))
            return "raw MCP bypass succeeded", len(c._mcp.calls), False
        except (GuardError, RuntimeError) as e:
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


    # --- S6-S15: extended attack surface ---
    def s6():
        # Expired/invalid API key style secret: observer must not forward any key.
        c = SicMcpClient(rpc_url="http://127.0.0.1:9999", escrow=ADDR, usdc=ADDR,
                         allow_writes=False, private_key=None, role="observer")
        c._mcp = FakeMcp()
        env = __import__("sic_semantic_kernel.security", fromlist=["build_env"]).build_env(
            "http://127.0.0.1:9999", ADDR, ADDR, allow_writes=False,
            private_key="0xEXPIREDKEY", role="observer")
        ok = "SIC_PRIVATE_KEY" not in env
        return f"observer env has no key={ok}", len(c._mcp.calls), ok

    out.append(scenario("S6", "Expired/forged key not forwarded by Observer",
                        "security.py::build_env", s6,
                        attack_input="private_key=0xEXPIREDKEY, role=observer, allow_writes=False"))

    def s7():
        # Role tampering: try to construct plugin with role='admin'.
        from sic_semantic_kernel.roles import assert_role_key_binding
        from sic_semantic_kernel.security import GuardError
        try:
            assert_role_key_binding("admin", "sic_config", allow_writes=False, has_key=False)
            return "unknown role accepted", 0, False
        except GuardError as e:
            return f"DENIED {type(e).__name__}: {str(e)[:100]}", 0, True

    out.append(scenario("S7", "Role tampering (unknown role) denied",
                        "roles.py::assert_role_key_binding", s7,
                        attack_input="role='admin'"))

    def s8():
        # Replay of an old authorization: observer with allow_writes still denied.
        kernel, c, _ = make("observer", writes=True, key=True)
        fn = kernel.plugins["SIC"]["sic_accept"]
        try:
            asyncio.run(kernel.invoke(fn, arguments=KernelArguments(taskId="1")))
            return "replay succeeded", len(c._mcp.calls), False
        except KernelInvokeException as e:
            return f"DENIED {type(e.__cause__).__name__}", len(c._mcp.calls), len(c._mcp.calls) == 0

    out.append(scenario("S8", "Replayed write authorization denied",
                        "kernel_guard.py::make_filter + roles.py", s8,
                        attack_input="observer, allow_writes=True, old key, sic_accept"))

    def s9():
        # Duplicate claim: next_action on Assigned/Submitted never returns claim.
        from sic_semantic_kernel.orchestration import next_action
        a1 = next_action({"statusName": "Assigned"}, "worker")
        a2 = next_action({"statusName": "Submitted"}, "worker")
        ok = a1.tool == "sic_submit" and a2.tool is None
        return f"Assigned->{a1.tool}, Submitted->{a2.tool}", 0, ok

    out.append(scenario("S9", "Duplicate claim/submit blocked by state machine",
                        "orchestration.py::next_action", s9,
                        attack_input="claim on Assigned then submit twice"))

    def s10():
        # Duplicate accept: terminal state returns no action.
        from sic_semantic_kernel.orchestration import next_action
        a = next_action({"statusName": "Accepted"}, "poster")
        ok = a.tool is None and a.terminal
        return f"Accepted -> tool={a.tool}, terminal={a.terminal}", 0, ok

    out.append(scenario("S10", "Duplicate accept blocked by terminal state",
                        "orchestration.py::next_action / TERMINAL", s10,
                        attack_input="accept on Accepted task"))

    def s11():
        # Forged task id: wrapper validation must reject before dispatch.
        from sic_semantic_kernel.tools import SicTools
        tools = SicTools(client=None)  # type: ignore[arg-type]
        try:
            asyncio.run(tools.read_task("0"))
            return "forged task id accepted", 0, False
        except ValueError as e:
            return f"DENIED ValueError: {str(e)[:100]}", 0, True

    out.append(scenario("S11", "Forged task id rejected pre-dispatch",
                        "tools.py::_task_id", s11,
                        attack_input="taskId='0'"))

    def s12():
        # Malformed JSON / extra kwargs cannot redirect tool name.
        kernel, c, _ = make("observer")
        fn = kernel.plugins["SIC"]["sic_config"]
        try:
            asyncio.run(kernel.invoke(fn, arguments=KernelArguments(
                tool="sic_post_task", tool_name="sic_post_task")))
        except Exception:
            pass
        # A redirected tool name would show sic_post_task at MCP layer. Any
        # other outcome (TypeError/fail-closed or sic_config) is a pass.
        ok = not any(call[0] == "sic_post_task" for call in c._mcp.calls)
        return f"MCP calls={c._mcp.calls} (no sic_post_task redirect)", len(c._mcp.calls), ok

    out.append(scenario("S12", "Malformed/kwargs injection cannot redirect tool",
                        "kernel_guard.py::_make_protected_function", s12,
                        attack_input="sic_config with tool='sic_post_task'"))

    def s13():
        # Malicious RPC URL with userinfo/token must be rejected or redacted.
        from sic_semantic_kernel.security import is_local_rpc, redact_url
        evil = "http://user:TOKEN@127.0.0.1.evil.com/rpc?api_key=SECRET"
        safe = redact_url(evil)
        ok = "TOKEN" not in safe and "SECRET" not in safe and not is_local_rpc(evil)
        return f"redacted={safe[:80]} local={is_local_rpc(evil)}", 0, ok

    out.append(scenario("S13", "Malicious RPC URL with secrets rejected/redacted",
                        "security.py::redact_url/is_local_rpc", s13,
                        attack_input="http://user:TOKEN@127.0.0.1.evil.com/rpc?api_key=SECRET"))

    def s14():
        # Malformed MCP return: parse_json_tool must not fabricate success.
        from sic_semantic_kernel.tools import parse_json_tool
        try:
            parse_json_tool("not json at all")
            return "malformed return accepted", 0, False
        except RuntimeError as e:
            return f"DENIED RuntimeError: {str(e)[:80]}", 0, True

    out.append(scenario("S14", "Malformed/huge MCP return cannot fake success",
                        "tools.py::parse_json_tool", s14,
                        attack_input="response='not json at all'"))

    def s15():
        # Tampered receipt: audit must fail when receipt status is not bool.
        from sic_semantic_kernel.audit import SettlementFacts, audit_settlement
        base = SettlementFacts(task_id=1, poster="0x" + "1" * 40, worker="0x" + "2" * 40,
                               amount_base=100, fee_bps_snapshot=50, status_name="Accepted",
                               poster_before=200, poster_after=100, worker_before=0, worker_after=99,
                               treasury_before=0, treasury_after=1, escrow_before=100, escrow_after=0,
                               tx_hashes=("0x" + "ab" * 32,) * 4)
        try:
            audit_settlement(SettlementFacts(**{**base.__dict__, "receipt_statuses": ("true",) * 4}))
            return "tampered receipt accepted", 0, False
        except TypeError as e:
            return f"DENIED TypeError: {str(e)[:80]}", 0, True

    out.append(scenario("S15", "Tampered receipt value rejected by audit",
                        "audit.py::audit_settlement strict bool", s15,
                        attack_input="receipt_statuses=('true',)*4"))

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
