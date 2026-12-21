"""P0-2 tests: role-scoped allowlists, negative tests for every forbidden combo."""

import pytest

from sic_semantic_kernel.roles import (
    VALID_ROLES,
    RoleAuthorizationError,
    authorize,
    is_allowed,
    role_matrix,
)
from sic_semantic_kernel.security import READ_TOOLS, WRITE_TOOLS, GuardError


def test_all_roles_can_use_all_read_tools():
    for role in VALID_ROLES:
        for tool in READ_TOOLS:
            assert is_allowed(role, tool), (role, tool)


def test_observer_cannot_use_any_write_tool():
    for tool in WRITE_TOOLS:
        with pytest.raises(RoleAuthorizationError, match="not permitted"):
            authorize("observer", tool)


def test_worker_allowed_tools():
    for tool in ("sic_claim", "sic_submit", "sic_dispute"):
        assert is_allowed("worker", tool)
    for tool in ("sic_post_task", "sic_accept", "sic_refund", "sic_cancel", "sic_resolve"):
        with pytest.raises(RoleAuthorizationError):
            authorize("worker", tool)


def test_poster_allowed_tools():
    for tool in ("sic_post_task", "sic_accept", "sic_refund", "sic_cancel",
                 "sic_dispute", "sic_assign_worker", "sic_finalize"):
        assert is_allowed("poster", tool)
    for tool in ("sic_claim", "sic_submit", "sic_resolve"):
        with pytest.raises(RoleAuthorizationError):
            authorize("poster", tool)


def test_resolve_granted_only_to_arbiter():
    assert is_allowed("arbiter", "sic_resolve")
    for role in ("observer", "poster", "worker"):
        assert not is_allowed(role, "sic_resolve"), role


def test_unknown_tool_always_denied():
    for role in VALID_ROLES:
        with pytest.raises(RoleAuthorizationError, match="Unknown tool"):
            authorize(role, "sic_drop_all_tables")
        assert not is_allowed(role, "sic_drop_all_tables")


def test_unknown_role_denied():
    with pytest.raises(RoleAuthorizationError, match="Unknown role"):
        authorize("admin", "sic_config")


def test_matrix_is_complete_and_disjoint():
    m = role_matrix()
    assert set(m) == set(VALID_ROLES)
    assert set(m["worker"]) & set(m["poster"]) == set(READ_TOOLS) | {"sic_dispute"}
    # no write tool leaked to observer
    assert not (set(m["observer"]) & set(WRITE_TOOLS))


def test_role_error_is_a_guard_error():
    assert issubclass(RoleAuthorizationError, GuardError)
