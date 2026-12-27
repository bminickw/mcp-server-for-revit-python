# -*- coding: utf-8 -*-
"""Auto-spooling tools: turn MEP fabrication runs into spool sheets."""

import json
from typing import List, Optional

from mcp.server.fastmcp import Context
from .utils import format_response


def _dump(response):
    if isinstance(response, dict):
        status = response.get("status", "")
        if status == "success":
            return json.dumps(response, indent=2, default=str)
    return format_response(response)


def register_spooling_tools(mcp, revit_get, revit_post):
    """Register spooling tools with the MCP server."""

    @mcp.tool()
    async def spooling_status(ctx: Context = None) -> str:
        """
        Check the open Revit model's readiness for auto-spooling.

        Reports fabrication part count, field-joint symbols found, existing
        spool sheets, whether the SB_ and M_ (MSuite) parameters exist,
        tag family and title blocks available, and the fabrication
        configuration name. Read-only.
        """
        response = await revit_get("/spooling/status/", ctx, timeout=60.0)
        return _dump(response)

    @mcp.tool()
    async def spooling_analyze(
        scope: str = "selection",
        element_ids: Optional[List[int]] = None,
        level: Optional[str] = None,
        sector: str = "01",
        bundle: str = "01",
        renumber: bool = False,
        verbose: bool = False,
        ctx: Context = None,
    ) -> str:
        """
        Dry run of auto-spooling. Changes nothing in the model.

        Reads MEP Fabrication Parts (copper press/solder domestic water by
        default), finds field-joint symbol families, cuts the connected
        runs at those joints and at excluded elements (hangers, flanged
        valves, equipment), and reports the resulting spools with their
        bill of materials, cut list, joint schedule, chosen views and
        scale, plus warnings (straights over 20 ft, symbols far from a
        joint, elements owned by other users, spools too long for 11x17).

        Args:
            scope: "selection" (current Revit selection, expanded along the
                connected run), "view" (active view), "all", or "ids".
            element_ids: Element ids when scope is "ids".
            level: Level code for names, e.g. "L-01". Default: from the parts' level.
            sector: Sector token for names, e.g. "01".
            bundle: Bundle token for names, e.g. "02". Package name becomes
                e.g. L-01_DW-S-01-B-02 and spools L-01_DCW-S-01-B-02-01...
            renumber: True to renumber tags 1..N instead of keeping
                existing item numbers (gaps are kept by default on re-runs).
            verbose: Include per-view dimension plans in the output.
        """
        if ctx:
            await ctx.info("Analyzing fabrication parts for spooling...")
        payload = {
            "scope": scope, "element_ids": element_ids, "level": level,
            "sector": sector, "bundle": bundle, "renumber": renumber, "verbose": verbose,
        }
        response = await revit_post("/spooling/analyze/", payload, ctx, timeout=300.0)
        return _dump(response)

    @mcp.tool()
    async def spooling_generate(
        scope: str = "selection",
        element_ids: Optional[List[int]] = None,
        level: Optional[str] = None,
        sector: str = "01",
        bundle: str = "01",
        renumber: bool = False,
        export_pdf: bool = False,
        output_folder: Optional[str] = None,
        spool_names: Optional[List[str]] = None,
        ctx: Context = None,
    ) -> str:
        """
        Build or refresh spool sheets for the analyzed runs. MODIFIES THE MODEL.

        For every spool: writes SB_ identity/item/joint parameters and any
        M_ (MSuite) parameters that exist, creates (or rebuilds in place,
        keeping the sheet and spool number) a SW isometric with item tags,
        a plan, the elevations needed, dimension strings, and BOM, cut
        list and joint tables on an 11x17 sheet. Optionally exports each
        sheet to PDF (plus a JSON sidecar with the same data).

        Run spooling_analyze first and review its warnings. Each spool is
        its own transaction; a failing spool is reported and the others
        still build.

        Args:
            scope, element_ids, level, sector, bundle, renumber: as spooling_analyze.
            export_pdf: Export each built sheet to PDF.
            output_folder: Folder for PDFs/JSON. Default: <model folder>/Spools.
            spool_names: Only build these spool names (from the analysis).
        """
        if ctx:
            await ctx.info("Generating spool sheets...")
        payload = {
            "scope": scope, "element_ids": element_ids, "level": level,
            "sector": sector, "bundle": bundle, "renumber": renumber,
            "export_pdf": export_pdf, "output_folder": output_folder, "spool_names": spool_names,
        }
        response = await revit_post("/spooling/generate/", payload, ctx, timeout=1800.0)
        return _dump(response)

    @mcp.tool()
    async def spooling_export_pdf(
        spool_names: List[str],
        output_folder: Optional[str] = None,
        ctx: Context = None,
    ) -> str:
        """
        Export existing spool sheets (by spool name == sheet number) to PDF.

        Args:
            spool_names: Spool names / sheet numbers to export.
            output_folder: Destination folder. Default: <model folder>/Spools.
        """
        payload = {"spool_names": spool_names, "output_folder": output_folder}
        response = await revit_post("/spooling/export/", payload, ctx, timeout=900.0)
        return _dump(response)

    @mcp.tool()
    async def spooling_get_config(ctx: Context = None) -> str:
        """
        Show the effective spooling configuration (parameter names, scope
        keywords, naming templates, sheet slots, scales) and any session
        overrides.
        """
        response = await revit_get("/spooling/config/", ctx)
        return _dump(response)

    @mcp.tool()
    async def spooling_set_config(
        overrides_json: str,
        reset: bool = False,
        ctx: Context = None,
    ) -> str:
        """
        Overlay spooling configuration for this Revit session.

        Pass a JSON object with the same keys as spooling_get_config, e.g.
        {"msuite_params": {"spool": "M_SpoolName"}, "tag_family": "Fab Pipe Tag"}
        or {"material_keywords": []} to spool every material. Nested keys
        merge; set reset=true to drop all earlier overrides first.
        Persistent settings belong in spooling_config.json beside the extension.
        """
        try:
            overrides = json.loads(overrides_json) if overrides_json else {}
        except ValueError as exc:
            return "Error: overrides_json is not valid JSON: {}".format(exc)
        payload = {"overrides": overrides, "reset": reset}
        response = await revit_post("/spooling/config/", payload, ctx)
        return _dump(response)
