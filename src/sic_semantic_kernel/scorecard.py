"""Acceptance-criteria scorecard (spec-driven, evidence-gated).

Every criterion passes only when it has THREE things:
  1. CODE   - a real source file implementing it,
  2. TEST   - a test file that actually passes,
  3. EVIDENCE - a captured, non-empty run artifact proving it executed.

A criterion with code but no test, or a test but no evidence, is NOT passed.
This mirrors the bounty reviewer's standard: "每项必须有代码、测试和运行证据
才能算通过".

No network calls and no secrets here. Paths are relative to the repo root.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Criterion:
    id: str
    title: str
    # relative paths from repo root
    code: tuple[str, ...] = ()
    tests: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    # optional test node id to run specifically (e.g. "tests/test_network.py")
    pytest_target: str | None = None
    # result of the last evaluation
    code_ok: bool = False
    test_ok: bool = False
    evidence_ok: bool = False
    test_detail: str = ""
    evidence_detail: str = ""

    @property
    def passed(self) -> bool:
        return self.code_ok and self.test_ok and self.evidence_ok

    @property
    def score(self) -> int:
        return int(self.code_ok) + int(self.test_ok) + int(self.evidence_ok)


# The criteria below are grounded in the actual issue #111 acceptance criteria
# plus the operator's upgrade spec. Each maps to real files in this repo.
CRITERIA: tuple[Criterion, ...] = (
    Criterion(
        id="C01",
        title="公开仓库 + MIT + 通过 sic-escrow-mcp 调用 SIC (15 工具)",
        code=("src/sic_semantic_kernel/client.py", "src/sic_semantic_kernel/tools.py"),
        tests=("tests/test_safety.py",),
        evidence=("examples/anvil-real-run.txt",),
        pytest_target="tests/test_safety.py",
    ),
    Criterion(
        id="C02",
        title="一条命令的本地 Anvil 演示 (SDK settlement + SK read tools)",
        code=("examples/two_agent_demo.py",),
        tests=("tests/test_integration.py",),
        evidence=("examples/anvil-real-run.txt",),
        pytest_target="tests/test_integration.py",
    ),
    Criterion(
        id="C03",
        title="完整生命周期 POST→CLAIM→SUBMIT→ACCEPT 全部经 SK 写工具",
        code=("examples/sk_writes_demo.py", "src/sic_semantic_kernel/agents.py"),
        tests=("tests/test_integration.py",),
        evidence=("examples/sk-writes-real-run.txt",),
        pytest_target="tests/test_integration.py",
    ),
    Criterion(
        id="C04",
        title="README 说明安装运行 + 链接 SIC/live task board/npx",
        code=("README.md",),
        tests=("tests/test_docs.py",),
        evidence=("verification-report/summary.md",),
        pytest_target="tests/test_docs.py",
    ),
    Criterion(
        id="C05",
        title="安全默认: dry-run / 只读 / mainnet opt-in / 未知工具拒绝",
        code=("src/sic_semantic_kernel/security.py",),
        tests=("tests/test_safety.py",),
        evidence=("verification-report/security-results.json",),
        pytest_target="tests/test_safety.py",
    ),
    Criterion(
        id="C06",
        title="网络与合约校验: chainId 探测 + 显式地址 + 拒绝主网地址误用",
        code=("src/sic_semantic_kernel/network.py", "src/sic_semantic_kernel/client.py"),
        tests=("tests/test_network.py",),
        evidence=("verification-report/security-results.json",),
        pytest_target="tests/test_network.py",
    ),
    Criterion(
        id="C07",
        title="角色授权 Poster/Worker/Observer 允许列表 + 负向测试",
        code=("src/sic_semantic_kernel/roles.py",),
        tests=("tests/test_roles.py",),
        evidence=("verification-report/security-results.json",),
        pytest_target="tests/test_roles.py",
    ),
    Criterion(
        id="C08",
        title="一键复现 verify-all.sh (依赖/部署/测试/清理/绝不写主网)",
        code=("scripts/verify-all.sh",),
        tests=("tests/test_verify_script.py",),
        evidence=("verification-report/test-results.json",),
        pytest_target="tests/test_verify_script.py",
    ),
    Criterion(
        id="C09",
        title="独立结算审计: 任务/费率/净额/余额对账 + JSON/MD 报告",
        code=("src/sic_semantic_kernel/audit.py",),
        tests=("tests/test_audit.py",),
        evidence=("verification-report/balance-reconciliation.json",),
        pytest_target="tests/test_audit.py",
    ),
    Criterion(
        id="C10",
        title="CI 实际跑通 (3.11/3.12/3.13) + 测试产物",
        code=(".github/workflows/ci.yml",),
        tests=("tests/test_safety.py",),
        evidence=("verification-report/ci-results.json",),
        pytest_target="tests/test_safety.py",
    ),
)


def _nonempty(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def evaluate(
    criteria: tuple[Criterion, ...] = CRITERIA,
    run_pytest: bool = True,
    pytest_runner: Callable[[str], tuple[bool, str]] | None = None,
) -> list[Criterion]:
    """Evaluate every criterion against real files + real test runs."""
    results: list[Criterion] = []
    for c in criteria:
        c.code_ok = all(_nonempty(ROOT / p) for p in c.code)
        c.evidence_ok = all(_nonempty(ROOT / p) for p in c.evidence)
        if c.pytest_target and run_pytest:
            files_exist = all(_nonempty(ROOT / p) for p in c.tests)
            if not files_exist:
                c.test_ok, c.test_detail = False, "test file(s) missing"
            elif pytest_runner is not None:
                c.test_ok, c.test_detail = pytest_runner(c.pytest_target)
            else:
                ok, out = _run_pytest(c.pytest_target)
                c.test_ok, c.test_detail = ok, out[-400:]
        else:
            c.test_ok = all(_nonempty(ROOT / p) for p in c.tests)
            c.test_detail = "file-existence only (pytest disabled)"
        results.append(c)
    return results


def _run_pytest(target: str) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", target, "-q"],
            cwd=ROOT, capture_output=True, text=True, timeout=300, check=False,
        )
        out = proc.stdout + proc.stderr
        return proc.returncode == 0, out
    except Exception as exc:
        return False, f"pytest runner error: {type(exc).__name__}"


def to_dict(results: list[Criterion]) -> dict:
    return {
        "summary": {
            "total": len(results),
            "passed": sum(1 for c in results if c.passed),
            "max_score": 3 * len(results),
            "score": sum(c.score for c in results),
        },
        "criteria": [
            {**asdict(c), "passed": c.passed, "score": c.score}
            for c in results
        ],
    }


def main(*, allow_not_verified: bool = False) -> int:
    """CLI: evaluate criteria and write verification-report artifacts.

    By default NOT VERIFIED / NOT RUN / integrity failure exit non-zero (F4).
    `allow_not_verified=True` is an explicit opt-in for local showcase runs
    where CI has not executed yet; it still fails on FAIL>0 or bad integrity.
    """
    out = ROOT / "verification-report"
    out.mkdir(exist_ok=True)
    # Round-3: evidence-driven evaluation (full suite + evidence.py validation).
    data = integrated_evaluate()
    (out / "scorecard.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    (out / "scorecard-integrity.json").write_text(
        json.dumps(data["integrity"], indent=2), encoding="utf-8")
    md = [
        "# Acceptance scorecard",
        "",
        "A criterion passes only with CODE + TEST(passing) + EVIDENCE.",
        "",
        f"**{data['summary']['PASS']}/{data['summary']['total']} PASS, "
        f"FAIL={data['summary']['FAIL']}, NOT VERIFIED={data['summary']['NOT VERIFIED']}, "
        f"NOT RUN={data['summary']['NOT RUN']}**",
        "",
        "| ID | Criterion | Code | Test | Evidence | Pass |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for c in data["criteria"]:
        md.append(
            f"| {c['id']} | {c['title'][:48]} | {int(c['code_ok'])} | "
            f"{int(c['test_ok'])} | {int(c['evidence_ok'])} | {c['status']} |"
        )
    (out / "summary.md").write_text("\n".join(md), encoding="utf-8")
    print(f"scorecard: {data['summary']['PASS']}/{data['summary']['total']} PASS")
    # F4: incomplete evidence is NOT a pass. NOT VERIFIED / NOT RUN / integrity
    # failure must produce a non-zero exit code so CI cannot report fake green.
    s = data["summary"]
    strict_ok = (s["FAIL"] == 0 and data["integrity"]["integrity_ok"]
                 and s["NOT VERIFIED"] == 0 and s["NOT RUN"] == 0
                 and s["PASS"] == s["total"])
    # Explicit opt-in for local showcase: allow ONLY the absence of external CI
    # evidence (C10). Integrity failures (tampered hashes, stale evidence, a bad
    # manifest), failing tests, FAIL / NOT RUN criteria and a commit mismatch
    # still exit non-zero in BOTH modes.
    not_verified_ids = {c["id"] for c in data["criteria"] if c["status"] == "NOT VERIFIED"}
    local_ok = (
        s["FAIL"] == 0
        and s["NOT RUN"] == 0
        and s["test_exit_code"] == 0
        and data["integrity"]["integrity_ok_local"]
        and data["integrity"]["current_commit"] == s["commit"]
        and not_verified_ids <= {"C10"}
        and s["PASS"] + s["NOT VERIFIED"] == s["total"]
    )
    ok = strict_ok if not allow_not_verified else local_ok
    return 0 if ok else 1




def integrated_evaluate(run_tests: bool = True) -> dict:
    """Round-3: evidence-driven evaluation.

    Runs the FULL suite once (real exit code), validates every evidence file
    through evidence.py (commit binding, non-empty, SHA256 recomputed), and
    assigns an explicit status per criterion:
      PASS           - code + test passing + evidence fresh & hashed
      FAIL           - test failed OR evidence stale/tampered
      NOT VERIFIED   - code present but evidence missing/incomplete
      NOT RUN        - no test target configured
    No manual PASS; a file merely existing is not enough.
    """
    from . import evidence as ev

    # 1) Real full-suite run (single source of truth for test_ok).
    exit_code, test_count, tail = 1, 0, "not run"
    if run_tests:
        exit_code, test_count, tail = _run_full_suite()
    ctx = ev.ExecutionContext()
    ctx.finalize(exit_code=exit_code, test_count=test_count)

    # 2) Validate all evidence via evidence.py (not just file existence).
    all_evidence = sorted({p for c in CRITERIA for p in c.evidence})
    integrity = ev.build_integrity_report(all_evidence, ctx)
    evidence_by_path = {e["path"]: e for e in integrity["evidence"]}

    # 3) Status per criterion.
    criteria_out = []
    for c in CRITERIA:
        code_ok = all(_nonempty(ROOT / p) for p in c.code)
        test_files_ok = all(_nonempty(ROOT / p) for p in c.tests)
        ev_records = [evidence_by_path.get(p, {}) for p in c.evidence]
        if c.id == "C10":
            # C10 must use a REAL, current-commit CI run with all jobs success.
            try:
                ci = json.loads((ROOT / "verification-report/ci-results.json").read_text(encoding="utf-8"))
            except Exception:
                ci = {}
            head = ev.current_commit()
            jobs = ci.get("jobs", {})
            ci_ok = (
                ci.get("head_commit") == head
                and ci.get("conclusion") == "success"
                and bool(jobs)
                and all(v == "success" for v in jobs.values())
            )
            ev_ok = ci_ok
        else:
            ev_ok = (
                all(r.get("nonempty") for r in ev_records)
                and all(r.get("sha256") for r in ev_records)
                and not any(r.get("path") in integrity["stale_evidence"] for r in ev_records)
                and all(not r.get("commit") or r.get("commit") == ev.current_commit() for r in ev_records)
            )
        if c.pytest_target is None:
            status = "NOT RUN"
        elif exit_code != 0 or not test_files_ok:
            status = "FAIL"
        elif not code_ok or not ev_ok:
            status = "NOT VERIFIED"
        else:
            status = "PASS"
        criteria_out.append({
            "id": c.id, "title": c.title, "status": status,
            "code_ok": code_ok, "test_ok": test_files_ok and exit_code == 0,
            "evidence_ok": ev_ok,
            "evidence": [{"path": r.get("path"), "sha256": r.get("sha256"),
                          "commit": r.get("commit")} for r in ev_records],
        })

    summary = {
        "total": len(criteria_out),
        "PASS": sum(1 for c in criteria_out if c["status"] == "PASS"),
        "FAIL": sum(1 for c in criteria_out if c["status"] == "FAIL"),
        "NOT VERIFIED": sum(1 for c in criteria_out if c["status"] == "NOT VERIFIED"),
        "NOT RUN": sum(1 for c in criteria_out if c["status"] == "NOT RUN"),
        "test_exit_code": exit_code,
        "test_count": test_count,
        "test_tail": tail,
        "integrity_ok": integrity["integrity_ok"],
        "commit": ev.current_commit(),
        "branch": ev.current_branch(),
    }
    return {"summary": summary, "criteria": criteria_out,
            "execution": ctx.to_dict(), "integrity": integrity}


def _run_full_suite() -> tuple[int, int, str]:
    import re
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=no"],
            cwd=ROOT, capture_output=True, text=True, timeout=600, check=False,
        )
        out = (proc.stdout + proc.stderr).strip()
        tail = out.splitlines()[-1] if out else ""
        m = re.search(r"(\d+) passed", tail)
        return proc.returncode, int(m.group(1)) if m else 0, tail
    except Exception as exc:
        return 1, 0, f"pytest error: {type(exc).__name__}"


if __name__ == "__main__":
    import sys
    raise SystemExit(main(allow_not_verified="--allow-not-verified" in sys.argv[1:]))
