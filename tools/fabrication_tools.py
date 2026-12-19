# -*- coding: utf-8 -*-
"""Spatial BIM Fabrication tools: extract spool data from Revit and push it
to the Fabrication API (fabrication/backend).

Configuration (environment variables):
    SBFAB_API_URL   base URL of the Fabrication API, e.g. http://localhost:8000
    SBFAB_API_KEY   value of FAB_INGEST_API_KEY on the server
"""

import json
import os
from typing import Any, Dict, List, Optional

import httpx
from mcp.server.fastmcp import Context

from .utils import format_response

SBFAB_API_URL = os.environ.get("SBFAB_API_URL", "http://127.0.0.1:8000").rstrip("/")
SBFAB_API_KEY = os.environ.get("SBFAB_API_KEY", "dev-ingest-key")


async def fetch_mappings(client: Optional[httpx.AsyncClient] = None) -> Optional[List[Dict[str, Any]]]:
    """Parameter mappings from the Fabrication API; None if it cannot be reached
    (the Revit side then falls back to its built-in defaults)."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=10.0)
    try:
        r = await client.get(f"{SBFAB_API_URL}/api/v1/parameter-mappings/export",
                             headers={"X-API-Key": SBFAB_API_KEY})
        if r.status_code == 200:
            return r.json().get("mappings")
        return None
    except Exception:
        return None
    finally:
        if own:
            await client.aclose()


async def post_payload(payload: Dict[str, Any], validate_only: bool = False) -> Dict[str, Any]:
    path = "/api/v1/ingest/revit/validate" if validate_only else "/api/v1/ingest/revit"
    async with httpx.AsyncClient(timeout=120.0) as client:
        r = await client.post(f"{SBFAB_API_URL}{path}", json=payload, headers={"X-API-Key": SBFAB_API_KEY})
        try:
            body = r.json()
        except Exception:
            body = {"detail": r.text}
        if r.status_code >= 400:
            return {"status": "error", "http_status": r.status_code, "detail": body}
        body["status"] = "success"
        return body


def summarize_push(result: Dict[str, Any], warnings: List[str]) -> str:
    lines = ["=== SPATIAL BIM FABRICATION PUSH ==="]
    if result.get("status") == "error":
        lines.append(f"FAILED (HTTP {result.get('http_status')}): {result.get('detail')}")
        return "\n".join(lines)
    lines.append(f"Project: {result.get('project_id')} ({'created' if result.get('project_created') else 'existing'})")
    for p in result.get("packages", []):
        lines.append(f"Package {p['name']}: {'created' if p['created'] else 'updated'} (rev {p['revision']}), {len(p['spools'])} spools")
        for s in p["spools"]:
            lines.append(f"  - {s['name']}: {s['item_count']} items, material {s.get('material_type') or '?'}, workflow {s.get('workflow') or '?'}"
                         + (" (new)" if s["created"] else ""))
    for w in (result.get("warnings") or []) + list(warnings or []):
        lines.append(f"WARNING: {w}")
    return "\n".join(lines)


def register_fabrication_tools(mcp, revit_get, revit_post):
    """Register fabrication tools"""

    @mcp.tool()
    async def list_fabrication_parameters(ctx: Context) -> str:
        """List the Revit parameters (with sample values) found on pipe / fabrication
        elements in the active view. Use this to decide which parameters to map in
        Spatial BIM Fabrication > Settings > Revit parameter mapping."""
        response = await revit_get("/fabrication/parameters/", ctx, timeout=120.0)
        if isinstance(response, dict) and response.get("status") == "success":
            lines = [f"Scope: {response['scope']} — {response['element_count']} elements",
                     "Categories: " + ", ".join(f"{k} ({v})" for k, v in response["categories"].items()), ""]
            for p in response["parameters"]:
                lines.append(f"{p['name']}: {p['sample'][:60]}")
            return "\n".join(lines)
        return format_response(response)

    @mcp.tool()
    async def list_fabrication_sheets(ctx: Context) -> str:
        """List sheets that have a 3D view placed on them: the candidates for a
        fabrication package (one package per sheet, named by sheet number)."""
        response = await revit_get("/fabrication/sheets/", ctx, timeout=60.0)
        if isinstance(response, dict) and response.get("status") == "success":
            return "\n".join(f"{s['sheet_number']}  {s['sheet_name']}  [{', '.join(s['views_3d'])}]"
                             for s in response["sheets"]) or "No sheets with 3D views found."
        return format_response(response)

    @mcp.tool()
    async def extract_fabrication_data(
        ctx: Context,
        scope: str = "view",
        sheet_number: Optional[str] = None,
        view_name: Optional[str] = None,
        package_name: Optional[str] = None,
        job_code: Optional[str] = None,
    ) -> str:
        """Extract spool / part data from Revit as the Spatial BIM Fabrication payload
        WITHOUT pushing it. Returns JSON.

        scope: "sheet" (all views on the sheet; package = sheet number), "view"
        (active view or view_name), "selection", or "model". Parameter mappings are
        read live from the Fabrication API; if it is unreachable the built-in
        defaults are used."""
        mappings = await fetch_mappings()
        body = {"scope": scope, "sheet_number": sheet_number, "view_name": view_name,
                "package_name": package_name, "job_code": job_code, "mappings": mappings}
        response = await revit_post("/fabrication/extract/", body, ctx, timeout=300.0)
        if isinstance(response, dict) and response.get("status") == "success":
            return json.dumps(response, indent=2, default=str)
        return format_response(response)

    @mcp.tool()
    async def push_to_spatial_fab(
        ctx: Context,
        scope: str = "sheet",
        sheet_number: Optional[str] = None,
        view_name: Optional[str] = None,
        package_name: Optional[str] = None,
        job_code: Optional[str] = None,
        due_date: Optional[str] = None,
        dry_run: bool = False,
    ) -> str:
        """Push a package of spools from Revit to Spatial BIM Fabrication.

        Typical use: push_to_spatial_fab(scope="sheet", sheet_number="L-01_DW-S-01-B-02").
        The package is created (or updated, bumping its revision) under the job code
        parsed from the Revit file name, lands in Pending Approval, and each spool is
        assigned a material type and workflow from the server's rules. Set dry_run to
        validate without writing."""
        mappings = await fetch_mappings()
        body = {"scope": scope, "sheet_number": sheet_number, "view_name": view_name,
                "package_name": package_name, "job_code": job_code, "due_date": due_date, "mappings": mappings}
        response = await revit_post("/fabrication/extract/", body, ctx, timeout=300.0)
        if not isinstance(response, dict) or response.get("status") != "success":
            return format_response(response)
        payload = response["payload"]
        if response.get("spool_count", 0) == 0:
            return ("No spools found in " + response.get("scope", scope) + ". "
                    + " ".join(response.get("warnings", [])))
        result = await post_payload(payload, validate_only=dry_run)
        if dry_run:
            return "DRY RUN — payload accepted by the API:\n" + json.dumps(result, indent=2) + \
                   ("\nWarnings: " + "; ".join(response["warnings"]) if response.get("warnings") else "")
        return summarize_push(result, response.get("warnings", []))

    @mcp.tool()
    async def push_fabrication_payload(ctx: Context, payload_json: str, dry_run: bool = False) -> str:
        """Push a previously extracted (or hand-edited) Fabrication payload JSON string
        to the Spatial BIM Fabrication API."""
        try:
            payload = json.loads(payload_json)
        except json.JSONDecodeError as e:
            return f"Invalid JSON: {e}"
        if isinstance(payload, dict) and "payload" in payload:
            payload = payload["payload"]
        result = await post_payload(payload, validate_only=dry_run)
        return json.dumps(result, indent=2) if dry_run else summarize_push(result, [])
