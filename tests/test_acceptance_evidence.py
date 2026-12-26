"""Keep the single-command issue #111 evidence path reviewable."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_canonical_verifier_and_issue_evidence_are_present():
    verifier = ROOT / "verify.sh"
    evidence = ROOT / "docs/acceptance-evidence.md"
    workflow = ROOT / ".github/workflows/ci.yml"

    assert verifier.is_file()
    assert evidence.is_file()
    assert workflow.is_file()

    verifier_text = verifier.read_text(encoding="utf-8")
    evidence_text = evidence.read_text(encoding="utf-8")
    workflow_text = workflow.read_text(encoding="utf-8")

    for needle in (
        "scripts/showcase.sh",
        "scripts/verify-all.sh",
        "verify_evidence_manifest.py",
        "unset SIC_MAINNET",
        "SIC_MCP_ALLOW_WRITES=false",
    ):
        assert needle in verifier_text

    for needle in (
        "issue #111",
        "sic-escrow-mcp",
        "DeployLocal.s.sol",
        "post → claim → submit → accept",
        "PR #126",
        "No private key",
        "src/sic_semantic_kernel/security.py",
    ):
        assert needle in evidence_text

    assert "./verify.sh" in workflow_text
