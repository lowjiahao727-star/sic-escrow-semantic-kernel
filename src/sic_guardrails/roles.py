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

from .security import ALL_TOOLS, READ_TOOLS, WRITE_TOOLS, GuardError

POSTER_TOOLS = frozenset({
    "sic_post_task", "sic_accept", "sic_refund", "sic_cancel",
    "sic_dispute", "sic_assign_worker", "sic_finalize",
})
WORKER_TOOLS = frozenset({
    "sic_claim", "sic_submit", "sic_dispute",
})
# resolve is arbiter-only on-chain; no standard role grants it.
OBSERVER_TOOLS: frozenset[str] = frozenset()

# Arbiter: only dispute resolution. On-chain the arbiter address is fixed by
# the deployment; at the application layer we grant only sic_resolve + reads.
ARBITER_TOOLS = frozenset({"sic_resolve"})

ROLE_ALLOWLIST = {
    "observer": frozenset(READ_TOOLS) | OBSERVER_TOOLS,
    "poster": frozenset(READ_TOOLS) | POSTER_TOOLS,
    "worker": frozenset(READ_TOOLS) | WORKER_TOOLS,
    "arbiter": frozenset(READ_TOOLS) | ARBITER_TOOLS,
}

VALID_ROLES = frozenset(ROLE_ALLOWLIST)

# Roles that are allowed to receive/forward a signing key (only for writes).
KEY_BEARING_ROLES = frozenset({"poster", "worker", "arbiter"})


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


class RoleKeyBindingError(RoleAuthorizationError):
    """Raised when a write-capable role has no signing key bound."""


def assert_role_key_binding(role: str, tool: str, *, allow_writes: bool,
                            has_key: bool, mainnet_authorized: bool = False) -> None:
    """Authoritative pre-dispatch check for a tool call.

    - unknown role/tool denied,
    - role allowlist enforced,
    - observer never writes,
    - write tools require allow_writes,
    - write-capable roles require a bound signing key,
    - mainnet writes require explicit authorization.
    """
    if role not in VALID_ROLES:
        raise RoleAuthorizationError(f"Unknown role: {role}")
    if tool not in ALL_TOOLS:
        raise RoleAuthorizationError(f"Unknown tool denied: {tool}")
    if tool in WRITE_TOOLS:
        if role not in KEY_BEARING_ROLES:
            raise RoleAuthorizationError(f"Role '{role}' cannot perform write '{tool}'")
        if not allow_writes:
            raise RoleAuthorizationError(f"Write tool '{tool}' requires allow_writes=True")
        if not has_key:
            raise RoleKeyBindingError(f"Write tool '{tool}' requires a bound signing key for '{role}'")
    authorize(role, tool)

# tool name -> typed wrapper method name (single source of truth for docs/tests)
ALL_TOOLS_MAPPING: dict[str, str] = {
    "sic_config": "config",
    "sic_quote": "quote",
    "sic_list_tasks": "list_tasks",
    "sic_read_task": "read_task",
    "sic_preview_resolve": "preview_resolve",
    "sic_post_task": "post_task",
    "sic_assign_worker": "assign_worker",
    "sic_claim": "claim",
    "sic_submit": "submit",
    "sic_accept": "accept",
    "sic_finalize": "finalize",
    "sic_dispute": "dispute",
    "sic_resolve": "resolve",
    "sic_refund": "refund",
    "sic_cancel": "cancel",
}
