"""Role-scoped tool authorization (P0-2).

Application-level authorization BEFORE dispatching an MCP call. The smart
contract is the final line of defence, but we do not rely on it exclusively.

Roles:
  observer - all read tools, no state-changing tools
  poster   - read tools + post/accept/refund/cancel/dispute/resolve/assign
             (protocol permits poster to accept/refund/cancel/dispute; resolve
             is arbiter-only on-chain and is deliberately NOT granted here)
  worker   - read tools + claim/submit
             (worker may also dispute during the review window)

Unknown tools are always denied. Every forbidden role/tool combination is
tested in tests/test_roles.py.
"""

from __future__ import annotations

from .security import ALL_TOOLS, READ_TOOLS, GuardError

POSTER_TOOLS = frozenset({
    "sic_post_task", "sic_accept", "sic_refund", "sic_cancel",
    "sic_dispute", "sic_assign_worker", "sic_finalize",
})
WORKER_TOOLS = frozenset({
    "sic_claim", "sic_submit", "sic_dispute",
})
# resolve is arbiter-only on-chain; no standard role grants it.
OBSERVER_TOOLS: frozenset[str] = frozenset()

ROLE_ALLOWLIST = {
    "observer": frozenset(READ_TOOLS) | OBSERVER_TOOLS,
    "poster": frozenset(READ_TOOLS) | POSTER_TOOLS,
    "worker": frozenset(READ_TOOLS) | WORKER_TOOLS,
}

VALID_ROLES = frozenset(ROLE_ALLOWLIST)


class RoleAuthorizationError(GuardError):
    """Raised when a role tries to use a tool outside its allowlist."""


def authorize(role: str, tool: str) -> None:
    """Authorize (or deny) a tool call for a role. No side effects."""
    if role not in VALID_ROLES:
        raise RoleAuthorizationError(f"Unknown role: {role}")
    if tool not in ALL_TOOLS:
        raise RoleAuthorizationError(f"Unknown tool denied: {tool}")
    allowed = ROLE_ALLOWLIST[role]
    if tool not in allowed:
        raise RoleAuthorizationError(
            f"Role '{role}' is not permitted to call '{tool}'"
        )


def is_allowed(role: str, tool: str) -> bool:
    try:
        authorize(role, tool)
        return True
    except RoleAuthorizationError:
        return False


def role_matrix() -> dict[str, list[str]]:
    """Machine-readable permission matrix for docs/evidence."""
    return {role: sorted(tools) for role, tools in ROLE_ALLOWLIST.items()}
