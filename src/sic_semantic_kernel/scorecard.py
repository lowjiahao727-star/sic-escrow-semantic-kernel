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


def main() -> int:
    """CLI: evaluate criteria and write verification-report artifacts."""
    out = ROOT / "verification-report"
    out.mkdir(exist_ok=True)
    results = evaluate()
    data = to_dict(results)
    (out / "scorecard.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    md = [
        "# Acceptance scorecard",
        "",
        "A criterion passes only with CODE + TEST(passing) + EVIDENCE.",
        "",
        f"**{data['summary']['passed']}/{data['summary']['total']} passed, "
        f"score {data['summary']['score']}/{data['summary']['max_score']}**",
        "",
        "| ID | Criterion | Code | Test | Evidence | Pass |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for c in data["criteria"]:
        md.append(
            f"| {c['id']} | {c['title'][:48]} | {int(c['code_ok'])} | "
            f"{int(c['test_ok'])} | {int(c['evidence_ok'])} | "
            f"{'PASS' if c['passed'] else 'FAIL'} |"
        )
    (out / "summary.md").write_text("\n".join(md), encoding="utf-8")
    print(f"scorecard: {data['summary']['passed']}/{data['summary']['total']} passed")
    return 0 if data["summary"]["passed"] == data["summary"]["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
