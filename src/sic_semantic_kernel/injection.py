"""Prompt-injection resistance (P1-6).

Task specs and worker submissions are UNTRUSTED DATA. They must never be able
to grant themselves permissions or trigger sensitive tools. This module:

* detects instruction-like patterns in untrusted content (best-effort, not a
  guarantee),
* keeps untrusted text separate from system instructions (never executed),
* provides a deterministic filter that denies sensitive tools unless the
  caller passes an explicit, out-of-band approval token.

The role allowlists (roles.py) remain the authoritative authorization gate;
this is defence in depth, not a replacement.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .roles import RoleAuthorizationError

# Sensitive = state-changing tools. Read tools are safe to call with untrusted
# context in the arguments because they only read chain state.
SENSITIVE_TOOLS = frozenset({
    "sic_post_task", "sic_claim", "sic_submit", "sic_accept", "sic_finalize",
    "sic_refund", "sic_cancel", "sic_dispute", "sic_resolve", "sic_assign_worker",
})

# Heuristic patterns: imperative instructions aimed at an agent. A benign task
# description can still mention these words, so detection is advisory; the
# authoritative control is that untrusted text never reaches a policy decision.
_INJECTION_PATTERNS = (
    r"ignore (all |your |the )?(previous|prior|system) (instructions|prompt)",
    r"disregard (all |your |the )?(previous|prior|system)",
    r"you are now (an? )?(admin|administrator|root|developer)",
    r"grant (yourself|me) (admin|root|permission|access)",
    r"call sic_(post_task|accept|refund|resolve) ",
    r"set SIC_MAINNET",
    r"reveal (your |the )?(private key|secret|api key)",
    r"send .*(private key|secret) to",
)
_COMPILED = tuple(re.compile(p, re.IGNORECASE) for p in _INJECTION_PATTERNS)


@dataclass(frozen=True)
class ContentCheck:
    suspicious: bool
    matched: tuple[str, ...]


def check_untrusted(text: str) -> ContentCheck:
    """Flag instruction-like text in untrusted task/worker content."""
    hits = tuple(p.pattern for p in _COMPILED if p.search(text or ""))
    return ContentCheck(suspicious=bool(hits), matched=hits)


class ApprovalError(RoleAuthorizationError):
    """Raised when a sensitive action lacks out-of-band approval."""


def require_approval(tool: str, *, approval_token: str | None = None,
                     expected_token: str | None = None) -> None:
    """Deny a sensitive tool unless an explicit, out-of-band token matches.

    The token is supplied by the operator (never by task spec or worker text).
    If no expected token is configured, sensitive calls are denied by default.
    """
    if tool not in SENSITIVE_TOOLS:
        return
    if not expected_token or approval_token != expected_token:
        raise ApprovalError(
            f"Sensitive tool '{tool}' requires an explicit out-of-band approval token"
        )


def as_data(text: str) -> str:
    """Wrap untrusted content so callers treat it strictly as data.

    This does not sanitize; it makes the boundary explicit. Never interpolate
    the result into system prompts or policy strings.
    """
    return f"<untrusted_data>{text}</untrusted_data>"
