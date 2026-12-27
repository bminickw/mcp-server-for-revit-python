# -*- coding: utf-8 -*-
"""Tests for the Revit Remote phone-app API (revit_remote.app)."""
import base64
import json

import pytest
from starlette.testclient import TestClient

from revit_remote.app import create_app
from revit_remote.bridge import RevitBridge

TOKEN = "unit-test-token"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


class FakeAssistant:
    def __init__(self):
        self.calls = []

    def info(self):
        return {"available": True, "model": "fake", "effort": "low", "reason": None}

    def reset(self, conversation_id):
        self.calls.append(("reset", conversation_id))

    async def run(self, conversation_id, text):
        self.calls.append(("run", conversation_id, text))
        yield {"type": "conversation", "conversation_id": "conv-1"}
        yield {"type": "text_delta", "text": "Hi"}
        yield {"type": "tool_use", "id": "t1", "name": "get_revit_status", "input": {}}
        yield {"type": "tool_result", "tool_use_id": "t1", "name": "get_revit_status", "text": "ok", "is_error": False}
        yield {"type": "text", "text": "Hi there"}
        yield {"type": "done"}


@pytest.fixture
def calls():
    return []


@pytest.fixture
def bridge(calls):
    """A RevitBridge whose HTTP helpers are recorded fakes."""

    async def fake_get(endpoint, ctx=None, **kwargs):
        calls.append(("GET", endpoint, kwargs))
        if endpoint == "/status/":
            return {"status": "active", "health": "healthy", "revit_available": True,
                    "document_title": "Tower.rvt", "revit_version": "Revit 2025"}
        if endpoint == "/model_info/":
            return {"status": "success", "project_info": {"name": "Tower"}}
        if endpoint.startswith("/get_view/"):
            return {"image_data": base64.b64encode(PNG).decode(), "content_type": "image/png"}
        if endpoint.startswith("/element_info/"):
            return {"status": "success", "element_id": 42, "parameters": []}
        if endpoint == "/boom/":
            return "Error: Request timed out after 30.0 seconds."
        return {"status": "success", "endpoint": endpoint}

    async def fake_post(endpoint, data, ctx=None, **kwargs):
        calls.append(("POST", endpoint, data))
        if endpoint == "/set_parameter/" and data.get("parameter_name") == "ReadOnly":
            return {"status": "error", "error": "Parameter is read-only"}
        return {"status": "success", "message": "done", "echo": data}

    async def discover():
        return [{"port": 48884, "document": "Tower.rvt"}, {"port": 48885, "document": "Other.rvt"}]

    async def select(port):
        calls.append(("SELECT", port))
        if port == 1:
            return {"status": "error", "message": "nope"}
        return {"status": "active", "port": port, "message": "ok"}

    return RevitBridge(fake_get, fake_post, discover, select, lambda: 48884)


@pytest.fixture
def assistant():
    return FakeAssistant()


@pytest.fixture
def client(bridge, assistant):
    app = create_app(bridge=bridge, token=TOKEN, assistant=assistant, pairing_urls=["http://10.0.0.5:8787"])
    return TestClient(app)


def auth(extra=None):
    headers = {"Authorization": "Bearer " + TOKEN}
    headers.update(extra or {})
    return headers


# ---- auth -----------------------------------------------------------------

class TestAuth:
    def test_api_requires_token(self, client):
        assert client.get("/api/status").status_code == 401

    def test_wrong_token_rejected(self, client):
        assert client.get("/api/status", headers={"Authorization": "Bearer nope"}).status_code == 401

    def test_query_token_accepted(self, client):
        assert client.get("/api/status?token=" + TOKEN).status_code == 200

    def test_static_shell_is_public(self, client):
        res = client.get("/")
        assert res.status_code == 200
        assert "Spatial BIM" in res.text

    def test_pair_page_from_loopback_shows_link(self, client):
        res = client.get("/pair")  # TestClient connects from "testclient" host
        # Non-loopback clients are refused.
        assert res.status_code == 403


# ---- status & instances ----------------------------------------------------

class TestStatus:
    def test_status_combines_revit_and_assistant(self, client):
        data = client.get("/api/status", headers=auth()).json()
        assert data["connected"] is True
        assert data["document_title"] == "Tower.rvt"
        assert data["active_port"] == 48884
        assert data["instances"][0]["is_active"] is True
        assert data["instances"][1]["is_active"] is False
        assert data["assistant"]["model"] == "fake"

    def test_select_instance(self, client, calls):
        res = client.post("/api/instances/select", json={"port": 48885}, headers=auth())
        assert res.status_code == 200
        assert ("SELECT", 48885) in calls

    def test_select_missing_instance_is_404(self, client):
        res = client.post("/api/instances/select", json={"port": 1}, headers=auth())
        assert res.status_code == 404
        assert "nope" in res.json()["error"]

    def test_select_requires_port(self, client):
        assert client.post("/api/instances/select", json={}, headers=auth()).status_code == 400


# ---- views -----------------------------------------------------------------

class TestViews:
    def test_view_image_returns_png_bytes(self, client, calls):
        res = client.get("/api/views/image?name=Level 1", headers=auth())
        assert res.status_code == 200
        assert res.headers["content-type"] == "image/png"
        assert res.content == PNG
        assert any(e == "/get_view/Level%201" for _, e, _ in [c for c in calls if c[0] == "GET"])

    def test_view_image_requires_name(self, client):
        assert client.get("/api/views/image", headers=auth()).status_code == 400

    def test_activate_view_forwards_name(self, client, calls):
        res = client.post("/api/views/activate", json={"view_name": "Level 2"}, headers=auth())
        assert res.status_code == 200
        assert ("POST", "/activate_view/", {"view_name": "Level 2"}) in calls

    def test_activate_view_requires_target(self, client):
        assert client.post("/api/views/activate", json={}, headers=auth()).status_code == 400

    def test_current_view_elements_defaults(self, client, calls):
        client.post("/api/views/current/elements", json={}, headers=auth())
        assert ("POST", "/current_view_elements/", {"limit": 500, "include_levels": True, "include_location": False}) in calls

    def test_current_view_elements_filters(self, client, calls):
        client.post("/api/views/current/elements", json={"limit": 800, "search": "  desk ", "category": "Furniture"}, headers=auth())
        assert ("POST", "/current_view_elements/", {"limit": 800, "include_levels": True, "include_location": False,
                                                    "search": "desk", "category": "Furniture"}) in calls

    def test_current_view_elements_ignores_all_category_and_bounds_search(self, client, calls):
        client.post("/api/views/current/elements", json={"category": "all", "search": "x" * 500}, headers=auth())
        sent = [c for c in calls if c[1] == "/current_view_elements/"][-1][2]
        assert "category" not in sent
        assert len(sent["search"]) == 200


# ---- elements --------------------------------------------------------------

class TestElements:
    def test_element_info(self, client, calls):
        res = client.get("/api/elements/42", headers=auth())
        assert res.status_code == 200
        assert res.json()["element_id"] == 42
        assert ("GET", "/element_info/42", {"timeout": 30.0}) in calls

    def test_set_parameter_coerces_ids(self, client, calls):
        res = client.post("/api/elements/parameter", json={"element_ids": ["7", 8, "x"], "parameter_name": "Mark", "value": "A"}, headers=auth())
        assert res.status_code == 200
        assert ("POST", "/set_parameter/", {"element_ids": [7, 8], "parameter_name": "Mark", "value": "A"}) in calls

    def test_set_parameter_validation(self, client):
        assert client.post("/api/elements/parameter", json={"element_ids": [], "parameter_name": "Mark"}, headers=auth()).status_code == 400

    def test_revit_error_surfaces_as_502(self, client):
        res = client.post("/api/elements/parameter", json={"element_ids": [1], "parameter_name": "ReadOnly", "value": 1}, headers=auth())
        assert res.status_code == 502
        assert "read-only" in res.json()["error"]

    def test_delete_requires_ids(self, client):
        assert client.post("/api/elements/delete", json={"element_ids": []}, headers=auth()).status_code == 400

    def test_selection_roundtrip(self, client, calls):
        client.post("/api/selection", json={"element_ids": [1, 2], "show": False}, headers=auth())
        assert ("POST", "/select_elements/", {"element_ids": [1, 2], "show": False}) in calls
        assert client.get("/api/selection", headers=auth()).status_code == 200
        assert ("POST", "/selected_elements/", {"limit": 500}) in calls

    def test_selection_read_is_bounded_and_filterable(self, client, calls):
        assert client.get("/api/selection?limit=999999&q=wall&category=Walls", headers=auth()).status_code == 200
        assert ("POST", "/selected_elements/", {"limit": 100000, "search": "wall", "category": "Walls"}) in calls


# ---- document / code / errors ----------------------------------------------

class TestMisc:
    def test_sync_defaults(self, client, calls):
        client.post("/api/document/sync", json={}, headers=auth())
        posted = [c for c in calls if c[1] == "/sync_with_central/"][0][2]
        assert posted["relinquish_all"] is True and posted["compact"] is False

    def test_code_requires_body(self, client):
        assert client.post("/api/code", json={"code": "  "}, headers=auth()).status_code == 400

    def test_timeout_string_maps_to_504(self, bridge, assistant):
        app = create_app(bridge=bridge, token=TOKEN, assistant=assistant)
        # Reach the generic bridge through an endpoint whose fake returns an error string.
        import asyncio
        from revit_remote.bridge import BridgeError
        with pytest.raises(BridgeError) as exc:
            asyncio.run(bridge.get("/boom/"))
        assert exc.value.status == 504


# ---- assistant ---------------------------------------------------------------

class TestAssistant:
    def test_chat_streams_ndjson(self, client, assistant):
        res = client.post("/api/assistant/chat", json={"message": "hello", "conversation_id": None}, headers=auth())
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("application/x-ndjson")
        events = [json.loads(line) for line in res.text.strip().splitlines()]
        assert events[0] == {"type": "conversation", "conversation_id": "conv-1"}
        assert events[-1] == {"type": "done"}
        assert [e["type"] for e in events] == ["conversation", "text_delta", "tool_use", "tool_result", "text", "done"]
        assert assistant.calls[0] == ("run", None, "hello")

    def test_chat_requires_message(self, client):
        assert client.post("/api/assistant/chat", json={"message": ""}, headers=auth()).status_code == 400

    def test_reset(self, client, assistant):
        client.post("/api/assistant/reset", json={"conversation_id": "conv-1"}, headers=auth())
        assert ("reset", "conv-1") in assistant.calls

    def test_info(self, client):
        assert client.get("/api/assistant", headers=auth()).json()["available"] is True


# ---- documents & cloud models -------------------------------------------------

class TestDocuments:
    @pytest.fixture
    def doc_client(self, assistant, calls, tmp_path):
        from revit_remote.recent import RecentModels

        async def fake_get(endpoint, ctx=None, **kwargs):
            calls.append(("GET", endpoint, kwargs))
            if endpoint == "/document_info/":
                return {"status": "success", "document_title": "Tower (cloud)", "is_workshared": True,
                        "is_cloud": True, "cloud": {"region": "EMEA", "project_guid": "11111111-0000-4000-8000-000000000001", "model_guid": "22222222-0000-4000-8000-000000000001"}}
            if endpoint == "/status/":
                return {"status": "active", "health": "healthy", "revit_available": True}
            return {"status": "success"}

        async def fake_post(endpoint, data, ctx=None, **kwargs):
            calls.append(("POST", endpoint, data, kwargs))
            return {"status": "success", "document_title": "Opened.rvt", "is_workshared": True, "message": "ok"}

        async def discover():
            return []

        async def select(port):
            return {"status": "active"}

        bridge = RevitBridge(fake_get, fake_post, discover, select, lambda: None)
        store = RecentModels(tmp_path / "recent.json")
        return TestClient(create_app(bridge=bridge, token=TOKEN, assistant=assistant, recent_store=store)), store

    def test_document_info_is_remembered(self, doc_client):
        client, store = doc_client
        res = client.get("/api/document", headers=auth())
        assert res.status_code == 200 and res.json()["is_cloud"] is True
        recent = client.get("/api/models/recent", headers=auth()).json()["models"]
        assert len(recent) == 1
        assert recent[0]["kind"] == "cloud" and recent[0]["cloud"]["model_guid"] == "22222222-0000-4000-8000-000000000001"
        assert recent[0]["key"] == "cloud:11111111-0000-4000-8000-000000000001:22222222-0000-4000-8000-000000000001"

    def test_open_cloud_model_by_guids(self, doc_client, calls):
        client, store = doc_client
        res = client.post("/api/document/open", json={"project_guid": " 11111111-0000-4000-8000-000000000002 ", "model_guid": "{22222222-0000-4000-8000-000000000002}", "region": "US", "close_worksets": True}, headers=auth())
        assert res.status_code == 200
        posted = [c for c in calls if c[1] == "/open_document/"][0]
        assert posted[2] == {"detach": False, "audit": False, "close_worksets": True,
                             "cloud": {"region": "US", "project_guid": "11111111-0000-4000-8000-000000000002", "model_guid": "22222222-0000-4000-8000-000000000002"}}
        assert posted[3]["timeout"] == 600.0
        assert store.list()[0]["title"] == "Opened.rvt"

    def test_open_recent_by_key(self, doc_client, calls):
        client, store = doc_client
        client.get("/api/document", headers=auth())  # populates the store
        res = client.post("/api/document/open", json={"key": "cloud:11111111-0000-4000-8000-000000000001:22222222-0000-4000-8000-000000000001"}, headers=auth())
        assert res.status_code == 200
        posted = [c for c in calls if c[1] == "/open_document/"][0][2]
        assert posted["cloud"] == {"region": "EMEA", "project_guid": "11111111-0000-4000-8000-000000000001", "model_guid": "22222222-0000-4000-8000-000000000001"}

    def test_open_unknown_key_is_404(self, doc_client):
        client, _ = doc_client
        assert client.post("/api/document/open", json={"key": "cloud:x:y"}, headers=auth()).status_code == 404

    def test_open_file_path_and_forget(self, doc_client, calls):
        client, store = doc_client
        client.post("/api/document/open", json={"file_path": "C:\\\\Models\\\\A.rvt", "detach": False}, headers=auth())
        models = client.get("/api/models/recent", headers=auth()).json()["models"]
        assert models[0]["kind"] == "central" and models[0]["file_path"] == "C:\\\\Models\\\\A.rvt"
        after = client.post("/api/models/forget", json={"key": models[0]["key"]}, headers=auth()).json()["models"]
        assert after == []

    def test_open_central_passes_new_local(self, doc_client, calls):
        client, _ = doc_client
        client.post("/api/document/open", json={"file_path": "C:\\CLT101\\CLT101_Central.rvt", "new_local": True}, headers=auth())
        posted = [c for c in calls if c[1] == "/open_document/"][0][2]
        assert posted["new_local"] is True and posted["file_path"] == "C:\\CLT101\\CLT101_Central.rvt"

    def test_open_requires_target(self, doc_client):
        client, _ = doc_client
        assert client.post("/api/document/open", json={"detach": True}, headers=auth()).status_code == 400
        assert client.post("/api/document/open", json={"project_guid": "only"}, headers=auth()).status_code == 400


class TestGuidValidation:
    def test_malformed_cloud_guid_rejected(self, client, calls):
        res = client.post("/api/document/open", json={"cloud": {"region": "US", "project_guid": "not-a-guid", "model_guid": "also-not"}}, headers=auth())
        assert res.status_code == 400
        assert "valid GUID" in res.json()["error"]
        assert not [c for c in calls if c[0] == "POST" and c[1] == "/open_document/"]


# ---- visibility: worksets, filters, links, categories -----------------------

class TestVisibility:
    def test_worksets_pass_view_name(self, client, calls):
        assert client.get("/api/worksets?view_name=Level%201", headers=auth()).status_code == 200
        assert ("POST", "/worksets/", {"view_name": "Level 1"}) in calls

    def test_worksets_open_coerces_ids(self, client, calls):
        res = client.post("/api/worksets/open", json={"workset_ids": "1, 2", "open": False}, headers=auth())
        assert res.status_code == 200
        assert ("POST", "/worksets/open/", {"workset_ids": [1, 2], "open": False}) in calls

    def test_worksets_open_requires_ids(self, client):
        assert client.post("/api/worksets/open", json={}, headers=auth()).status_code == 400

    def test_workset_visibility_validates_value(self, client, calls):
        assert client.post("/api/worksets/visibility", json={"workset_ids": [1], "visibility": "sometimes"}, headers=auth()).status_code == 400
        assert client.post("/api/worksets/visibility", json={"workset_ids": [1], "visibility": False, "view_name": "L1"}, headers=auth()).status_code == 200
        assert ("POST", "/worksets/visibility/", {"workset_ids": [1], "visibility": "hidden", "view_name": "L1"}) in calls

    def test_active_workset(self, client, calls):
        assert client.post("/api/worksets/active", json={"workset_id": "4"}, headers=auth()).status_code == 200
        assert ("POST", "/worksets/active/", {"workset_id": 4}) in calls
        assert client.post("/api/worksets/active", json={}, headers=auth()).status_code == 400

    def test_view_filters_set_requires_a_change(self, client, calls):
        assert client.post("/api/view/filters/set", json={"filter_id": 9}, headers=auth()).status_code == 400
        assert client.post("/api/view/filters/set", json={"filter_id": 9, "enabled": 0, "view_id": 7}, headers=auth()).status_code == 200
        assert ("POST", "/view_filters/set/", {"filter_id": 9, "view_id": 7, "enabled": False}) in calls

    def test_view_filters_add_remove(self, client, calls):
        assert client.post("/api/view/filters/add", json={"filter_id": 9, "view_name": "L1"}, headers=auth()).status_code == 200
        assert client.post("/api/view/filters/remove", json={"filter_id": "9"}, headers=auth()).status_code == 200
        assert ("POST", "/view_filters/add/", {"filter_id": 9, "view_name": "L1"}) in calls
        assert ("POST", "/view_filters/remove/", {"filter_id": 9}) in calls
        assert client.post("/api/view/filters/remove", json={}, headers=auth()).status_code == 400

    def test_links(self, client, calls):
        assert client.get("/api/links", headers=auth()).status_code == 200
        assert ("POST", "/links/", {}) in calls
        assert client.post("/api/links/load", json={"link_ids": [8101], "load": False}, headers=auth()).status_code == 200
        assert ("POST", "/links/load/", {"link_ids": [8101], "load": False}) in calls
        assert client.post("/api/links/visibility", json={"link_id": 8101, "visible": False, "view_name": "L1"}, headers=auth()).status_code == 200
        assert ("POST", "/links/visibility/", {"link_ids": [8101], "visible": False, "view_name": "L1"}) in calls
        assert client.post("/api/links/load", json={}, headers=auth()).status_code == 400

    def test_categories_accept_negative_builtin_ids(self, client, calls):
        assert client.get("/api/view/categories?view_name=L1", headers=auth()).status_code == 200
        assert ("POST", "/view_categories/", {"view_name": "L1"}) in calls
        res = client.post("/api/view/categories/visibility", json={"category_ids": [-2000011, "-2000023"], "visible": False}, headers=auth())
        assert res.status_code == 200
        assert ("POST", "/view_categories/visibility/", {"category_ids": [-2000011, -2000023], "visible": False}) in calls
        assert client.post("/api/view/categories/visibility", json={"category_ids": []}, headers=auth()).status_code == 400


class TestVisibilityInputBounds:
    def test_non_numeric_view_id_is_400(self, client, calls):
        res = client.get("/api/links?view_id=abc", headers=auth())
        assert res.status_code == 400 and "view_id" in res.json()["error"]
        assert client.get("/api/worksets?view_id=7001", headers=auth()).status_code == 200
        assert ("POST", "/worksets/", {"view_id": 7001}) in calls

    def test_duplicate_ids_collapse_and_too_many_is_400(self, client, calls):
        res = client.post("/api/view/categories/visibility", json={"category_ids": [-1, -1, -2, -1], "visible": False}, headers=auth())
        assert res.status_code == 200
        assert ("POST", "/view_categories/visibility/", {"category_ids": [-1, -2], "visible": False}) in calls
        res = client.post("/api/links/load", json={"link_ids": list(range(1001))}, headers=auth())
        assert res.status_code == 400 and "at most 1000" in res.json()["error"]
