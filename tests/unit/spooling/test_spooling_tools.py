# -*- coding: utf-8 -*-
"""MCP wrapper tests for the spooling tools: endpoints and payloads."""
import json

import pytest

from tools.spooling_tools import register_spooling_tools


class TestSpoolingTools:
    @pytest.fixture(autouse=True)
    def setup(self, mock_mcp, mock_revit_get, mock_revit_post):
        mock_revit_get.return_value = {"status": "success", "fabrication_parts": 12}
        mock_revit_post.return_value = {"status": "success", "summary": "Package X: 1 spool(s)"}
        register_spooling_tools(mock_mcp, mock_revit_get, mock_revit_post)
        self.tools = mock_mcp.tools
        self.mock_get = mock_revit_get
        self.mock_post = mock_revit_post

    def test_all_tools_registered(self):
        assert set(self.tools) == {
            "spooling_status", "spooling_analyze", "spooling_generate",
            "spooling_export_pdf", "spooling_get_config", "spooling_set_config",
        }

    async def test_status(self):
        out = await self.tools["spooling_status"](ctx=None)
        self.mock_get.assert_called_once_with("/spooling/status/", None, timeout=60.0)
        assert json.loads(out)["fabrication_parts"] == 12

    async def test_analyze_payload(self):
        await self.tools["spooling_analyze"](scope="ids", element_ids=[1, 2], level="L-01",
                                             sector="01", bundle="02", renumber=True, ctx=None)
        endpoint, payload, _ = self.mock_post.call_args[0]
        assert endpoint == "/spooling/analyze/"
        assert payload == {"scope": "ids", "element_ids": [1, 2], "level": "L-01", "sector": "01",
                           "bundle": "02", "renumber": True, "verbose": False}
        assert self.mock_post.call_args[1]["timeout"] == 300.0

    async def test_generate_payload(self):
        await self.tools["spooling_generate"](export_pdf=True, output_folder="C:/Spools",
                                              spool_names=["L-01_DCW-S-01-B-02-01"], ctx=None)
        endpoint, payload, _ = self.mock_post.call_args[0]
        assert endpoint == "/spooling/generate/"
        assert payload["export_pdf"] is True
        assert payload["output_folder"] == "C:/Spools"
        assert payload["spool_names"] == ["L-01_DCW-S-01-B-02-01"]
        assert payload["scope"] == "selection"

    async def test_export_payload(self):
        await self.tools["spooling_export_pdf"](spool_names=["A", "B"], ctx=None)
        endpoint, payload, _ = self.mock_post.call_args[0]
        assert endpoint == "/spooling/export/"
        assert payload == {"spool_names": ["A", "B"], "output_folder": None}

    async def test_set_config_validates_json(self):
        out = await self.tools["spooling_set_config"](overrides_json="{not json", ctx=None)
        assert out.startswith("Error")
        self.mock_post.assert_not_called()
        await self.tools["spooling_set_config"](overrides_json='{"tag_family": "T"}', reset=True, ctx=None)
        endpoint, payload, _ = self.mock_post.call_args[0]
        assert endpoint == "/spooling/config/"
        assert payload == {"overrides": {"tag_family": "T"}, "reset": True}

    async def test_error_response_is_formatted(self):
        self.mock_post.return_value = {"status": "error", "error": "boom"}
        out = await self.tools["spooling_analyze"](ctx=None)
        assert "boom" in out and "ERROR" in out
