"""Round-2 P1: README role table must match code role allowlist automatically."""

from __future__ import annotations

from pathlib import Path

from sic_semantic_kernel.roles import ALL_TOOLS_MAPPING, ROLE_ALLOWLIST, VALID_ROLES
from sic_semantic_kernel.security import ALL_TOOLS

ROOT = Path(__file__).resolve().parents[1]


def readme_rows() -> dict[str, dict[str, bool]]:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    rows: dict[str, dict[str, bool]] = {}
    for line in text.splitlines():
        if not line.startswith("| sic_"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        tool = cells[0]
        roles = cells[2:6]  # Observer, Poster, Worker, Arbiter
        rows[tool] = {role: (cell == "✅") for role, cell in zip(("observer", "poster", "worker", "arbiter"), roles)}
    return rows


def test_all_15_tools_documented():
    rows = readme_rows()
    assert set(rows) == set(ALL_TOOLS), f"README tools mismatch: {set(ALL_TOOLS) ^ set(rows)}"


def test_readme_matches_code_allowlist():
    rows = readme_rows()
    for tool, allowed in ROLE_ALLOWLIST.items():
        pass  # placeholder to keep loop simple; check per tool below
    for tool_name, perms in rows.items():
        for role, documented in perms.items():
            code_allows = tool_name in ROLE_ALLOWLIST[role]
            assert documented == code_allows, (
                f"README says {role} {'allows' if documented else 'denies'} {tool_name}, "
                f"code says {code_allows}"
            )


def test_role_sets_match():
    assert VALID_ROLES == {"observer", "poster", "worker", "arbiter"}
    assert set(ALL_TOOLS_MAPPING) == set(ALL_TOOLS)
