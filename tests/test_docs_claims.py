"""Machine-check README claims against the code (and a clean-venv install)."""
from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile
import tomllib

ROOT = pathlib.Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_readme_quickstart_command_exists():
    assert 'pip install -e ".[dev]"' in README
    assert "./scripts/showcase.sh" in README
    assert "./scripts/quickstart.sh" in README
    assert (ROOT / "scripts" / "quickstart.sh").exists()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert f"v{project['project']['version']}" in README
    assert "SIC production guardrails" in README
    assert (ROOT / "scripts" / "showcase.sh").exists()
    assert (ROOT / "pyproject.toml").read_text(encoding="utf-8").count('dev = [') == 1


def test_readme_prerequisites_versions():
    assert "Node 20+" in README
    assert "Foundry 1.11" in README
    dev = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'mcp==' in dev and 'pytest==' in dev and 'ruff==' in dev and 'mypy==' in dev


def test_readme_mcp_version_matches_code():
    from sic_semantic_kernel.version import PINNED_MCP_VERSION
    assert f"sic-escrow-mcp@{PINNED_MCP_VERSION}" in README
    ver = (ROOT / "src/sic_semantic_kernel/version.py").read_text()
    assert f'PINNED_MCP_VERSION = "{PINNED_MCP_VERSION}"' in ver
    assert 'MCP_PACKAGE = "sic-escrow-mcp"' in ver


def test_readme_tool_count_matches_code():
    from sic_semantic_kernel.security import ALL_TOOLS
    assert "15 SIC tools" in README or "15 tools" in README
    assert len(ALL_TOOLS) == 15


def test_readme_env_vars_exist_in_code():
    code = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "src").rglob("*.py"))
    for var in ("SIC_MAINNET", "SIC_MCP_ALLOW_WRITES", "SIC_PRIVATE_KEY",
                "SIC_RPC_URL", "SIC_ESCROW_ADDRESS", "SIC_USDC_ADDRESS"):
        assert var in README, var
        assert var in code, var


def test_readme_amount_claims_match_examples():
    assert "1 USDC" in README
    sk = (ROOT / "examples" / "sk_writes_demo.py").read_text(encoding="utf-8")
    assert 'amountUsdc="1"' in sk
    agent = (ROOT / "examples" / "sk_agent_demo.py").read_text(encoding="utf-8")
    assert 'amountUsdc="1"' in agent
    two = (ROOT / "examples" / "two_agent_demo.py").read_text(encoding="utf-8")
    assert "postTask(1000000n" in two


def test_readme_links_present():
    for url in ("https://github.com/siccfo/sic-escrow",
                "https://siccfo.github.io/sic-escrow/",
                "https://github.com/siccfo/sic-escrow/issues/111"):
        assert url in README, url


def test_maintainer_review_packet_is_discoverable_and_complete():
    packet = ROOT / "docs" / "maintainer-review-packet.md"
    assert packet.exists()
    assert "docs/maintainer-review-packet.md" in README
    packet_text = packet.read_text(encoding="utf-8")
    for required in (
        "https://github.com/siccfo/sic-escrow/issues/111",
        "https://github.com/siccfo/sic-escrow/pull/126",
        "https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/releases/tag/v0.2.2",
        "https://github.com/lowjiahao727-star/sic-escrow-semantic-kernel/actions/runs/52095671054",
        "96625d79ba89cc2cf749b8e91ad283aa8b6727bc",
        "./verify.sh",
        "npx -y sic-escrow-mcp@0.1.0",
        "pip install sic-escrow-semantic-kernel==0.2.2",
        "Public MIT repository",
        "Safe by default",
    ):
        assert required in packet_text
    for relative in (
        "../pyproject.toml",
        "../README.md",
        "../verify.sh",
        "../scripts/showcase.sh",
        "acceptance-evidence.md",
        "security-evidence.md",
        "clean-clone-proof-2026-12-27.md",
    ):
        assert (packet.parent / relative).resolve().exists(), relative
    assert "## Quick start (one command)" in README
    assert "## Safety defaults" in README


def test_readme_mentions_real_kernel_agent_loop():
    assert "sk_agent_demo.py" in README
    assert "kernel.invoke" in README or "Kernel" in README


def test_clean_venv_install_read_only_surface():
    """pip install . into a fresh venv, then import and exercise the read surface."""
    with tempfile.TemporaryDirectory(prefix="sic-venv-") as td:
        env_dir = pathlib.Path(td) / "venv"
        # CLI venv with system site packages (pip comes from the system).
        subprocess.run([sys.executable, "-m", "venv", "--system-site-packages",
                        "--without-pip", str(env_dir)], check=True, timeout=120)
        py = env_dir / "bin" / "python"
        if not py.exists():
            py = env_dir / "Scripts" / "python.exe"
        subprocess.run([str(py), "-m", "pip", "install", "-q", "--no-deps", str(ROOT)],
                       check=True, capture_output=True, text=True, timeout=300)
        probe = (
            "import sic_semantic_kernel as s;"
            "from sic_semantic_kernel.client import SicMcpClient;"
            "from sic_semantic_kernel.security import redact, ALL_TOOLS;"
            "assert len(ALL_TOOLS) == 15;"
            "assert hasattr(SicMcpClient, 'register_with_kernel');"
            "assert redact('key=0x' + 'AB'*32, secrets=('0x' + 'ab'*32,)) == 'key=[REDACTED]';"
            "print('READ_SURFACE_OK')"
        )
        r = subprocess.run([str(py), "-c", probe], capture_output=True, text=True,
                           timeout=120, check=False)
        assert "READ_SURFACE_OK" in r.stdout, r.stderr[-2000:]
