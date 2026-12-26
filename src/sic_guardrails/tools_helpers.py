"""Shared amount conversion for guard_tool_call (no framework dependency)."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

# Strict decimal USDC format: digits with at most 6 decimals. Rejects
# scientific notation ("1e3"), signs, whitespace and >6 decimal places.
_USDC_RE = re.compile(r"^\d+(\.\d{1,6})?$")


def usdc_to_base(value: str | float | Decimal) -> int:
    """Convert a human-readable USDC string to integer base units (6 decimals)."""
    text = str(value)
    if not _USDC_RE.fullmatch(text):
        raise ValueError(f"invalid USDC amount: {value!r}")
    try:
        d = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid USDC amount: {value!r}") from exc
    if d <= 0:
        raise ValueError("USDC amount must be positive")
    base = d * 1_000_000
    if base != base.to_integral_value():
        raise ValueError("amount rounds to zero base units")
    return int(base)
