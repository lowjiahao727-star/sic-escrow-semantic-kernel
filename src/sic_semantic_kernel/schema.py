"""MCP tool/schema integrity (P1-7).

Pin the tested sic-escrow-mcp version and the exact 15 tool names. Detect
missing or unexpected tools so CI fails if the upstream interface changes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .security import ALL_TOOLS

TESTED_MCP_VERSION = "0.1.0"
EXPECTED_TOOL_COUNT = 15


class SchemaMismatchError(RuntimeError):
    """Raised when the loaded MCP tool set diverged from the pinned schema."""


@dataclass(frozen=True)
class SchemaReport:
    version: str
    expected: tuple[str, ...]
    actual: tuple[str, ...]
    missing: tuple[str, ...]
    extra: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.missing and not self.extra


def verify_tool_set(loaded_tool_names: list[str] | tuple[str, ...],
                    version: str = TESTED_MCP_VERSION) -> SchemaReport:
    """Compare loaded tool names against the pinned 15-tool contract."""
    actual = tuple(sorted(set(loaded_tool_names)))
    expected = tuple(sorted(ALL_TOOLS))
    missing = tuple(t for t in expected if t not in actual)
    extra = tuple(t for t in actual if t not in expected)
    return SchemaReport(
        version=version,
        expected=expected,
        actual=actual,
        missing=missing,
        extra=extra,
    )


def assert_schema_ok(loaded_tool_names: list[str] | tuple[str, ...]) -> SchemaReport:
    r = verify_tool_set(loaded_tool_names)
    if not r.ok:
        raise SchemaMismatchError(
            f"MCP tool schema changed (tested {TESTED_MCP_VERSION}): "
            f"missing={r.missing}, extra={r.extra}"
        )
    return r
