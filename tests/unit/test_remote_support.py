# -*- coding: utf-8 -*-
"""Tests for Revit Remote helpers: auth tokens, assistant plumbing, element tools."""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from revit_remote import auth
from revit_remote.assistant import Assistant, _mcp_result_blocks, call_tool_offline
from tools.element_tools import register_element_tools


# ---- auth -----------------------------------------------------------------

class TestAuth:
    def test_token_created_and_persisted(self, tmp_path, monkeypatch):
        monkeypatch.delenv(auth.TOKEN_ENV, raising=False)
        first = auth.load_or_create_token(tmp_path)
        second = auth.load_or_create_token(tmp_path)
        assert first == second
        assert len(first) >= 24
        assert (tmp_path / "token").read_text().strip() == first

    def test_env_token_wins_over_file(self, tmp_path, monkeypatch):
        (tmp_path / "token").write_text("from-file")
        monkeypatch.setenv(auth.TOKEN_ENV, "from-env")
        assert auth.load_or_create_token(tmp_path) == "from-env"

    def test_explicit_token_wins(self, tmp_path, monkeypatch):
        monkeypatch.setenv(auth.TOKEN_ENV, "from-env")
        assert auth.load_or_create_token(tmp_path, explicit=" explicit ") == "explicit"

    def test_token_matches_is_strict(self):
        assert auth.token_matches("abc", "abc")
        assert not auth.token_matches("abc", "abd")
        assert not auth.token_matches("abc", None)
        assert not auth.token_matches("abc", "")

    def test_extract_token_header_and_query(self):
        assert auth.extract_token({"authorization": "Bearer xyz"}, {}) == "xyz"
        assert auth.extract_token({"authorization": "bearer xyz"}, {}) == "xyz"
        assert auth.extract_token({}, {"token": "q"}) == "q"
        assert auth.extract_token({}, {}) is None


# ---- assistant result conversion ------------------------------------------------

class TestResultBlocks:
    def test_text_and_image_blocks(self):
        result = [
            SimpleNamespace(type="text", text="hello"),
            SimpleNamespace(type="image", data="AAAA", mimeType="image/png"),
        ]
        blocks = _mcp_result_blocks(result)
        assert blocks[0] == {"type": "text", "text": "hello"}
        assert blocks[1]["type"] == "image"
        assert blocks[1]["source"] == {"type": "base64", "media_type": "image/png", "data": "AAAA"}

    def test_tuple_result_from_newer_mcp(self):
        result = ([SimpleNamespace(type="text", text="x")], {"structured": True})
        assert _mcp_result_blocks(result) == [{"type": "text", "text": "x"}]

    def test_empty_result_gets_placeholder(self):
        assert _mcp_result_blocks([])[0]["text"].startswith("(tool returned no output)")

    def test_long_text_is_truncated(self):
        result = [SimpleNamespace(type="text", text="a" * 70_000)]
        text = _mcp_result_blocks(result)[0]["text"]
        assert len(text) < 70_000 and "truncated" in text


class TestOfflineToolCall:
    async def test_tools_with_ctx_logging_run_without_session(self):
        """Tools that call ctx.info() must work when run by the phone app."""
        from mcp.server.fastmcp import Context, FastMCP

        mcp = FastMCP("t")

        @mcp.tool()
        async def noisy(ctx: Context = None) -> str:
            if ctx:
                await ctx.info("hello")
            return "ran"

        result = await call_tool_offline(mcp, "noisy", {})
        assert _mcp_result_blocks(result) == [{"type": "text", "text": "ran"}]

    async def test_tool_definitions_sorted_and_cached(self):
        from mcp.server.fastmcp import FastMCP

        mcp = FastMCP("t")

        @mcp.tool()
        async def zeta(x: int) -> str:
            """Z tool"""
            return str(x)

        @mcp.tool()
        async def alpha() -> str:
            """A tool"""
            return "a"

        assistant = Assistant(mcp)
        defs = await assistant.tool_definitions()
        assert [d["name"] for d in defs] == ["alpha", "zeta"]
        assert defs[1]["input_schema"]["properties"]["x"]["type"] == "integer"
        assert await assistant.tool_definitions() is defs

    def test_conversation_registry(self):
        assistant = Assistant(mcp_server=None)
        conv = assistant.conversation(None)
        assert assistant.conversation(conv.id) is conv
        assistant.reset(conv.id)
        assert assistant.conversation(conv.id) is not conv


# ---- element tools (MCP wrappers) -------------------------------------------------

class TestElementTools:
    @pytest.fixture(autouse=True)
    def setup(self, mock_mcp, mock_revit_get, mock_revit_post):
        mock_revit_get.return_value = {"status": "success", "elements": []}
        mock_revit_post.return_value = {"status": "success", "message": "ok"}
        register_element_tools(mock_mcp, mock_revit_get, mock_revit_post)
        self.tools = mock_mcp.tools
        self.get = mock_revit_get
        self.post = mock_revit_post

    async def test_registered_names(self):
        assert set(self.tools) == {
            "get_selected_elements", "select_elements", "get_element_info",
            "set_element_parameter", "delete_elements", "activate_view",
        }

    async def test_get_selected_elements(self):
        out = await self.tools["get_selected_elements"](ctx=None)
        self.get.assert_called_once_with("/selected_elements/", None)
        assert '"elements"' in out

    async def test_select_elements(self):
        await self.tools["select_elements"]([1, 2], show=False, ctx=None)
        self.post.assert_called_once_with("/select_elements/", {"element_ids": [1, 2], "show": False}, None)

    async def test_get_element_info(self):
        await self.tools["get_element_info"](123, ctx=None)
        self.get.assert_called_once_with("/element_info/123", None)

    async def test_set_element_parameter(self):
        await self.tools["set_element_parameter"]([5], "Comments", "Checked", ctx=None)
        self.post.assert_called_once_with(
            "/set_parameter/", {"element_ids": [5], "parameter_name": "Comments", "value": "Checked"}, None
        )

    async def test_delete_elements(self):
        await self.tools["delete_elements"]([9], ctx=None)
        self.post.assert_called_once_with("/delete_elements/", {"element_ids": [9]}, None)

    async def test_activate_view_by_name_and_id(self):
        await self.tools["activate_view"](view_name="Level 1", ctx=None)
        self.post.assert_called_with("/activate_view/", {"view_name": "Level 1"}, None)
        await self.tools["activate_view"](view_id=77, ctx=None)
        self.post.assert_called_with("/activate_view/", {"view_id": 77}, None)

    async def test_error_response_is_formatted(self):
        self.post.return_value = {"status": "error", "error": "Parameter is read-only"}
        out = await self.tools["set_element_parameter"]([5], "Area", "1", ctx=None)
        assert "ERROR" in out and "read-only" in out


# ---- input coercion & error unwrapping -------------------------------------------

class TestCoercion:
    def test_int_list_accepts_many_shapes(self):
        from revit_remote.app import _int_list, _int_or
        assert _int_list([1, "2", "x", None]) == [1, 2]
        assert _int_list("2001") == [2001]
        assert _int_list("2001, 2002 2003") == [2001, 2002, 2003]
        assert _int_list(2002) == [2002]
        assert _int_list({"a": 1}) == []
        assert _int_list(None) == []
        assert _int_or("lots", 500) == 500
        assert _int_or(999999999, 500) == 100000
        assert _int_or("0", 500) == 1

    def test_bridge_unwraps_http_error_strings(self):
        from revit_remote.bridge import BridgeError, _raise_if_error
        with pytest.raises(BridgeError) as exc:
            _raise_if_error('Error: 404 - {"error": "View \'Nope\' not found", "available_views": []}')
        assert exc.value.status == 404 and exc.value.message == "View 'Nope' not found"
        with pytest.raises(BridgeError) as exc:
            _raise_if_error("Error: 500 - Internal Server Error")
        assert exc.value.status == 502 and "Internal Server Error" in exc.value.message
        with pytest.raises(BridgeError) as exc:
            _raise_if_error("Error: Could not connect to the Revit instance on port 1 (port is pinned).")
        assert exc.value.status == 503


class TestAssistantWithoutCredentials:
    async def test_run_reports_missing_credentials(self, monkeypatch):
        assistant = Assistant(mcp_server=None)

        def boom():
            raise RuntimeError("The api_key client option must be set")

        monkeypatch.setattr(assistant, "_get_client", boom)
        events = [e async for e in assistant.run(None, "hi")]
        assert [e["type"] for e in events] == ["conversation", "error", "done"]
        assert "ant auth login" in events[1]["message"]
        assert assistant.info()["available"] is False
