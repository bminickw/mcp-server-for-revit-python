# -*- coding: utf-8 -*-
"""Thin wrapper around the MCP server's Revit connection for the phone app.

The remote server reuses the exact same discovery and HTTP helpers that the
MCP tools use (see main.py), so the phone talks to the same Revit instance
Claude does and gets identical behaviour.
"""

import base64
import json
import re
from typing import Any, Awaitable, Callable, Dict, List, Optional, Union

Response = Union[Dict[str, Any], str]


class BridgeError(Exception):
    """Raised when Revit returned an error for a bridge call."""

    def __init__(self, message: str, status: int = 502, payload: Optional[Dict] = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.payload = payload or {}


def _raise_if_error(response: Response) -> Dict[str, Any]:
    """Normalise the MCP helpers' responses: dict on success, raise on error."""
    if isinstance(response, dict):
        status = str(response.get("status", "")).lower()
        if "error" in response and status not in ("success", "active"):
            raise BridgeError(str(response["error"]), status=502, payload=response)
        return response
    text = str(response)
    status = 502
    payload: Dict[str, Any] = {}
    if "No Revit Routes server found" in text or "Could not connect" in text:
        status = 503
    elif "timed out" in text:
        status = 504
    else:
        # main.py formats HTTP failures as "Error: <code> - <body>"; surface the
        # Revit-side message and keep a 404 a 404.
        match = re.match(r"^Error:\s*(\d{3})\s*-\s*(.*)$", text, re.S)
        if match:
            code, body = int(match.group(1)), match.group(2).strip()
            try:
                payload = json.loads(body)
            except ValueError:
                payload = {}
            if isinstance(payload, dict) and (payload.get("error") or payload.get("message")):
                text = str(payload.get("error") or payload.get("message"))
                # Per-element failures carry the useful reason.
                results = payload.get("results")
                if isinstance(results, list) and results and isinstance(results[0], dict) and results[0].get("error"):
                    text = str(results[0]["error"])
            elif body:
                text = body[:300]
            if code == 404:
                status = 404
            elif code == 400:
                status = 400
    raise BridgeError(text, status=status, payload=payload)


class RevitBridge:
    """Async facade over the MCP server's Revit helpers."""

    def __init__(
        self,
        revit_get: Callable[..., Awaitable[Response]],
        revit_post: Callable[..., Awaitable[Response]],
        discover_instances: Callable[[], Awaitable[List[Dict[str, Any]]]],
        select_instance: Callable[[int], Awaitable[Dict[str, Any]]],
        get_active_port: Callable[[], Optional[int]],
    ):
        self._get = revit_get
        self._post = revit_post
        self._discover = discover_instances
        self._select = select_instance
        self._active_port = get_active_port

    @classmethod
    def from_main(cls) -> "RevitBridge":
        """Build a bridge on top of main.py's module-level helpers."""
        import main  # noqa: WPS433 (import inside function is intentional)

        return cls(
            main.revit_get,
            main.revit_post,
            main.discover_revit_instances,
            main.select_revit_instance,
            lambda: main._active_port,
        )

    # ---- generic helpers -------------------------------------------------

    async def get(self, endpoint: str, timeout: float = 30.0) -> Dict[str, Any]:
        return _raise_if_error(await self._get(endpoint, None, timeout=timeout))

    async def post(self, endpoint: str, payload: Dict[str, Any], timeout: float = 30.0) -> Dict[str, Any]:
        return _raise_if_error(await self._post(endpoint, payload, None, timeout=timeout))

    # ---- status / instances ------------------------------------------------

    async def status(self) -> Dict[str, Any]:
        """Revit status with instance information, never raising."""
        instances = await self._discover()
        active = self._active_port()
        for inst in instances:
            inst["is_active"] = inst.get("port") == active
        result: Dict[str, Any] = {
            "connected": False,
            "active_port": active,
            "instances": instances,
        }
        try:
            status = await self.get("/status/", timeout=10.0)
            result.update(
                {
                    "connected": True,
                    "document_title": status.get("document_title"),
                    "revit_version": status.get("revit_version"),
                    "health": status.get("health"),
                }
            )
        except BridgeError as exc:
            result["error"] = exc.message
            if exc.payload.get("revit_version"):
                result["revit_version"] = exc.payload["revit_version"]
        return result

    async def select_instance(self, port: int) -> Dict[str, Any]:
        result = await self._select(port)
        if result.get("status") == "error":
            raise BridgeError(result.get("message", "Could not select instance"), status=404)
        return result

    # ---- images -----------------------------------------------------------

    async def view_image(self, view_name: str) -> bytes:
        """Export a view and return raw PNG bytes."""
        from urllib.parse import quote

        response = await self.get("/get_view/{}".format(quote(view_name, safe="")), timeout=90.0)
        data = response.get("image_data")
        if not data:
            raise BridgeError("Revit returned no image data", status=502, payload=response)
        return base64.b64decode(data)
