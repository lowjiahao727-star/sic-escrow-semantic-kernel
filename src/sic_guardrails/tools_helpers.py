"""Shared amount conversion for guard_tool_call (no framework dependency)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation


def usdc_to_base(value: str | float | Decimal) -> int:
    """Convert a human-readable USDC string to integer base units (6 decimals)."""
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid USDC amount: {value!r}") from exc
    if d <= 0:
        raise ValueError("USDC amount must be positive")
    base = d * 1_000_000
    if base != base.to_integral_value():
        raise ValueError("amount rounds to zero base units")
    return int(base)
