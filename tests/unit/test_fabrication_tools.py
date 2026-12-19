# -*- coding: utf-8 -*-
"""Tests for the Spatial BIM Fabrication MCP tool wrappers."""
import json
from unittest.mock import AsyncMock, patch

import pytest

from tools import fabrication_tools
from tools.fabrication_tools import register_fabrication_tools, summarize_push


EXTRACT_OK = {
    "status": "success", "scope": "sheet L-01 (1 views)", "element_count": 3, "spool_count": 1, "item_count": 3,
    "warnings": ["1 element(s) had no spool name and were skipped"],
    "payload": {"source": {"app": "revit"}, "project": {"job_code": "CLT103"},
                "packages": [{"name": "L-01", "spools": [{"name": "SP-1", "items": [{}, {}, {}]}]}]},
}
INGEST_OK = {"project_id": "p1", "project_created": False,
             "packages": [{"name": "L-01", "package_id": "k1", "created": True, "revision": 1,
                           "spools": [{"name": "SP-1", "spool_id": "s1", "created": True, "material_type": "CU-PRESS",
                                       "workflow": "Copper Press / Solder", "item_count": 3}]}],
             "warnings": []}


class TestFabricationTools:
    @pytest.fixture(autouse=True)
    def setup(self, mock_mcp, mock_revit_get, mock_revit_post):
        mock_revit_get.return_value = {"status": "success", "scope": "view 'A'", "element_count": 2,
                                       "categories": {"Pipes": 2}, "parameters": [{"name": "Size", "sample": '2"'}]}
        mock_revit_post.return_value = EXTRACT_OK
        register_fabrication_tools(mock_mcp, mock_revit_get, mock_revit_post)
        self.tools = mock_mcp.tools
        self.mock_get = mock_revit_get
        self.mock_post = mock_revit_post

    async def test_list_parameters(self):
        out = await self.tools["list_fabrication_parameters"](ctx=None)
        self.mock_get.assert_called_once_with("/fabrication/parameters/", None, timeout=120.0)
        assert "Size" in out and "Pipes (2)" in out

    async def test_extract_passes_mappings_from_api(self):
        with patch.object(fabrication_tools, "fetch_mappings", AsyncMock(return_value=[{"target": "item.size", "sources": ["Size"]}])):
            out = await self.tools["extract_fabrication_data"](ctx=None, scope="sheet", sheet_number="L-01")
        args, kwargs = self.mock_post.call_args
        assert args[0] == "/fabrication/extract/"
        assert args[1]["scope"] == "sheet" and args[1]["sheet_number"] == "L-01"
        assert args[1]["mappings"] == [{"target": "item.size", "sources": ["Size"]}]
        assert json.loads(out)["spool_count"] == 1

    async def test_push_posts_payload_and_summarizes(self):
        with patch.object(fabrication_tools, "fetch_mappings", AsyncMock(return_value=None)), \
             patch.object(fabrication_tools, "post_payload", AsyncMock(return_value=dict(INGEST_OK, status="success"))) as pp:
            out = await self.tools["push_to_spatial_fab"](ctx=None, scope="sheet", sheet_number="L-01")
        pp.assert_awaited_once()
        assert pp.call_args.args[0] == EXTRACT_OK["payload"]
        assert "Package L-01: created (rev 1), 1 spools" in out
        assert "CU-PRESS" in out and "WARNING: 1 element(s)" in out

    async def test_push_with_no_spools_does_not_post(self):
        self.mock_post.return_value = dict(EXTRACT_OK, spool_count=0, payload={"packages": [{"spools": []}]})
        with patch.object(fabrication_tools, "fetch_mappings", AsyncMock(return_value=None)), \
             patch.object(fabrication_tools, "post_payload", AsyncMock()) as pp:
            out = await self.tools["push_to_spatial_fab"](ctx=None, scope="sheet", sheet_number="L-01")
        pp.assert_not_awaited()
        assert "No spools found" in out

    async def test_push_reports_api_error(self):
        with patch.object(fabrication_tools, "fetch_mappings", AsyncMock(return_value=None)), \
             patch.object(fabrication_tools, "post_payload", AsyncMock(return_value={"status": "error", "http_status": 401, "detail": {"detail": "bad key"}})):
            out = await self.tools["push_to_spatial_fab"](ctx=None)
        assert "FAILED (HTTP 401)" in out

    async def test_push_payload_json(self):
        with patch.object(fabrication_tools, "post_payload", AsyncMock(return_value=dict(INGEST_OK, status="success"))) as pp:
            out = await self.tools["push_fabrication_payload"](ctx=None, payload_json=json.dumps(EXTRACT_OK))
        assert pp.call_args.args[0] == EXTRACT_OK["payload"]
        assert "SP-1" in out
        assert "Invalid JSON" in await self.tools["push_fabrication_payload"](ctx=None, payload_json="{nope")


def test_summarize_push_lists_spools():
    s = summarize_push(dict(INGEST_OK, status="success"), ["w1"])
    assert "Copper Press / Solder" in s and "WARNING: w1" in s
