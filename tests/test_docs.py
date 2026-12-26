"""C04: README must document install/run and link SIC, task board, npx."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_links_and_commands():
    s = (ROOT / "README.md").read_text(encoding="utf-8")
    for needle in [
        "pip install -e .",
        "./verify.sh",
        "docs/acceptance-evidence.md",
        "github.com/siccfo/sic-escrow",
        "siccfo.github.io/sic-escrow",
        "npx -y sic-escrow-mcp",
        "examples/two_agent_demo.py --execute",
        "examples/sk_writes_demo.py --execute",
        "Permission matrix",
        "Supported networks",
        "MCP tool list",
        "Two-agent lifecycle",
        "Troubleshooting",
        "Verification report",
        "Requirements",
        "Authorship",
        "not independently audited",
    ]:
        assert needle in s, f"README missing: {needle}"
