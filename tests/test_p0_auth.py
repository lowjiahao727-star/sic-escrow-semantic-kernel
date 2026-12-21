"""P0-4 tests: arbiter role, observer key isolation, role/key binding, no bypass."""

from __future__ import annotations

import pytest

from sic_semantic_kernel import SicSemanticKernelPlugin
from sic_semantic_kernel.roles import (
    KEY_BEARING_ROLES,
    ROLE_ALLOWLIST,
    VALID_ROLES,
    RoleAuthorizationError,
    RoleKeyBindingError,
    assert_role_key_binding,
)
from sic_semantic_kernel.security import WRITE_TOOLS, build_env


def test_arbiter_is_valid_role():
    assert "arbiter" in VALID_ROLES
    assert "sic_resolve" in ROLE_ALLOWLIST["arbiter"]


def test_observer_never_gets_key_even_with_writes(monkeypatch):
    monkeypatch.setenv("SIC_PRIVATE_KEY", "0xSECRETKEY")
    env = build_env("http://127.0.0.1:1", "0xE", "0xU", allow_writes=True,
                    private_key="0xSECRETKEY", role="observer")
    assert "SIC_PRIVATE_KEY" not in env
    assert env["SIC_MCP_ALLOW_WRITES"] == "true"  # flag set, but no key


def test_only_key_bearing_roles_get_key():
    assert "observer" not in KEY_BEARING_ROLES
    assert {"poster", "worker", "arbiter"} <= KEY_BEARING_ROLES


def test_write_requires_key_binding():
    for role in ("poster", "worker", "arbiter"):
        with pytest.raises(RoleKeyBindingError):
            assert_role_key_binding(role, "sic_accept", allow_writes=True, has_key=False)


def test_write_requires_allow_writes():
    with pytest.raises(RoleAuthorizationError, match="allow_writes"):
        assert_role_key_binding("poster", "sic_post_task", allow_writes=False, has_key=True)


def test_observer_write_denied_even_with_key_and_writes():
    with pytest.raises(RoleAuthorizationError, match="cannot perform write"):
        assert_role_key_binding("observer", "sic_accept", allow_writes=True, has_key=True)


def test_unknown_role_denied():
    with pytest.raises(RoleAuthorizationError, match="Unknown role"):
        assert_role_key_binding("admin", "sic_config", allow_writes=False, has_key=False)


def test_unknown_tool_denied():
    with pytest.raises(RoleAuthorizationError, match="Unknown tool"):
        assert_role_key_binding("poster", "sic_evil", allow_writes=True, has_key=True)


def test_worker_cannot_poster_tool_and_vice_versa():
    with pytest.raises(RoleAuthorizationError):
        assert_role_key_binding("worker", "sic_accept", allow_writes=True, has_key=True)
    with pytest.raises(RoleAuthorizationError):
        assert_role_key_binding("poster", "sic_claim", allow_writes=True, has_key=True)


def test_no_public_mcp_bypass_attribute():
    p = SicSemanticKernelPlugin(rpc_url="http://127.0.0.1:1", escrow="0x" + "1" * 40,
                                usdc="0x" + "2" * 40)
    assert not hasattr(p, "mcp"), "plugin must not expose raw MCP handle (auth bypass)"
    assert not hasattr(p._client, "mcp"), "client must not expose raw MCP handle"
    assert hasattr(p._client, "_mcp_checked")


def test_all_write_tools_require_binding():
    for tool in WRITE_TOOLS:
        with pytest.raises((RoleKeyBindingError, RoleAuthorizationError)):
            assert_role_key_binding("observer", tool, allow_writes=True, has_key=True)
