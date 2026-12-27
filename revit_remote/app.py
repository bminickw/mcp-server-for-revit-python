# -*- coding: utf-8 -*-
"""Starlette application serving the Revit Remote phone app and its API."""

import json
import re
import os
from pathlib import Path
from typing import Any, Dict, Optional

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .assistant import Assistant, serialize_event
from .auth import extract_token, token_matches
from .bridge import BridgeError, RevitBridge
from .recent import RecentModels, entry_from_document_info

STATIC_DIR = Path(__file__).parent / "static"
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _error(message: str, status: int = 400, **extra: Any) -> JSONResponse:
    payload = {"error": message}
    payload.update(extra)
    return JSONResponse(payload, status_code=status)


async def _json_body(request: Request) -> Dict[str, Any]:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")


def _int_list(values: Any) -> list:
    """Coerce element ids from a list, a single number, or a comma/space separated string."""
    if values is None:
        return []
    if isinstance(values, (int, float)):
        values = [values]
    elif isinstance(values, str):
        values = [v for v in re.split(r"[\s,;]+", values) if v]
    elif not isinstance(values, (list, tuple, set)):
        return []
    out: list = []
    seen = set()
    for value in values:
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number not in seen:  # duplicates would only make Revit do the same thing twice
            seen.add(number)
            out.append(number)
    return out


MAX_IDS_PER_REQUEST = 1000


class _BadInput(Exception):
    """Raised by request parsers; the route wrapper turns it into a 400."""


def _ids(values: Any, what: str) -> list:
    ids = _int_list(values)
    if not ids:
        raise _BadInput("{} is required".format(what))
    if len(ids) > MAX_IDS_PER_REQUEST:
        raise _BadInput("{}: at most {} ids per request (got {})".format(what, MAX_IDS_PER_REQUEST, len(ids)))
    return ids


def _int_or(value: Any, default: int, lo: int = 1, hi: int = 100000) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, number))


def _element_filters(source: Any) -> Dict[str, str]:
    """Optional search/category filters for element listings (bounded strings)."""
    out: Dict[str, str] = {}
    search = str(source.get("search") or source.get("q") or "").strip()
    if search:
        out["search"] = search[:200]
    category = str(source.get("category") or "").strip()
    if category and category.lower() != "all":
        out["category"] = category[:100]
    return out


class TokenAuthMiddleware(BaseHTTPMiddleware):
    """Require the pairing token on every /api request."""

    def __init__(self, app, token: str):
        super().__init__(app)
        self.token = token

    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/api/"):
            candidate = extract_token(request.headers, request.query_params)
            if not token_matches(self.token, candidate):
                return _error("Unauthorized: pair this phone with the token shown on the workstation.", 401)
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response


def create_app(
    bridge: Optional[RevitBridge] = None,
    token: str = "",
    assistant: Optional[Assistant] = None,
    pairing_urls: Optional[list] = None,
    recent_store: Optional[RecentModels] = None,
) -> Starlette:
    """Build the ASGI app. Dependencies are injectable for tests."""
    if bridge is None:
        bridge = RevitBridge.from_main()
    if recent_store is None:
        recent_store = RecentModels()
    if assistant is None:
        import main

        assistant = Assistant(main.mcp)
    pairing_urls = pairing_urls or []

    # ---- status ------------------------------------------------------------------

    async def api_status(request: Request):
        status = await bridge.status()
        status["assistant"] = assistant.info()
        return JSONResponse(status)

    async def api_instances(request: Request):
        status = await bridge.status()
        return JSONResponse({"instances": status["instances"], "active_port": status["active_port"]})

    async def api_select_instance(request: Request):
        body = await _json_body(request)
        try:
            port = int(body.get("port"))
        except (TypeError, ValueError):
            return _error("port is required")
        return JSONResponse(await bridge.select_instance(port))

    # ---- model -------------------------------------------------------------------

    async def api_model(request: Request):
        return JSONResponse(await bridge.get("/model_info/"))

    async def api_levels(request: Request):
        return JSONResponse(await bridge.get("/list_levels/"))

    # ---- views -------------------------------------------------------------------

    async def api_views(request: Request):
        return JSONResponse(await bridge.get("/list_views/"))

    async def api_current_view(request: Request):
        return JSONResponse(await bridge.get("/current_view_info/"))

    async def api_view_image(request: Request):
        name = request.query_params.get("name", "").strip()
        if not name:
            return _error("name query parameter is required")
        image = await bridge.view_image(name)
        return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})

    async def api_activate_view(request: Request):
        body = await _json_body(request)
        payload: Dict[str, Any] = {}
        if body.get("view_name"):
            payload["view_name"] = body["view_name"]
        if body.get("view_id") is not None:
            payload["view_id"] = body["view_id"]
        if not payload:
            return _error("view_name or view_id is required")
        return JSONResponse(await bridge.post("/activate_view/", payload))

    # ---- visibility: worksets, view filters, links --------------------------

    def _view_ref(body: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if body.get("view_name"):
            out["view_name"] = str(body["view_name"])[:300]
        elif body.get("view_id") not in (None, ""):
            try:
                out["view_id"] = int(body["view_id"])
            except (TypeError, ValueError):
                raise _BadInput("view_id must be a number")
        return out

    def _guard(handler):
        """Turn parser errors into a 400 instead of a traceback."""
        async def wrapped(request: Request):
            try:
                return await handler(request)
            except _BadInput as exc:
                return _error(str(exc))
        wrapped.__name__ = handler.__name__
        return wrapped

    async def api_worksets(request: Request):
        return JSONResponse(await bridge.post("/worksets/", _view_ref(request.query_params), timeout=60.0))

    async def api_worksets_open(request: Request):
        body = await _json_body(request)
        ids = _ids(body.get("workset_ids") if body.get("workset_ids") is not None else body.get("workset_id"), "workset_ids")
        return JSONResponse(await bridge.post("/worksets/open/", {"workset_ids": ids, "open": bool(body.get("open", True))}, timeout=600.0))

    async def api_worksets_visibility(request: Request):
        body = await _json_body(request)
        ids = _ids(body.get("workset_ids") if body.get("workset_ids") is not None else body.get("workset_id"), "workset_ids")
        visibility = body.get("visibility")
        if isinstance(visibility, bool):
            visibility = "visible" if visibility else "hidden"
        if visibility not in ("visible", "hidden", "default"):
            return _error("visibility must be visible, hidden or default")
        payload: Dict[str, Any] = {"workset_ids": ids, "visibility": visibility}
        payload.update(_view_ref(body))
        return JSONResponse(await bridge.post("/worksets/visibility/", payload, timeout=120.0))

    async def api_worksets_active(request: Request):
        body = await _json_body(request)
        ids = _int_list(body.get("workset_id"))
        if not ids:
            return _error("workset_id is required")
        return JSONResponse(await bridge.post("/worksets/active/", {"workset_id": ids[0]}))

    async def api_view_filters(request: Request):
        return JSONResponse(await bridge.post("/view_filters/", _view_ref(request.query_params), timeout=60.0))

    def _filter_payload(body: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ids = _int_list(body.get("filter_id"))
        if not ids:
            return None
        payload: Dict[str, Any] = {"filter_id": ids[0]}
        payload.update(_view_ref(body))
        return payload

    async def api_view_filter_set(request: Request):
        body = await _json_body(request)
        payload = _filter_payload(body)
        if payload is None:
            return _error("filter_id is required")
        if body.get("enabled") is None and body.get("visible") is None:
            return _error("enabled or visible is required")
        if body.get("enabled") is not None:
            payload["enabled"] = bool(body["enabled"])
        if body.get("visible") is not None:
            payload["visible"] = bool(body["visible"])
        return JSONResponse(await bridge.post("/view_filters/set/", payload, timeout=120.0))

    async def api_view_filter_add(request: Request):
        payload = _filter_payload(await _json_body(request))
        if payload is None:
            return _error("filter_id is required")
        return JSONResponse(await bridge.post("/view_filters/add/", payload, timeout=120.0))

    async def api_view_filter_remove(request: Request):
        payload = _filter_payload(await _json_body(request))
        if payload is None:
            return _error("filter_id is required")
        return JSONResponse(await bridge.post("/view_filters/remove/", payload, timeout=120.0))

    async def api_links(request: Request):
        return JSONResponse(await bridge.post("/links/", _view_ref(request.query_params), timeout=60.0))

    async def api_links_load(request: Request):
        body = await _json_body(request)
        ids = _ids(body.get("link_ids") if body.get("link_ids") is not None else body.get("link_id"), "link_ids")
        return JSONResponse(await bridge.post("/links/load/", {"link_ids": ids, "load": bool(body.get("load", True))}, timeout=600.0))

    async def api_links_visibility(request: Request):
        body = await _json_body(request)
        ids = _ids(body.get("link_ids") if body.get("link_ids") is not None else body.get("link_id"), "link_ids")
        payload: Dict[str, Any] = {"link_ids": ids, "visible": bool(body.get("visible", True))}
        payload.update(_view_ref(body))
        return JSONResponse(await bridge.post("/links/visibility/", payload, timeout=120.0))

    async def api_view_categories(request: Request):
        return JSONResponse(await bridge.post("/view_categories/", _view_ref(request.query_params), timeout=60.0))

    async def api_view_categories_visibility(request: Request):
        body = await _json_body(request)
        ids = _ids(body.get("category_ids") if body.get("category_ids") is not None else body.get("category_id"), "category_ids")
        payload: Dict[str, Any] = {"category_ids": ids, "visible": bool(body.get("visible", True))}
        payload.update(_view_ref(body))
        return JSONResponse(await bridge.post("/view_categories/visibility/", payload, timeout=120.0))

    async def api_current_view_elements(request: Request):
        body = await _json_body(request)
        payload = {
            "limit": _int_or(body.get("limit"), 500),
            "include_levels": bool(body.get("include_levels", True)),
            "include_location": bool(body.get("include_location", False)),
        }
        payload.update(_element_filters(body))
        return JSONResponse(await bridge.post("/current_view_elements/", payload, timeout=120.0))

    # ---- elements ----------------------------------------------------------------

    async def api_selection(request: Request):
        q = request.query_params
        payload = {"limit": _int_or(q.get("limit"), 500)}
        payload.update(_element_filters(q))
        return JSONResponse(await bridge.post("/selected_elements/", payload, timeout=120.0))

    async def api_select(request: Request):
        body = await _json_body(request)
        ids = _int_list(body.get("element_ids"))
        payload = {"element_ids": ids, "show": bool(body.get("show", True))}
        return JSONResponse(await bridge.post("/select_elements/", payload))

    async def api_element(request: Request):
        element_id = request.path_params["element_id"]
        return JSONResponse(await bridge.get("/element_info/{}".format(int(element_id))))

    async def api_set_parameter(request: Request):
        body = await _json_body(request)
        ids = _int_list(body.get("element_ids"))
        name = (body.get("parameter_name") or "").strip()
        if not ids or not name:
            return _error("element_ids and parameter_name are required")
        payload = {"element_ids": ids, "parameter_name": name, "value": body.get("value")}
        return JSONResponse(await bridge.post("/set_parameter/", payload))

    async def api_delete(request: Request):
        body = await _json_body(request)
        ids = _int_list(body.get("element_ids"))
        if not ids:
            return _error("element_ids is required")
        return JSONResponse(await bridge.post("/delete_elements/", {"element_ids": ids}))

    # ---- document ----------------------------------------------------------------

    async def api_document(request: Request):
        info = await bridge.get("/document_info/")
        # Remember how to reopen this model (cloud GUIDs or central path).
        recent_store.remember(entry_from_document_info(info))
        return JSONResponse(info)

    async def api_recent_models(request: Request):
        return JSONResponse({"models": recent_store.list()})

    async def api_forget_model(request: Request):
        body = await _json_body(request)
        if not body.get("key"):
            return _error("key is required")
        return JSONResponse({"models": recent_store.forget(body["key"])})

    async def api_open_document(request: Request):
        body = await _json_body(request)
        payload: Dict[str, Any] = {
            "detach": bool(body.get("detach", False)),
            "audit": bool(body.get("audit", False)),
        }
        if body.get("close_worksets"):
            payload["close_worksets"] = True
        if body.get("new_local"):
            payload["new_local"] = True
        if body.get("key"):
            stored = recent_store.open_payload(body["key"])
            if not stored:
                return _error("Unknown recent model", 404)
            payload.update(stored)
        elif body.get("cloud") or (body.get("project_guid") and body.get("model_guid")):
            cloud = body.get("cloud") or {}
            payload["cloud"] = {
                "region": (cloud.get("region") or body.get("region") or "US").strip(),
                "project_guid": (cloud.get("project_guid") or body.get("project_guid") or "").strip(),
                "model_guid": (cloud.get("model_guid") or body.get("model_guid") or "").strip(),
            }
            if not payload["cloud"]["project_guid"] or not payload["cloud"]["model_guid"]:
                return _error("project_guid and model_guid are required for a cloud model")
            for label in ("project_guid", "model_guid"):
                payload["cloud"][label] = payload["cloud"][label].strip("{}")
                if not GUID_RE.match(payload["cloud"][label]):
                    return _error("{} is not a valid GUID (expected 8-4-4-4-12 hex digits)".format(label))
        elif body.get("file_path"):
            payload["file_path"] = body["file_path"].strip()
        else:
            return _error("Provide file_path, cloud GUIDs, or a recent model key")
        result = await bridge.post("/open_document/", payload, timeout=600.0)
        title = result.get("document_title")
        if payload.get("cloud"):
            recent_store.remember({"kind": "cloud", "title": title or "Cloud model", "cloud": payload["cloud"]})
        elif payload.get("file_path") and not payload["detach"]:
            recent_store.remember({"kind": "central" if result.get("is_workshared") else "file",
                                   "title": title or payload["file_path"], "file_path": payload["file_path"]})
        return JSONResponse(result)

    async def api_save(request: Request):
        body = await _json_body(request)
        payload = {"file_path": body["file_path"]} if body.get("file_path") else {}
        return JSONResponse(await bridge.post("/save_document/", payload, timeout=120.0))

    async def api_sync(request: Request):
        body = await _json_body(request)
        payload = {
            "comment": body.get("comment", "Synced from Spatial BIM Remote"),
            "compact": bool(body.get("compact", False)),
            "relinquish_all": bool(body.get("relinquish_all", True)),
        }
        return JSONResponse(await bridge.post("/sync_with_central/", payload, timeout=300.0))

    # ---- code --------------------------------------------------------------------

    async def api_code(request: Request):
        body = await _json_body(request)
        code = body.get("code", "")
        if not code.strip():
            return _error("code is required")
        payload = {"code": code, "description": body.get("description", "Run from Spatial BIM Remote")}
        return JSONResponse(await bridge.post("/execute_code/", payload, timeout=120.0))

    # ---- assistant ---------------------------------------------------------------

    async def api_assistant_info(request: Request):
        return JSONResponse(assistant.info())

    async def api_assistant_chat(request: Request):
        body = await _json_body(request)
        text = (body.get("message") or "").strip()
        if not text:
            return _error("message is required")
        conversation_id = body.get("conversation_id")

        async def event_stream():
            async for event in assistant.run(conversation_id, text):
                yield serialize_event(event)

        return StreamingResponse(
            event_stream(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    async def api_assistant_reset(request: Request):
        body = await _json_body(request)
        if body.get("conversation_id"):
            assistant.reset(body["conversation_id"])
        return JSONResponse({"status": "success"})

    # ---- pairing (workstation only) -----------------------------------------------

    async def pair(request: Request):
        client_host = request.client.host if request.client else None
        if client_host not in LOOPBACK_HOSTS:
            return HTMLResponse("<h1>Pairing is only available from the workstation itself.</h1>", status_code=403)
        urls = list(pairing_urls)
        chosen = request.query_params.get("url") or (urls[0] if urls else str(request.base_url).rstrip("/"))
        link = "{}/?token={}".format(chosen.rstrip("/"), token)
        svg = None
        try:
            import segno

            svg = segno.make(link, error="m").svg_inline(scale=6, dark="#111827", light=None)
        except ImportError:
            pass
        options = "".join(
            '<option value="{0}"{1}>{0}</option>'.format(u, " selected" if u == chosen else "") for u in urls
        )
        html = (STATIC_DIR / "pair.html").read_text(encoding="utf-8")
        html = (
            html.replace("{{LINK}}", link)
            .replace("{{TOKEN}}", token)
            .replace("{{QR}}", svg or '<p class="muted">Install <code>segno</code> (uv sync --extra remote) to show a QR code.</p>')
            .replace("{{OPTIONS}}", options)
        )
        return HTMLResponse(html)

    # ---- static shell --------------------------------------------------------------

    async def index(request: Request):
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    async def service_worker(request: Request):
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    async def manifest(request: Request):
        return FileResponse(STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")

    async def bridge_error_handler(request: Request, exc: BridgeError):
        return _error(exc.message, exc.status, revit=exc.payload or None)

    async def generic_error_handler(request: Request, exc: Exception):
        return _error("Server error: {}".format(exc), 500)

    routes = [
        Route("/", index),
        Route("/pair", pair),
        Route("/sw.js", service_worker),
        Route("/manifest.webmanifest", manifest),
        Route("/api/status", api_status),
        Route("/api/instances", api_instances),
        Route("/api/instances/select", api_select_instance, methods=["POST"]),
        Route("/api/model", api_model),
        Route("/api/levels", api_levels),
        Route("/api/views", api_views),
        Route("/api/views/current", api_current_view),
        Route("/api/views/current/elements", api_current_view_elements, methods=["POST"]),
        Route("/api/views/image", api_view_image),
        Route("/api/views/activate", api_activate_view, methods=["POST"]),
        Route("/api/worksets", _guard(api_worksets)),
        Route("/api/worksets/open", _guard(api_worksets_open), methods=["POST"]),
        Route("/api/worksets/visibility", _guard(api_worksets_visibility), methods=["POST"]),
        Route("/api/worksets/active", _guard(api_worksets_active), methods=["POST"]),
        Route("/api/view/filters", _guard(api_view_filters)),
        Route("/api/view/filters/set", _guard(api_view_filter_set), methods=["POST"]),
        Route("/api/view/filters/add", _guard(api_view_filter_add), methods=["POST"]),
        Route("/api/view/filters/remove", _guard(api_view_filter_remove), methods=["POST"]),
        Route("/api/view/categories", _guard(api_view_categories)),
        Route("/api/view/categories/visibility", _guard(api_view_categories_visibility), methods=["POST"]),
        Route("/api/links", _guard(api_links)),
        Route("/api/links/load", _guard(api_links_load), methods=["POST"]),
        Route("/api/links/visibility", _guard(api_links_visibility), methods=["POST"]),
        Route("/api/selection", api_selection),
        Route("/api/selection", api_select, methods=["POST"]),
        Route("/api/elements/parameter", api_set_parameter, methods=["POST"]),
        Route("/api/elements/delete", api_delete, methods=["POST"]),
        Route("/api/elements/{element_id:int}", api_element),
        Route("/api/document", api_document),
        Route("/api/document/open", api_open_document, methods=["POST"]),
        Route("/api/models/recent", api_recent_models),
        Route("/api/models/forget", api_forget_model, methods=["POST"]),
        Route("/api/document/save", api_save, methods=["POST"]),
        Route("/api/document/sync", api_sync, methods=["POST"]),
        Route("/api/code", api_code, methods=["POST"]),
        Route("/api/assistant", api_assistant_info),
        Route("/api/assistant/chat", api_assistant_chat, methods=["POST"]),
        Route("/api/assistant/reset", api_assistant_reset, methods=["POST"]),
        Mount("/static", app=StaticFiles(directory=str(STATIC_DIR)), name="static"),
    ]

    app = Starlette(
        routes=routes,
        middleware=[Middleware(TokenAuthMiddleware, token=token)],
        exception_handlers={BridgeError: bridge_error_handler, Exception: generic_error_handler},
    )
    app.state.token = token
    return app
