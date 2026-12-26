# -*- coding: utf-8 -*-
"""Document management tools for Revit MCP Server"""

from mcp.server.fastmcp import Context
from .utils import format_response


def register_document_tools(mcp, revit_get, revit_post):
    """Register document management tools with the MCP server."""

    @mcp.tool()
    async def open_document(
        ctx: Context,
        file_path: str = None,
        detach: bool = False,
        audit: bool = False,
        project_guid: str = None,
        model_guid: str = None,
        region: str = "US",
        close_worksets: bool = False,
        new_local: bool = False,
    ) -> str:
        """Open a Revit document in the running Revit instance.

        A file-based central model is opened through a local copy in the user's
        Documents folder (created if needed), never directly. Opens a
        local/network/Revit Server file by path, or a BIM 360 /
        Autodesk Construction Cloud worksharing model by its project and model
        GUIDs (get them from get_document_info while the model is open, or from
        the ACC web URL). Revit must be signed in to an Autodesk account with
        access to the project.

        Args:
            file_path: Absolute path to a .rvt, .rfa, or .rte file (omit for cloud models).
            detach: If True, open detached from central (workshared files only).
                    Preserves worksets but severs the link to the central model.
            audit: If True, audit the file on open to check for corruption.
            project_guid: Cloud project GUID (with model_guid, instead of file_path).
            model_guid: Cloud model GUID.
            region: Cloud region: "US" (default), "EMEA", "AUS" or "APAC".
            close_worksets: Open with all worksets closed (faster first open).
            new_local: For a file-based central model, rename any existing local
                copy and create a fresh one instead of reusing it.
        """
        data = {
            "file_path": file_path or "",
            "detach": detach,
            "audit": audit,
        }
        if project_guid and model_guid:
            data["cloud"] = {
                "region": region or "US",
                "project_guid": project_guid,
                "model_guid": model_guid,
            }
        if close_worksets:
            data["close_worksets"] = True
        if new_local:
            data["new_local"] = True
        if not data["file_path"] and "cloud" not in data:
            return "Error: provide file_path, or project_guid and model_guid for a cloud model."
        response = await revit_post("/open_document/", data, ctx, timeout=300.0)
        return format_response(response)

    @mcp.tool()
    async def get_document_info(ctx: Context = None) -> str:
        """Describe the active document: title, file or central path, whether it is
        workshared, detached, or a cloud (BIM 360 / ACC) model with its region and
        project/model GUIDs, plus the Revit username and version.
        """
        import json

        response = await revit_get("/document_info/", ctx)
        if isinstance(response, dict) and response.get("status") == "success":
            return json.dumps(response, indent=2)
        return format_response(response)

    @mcp.tool()
    async def close_document(
        ctx: Context,
        save: bool = False,
    ) -> str:
        """Close the active Revit document.

        Args:
            save: If True, save the document before closing.
                  If False (default), close without saving.
        """
        data = {"save": save}
        response = await revit_post("/close_document/", data, ctx)
        return format_response(response)

    @mcp.tool()
    async def save_document(
        ctx: Context,
        file_path: str = None,
    ) -> str:
        """Save the active Revit document.

        If file_path is omitted, saves the document in place.
        If file_path is provided, performs a Save As to the new location.

        Args:
            file_path: Optional path for Save As. If omitted, saves in place.
        """
        data = {"file_path": file_path}
        response = await revit_post("/save_document/", data, ctx)
        return format_response(response)

    @mcp.tool()
    async def sync_with_central(
        ctx: Context,
        comment: str = "",
        compact: bool = False,
        relinquish_all: bool = True,
    ) -> str:
        """Synchronize the active workshared document with central.

        Only works with workshared (central model) documents. For non-workshared
        documents, use save_document instead.

        Args:
            comment: Sync comment visible in the worksharing log.
            compact: If True, compact the central model during sync.
            relinquish_all: If True (default), relinquish all borrowed elements
                           and worksets after sync.
        """
        data = {
            "comment": comment,
            "compact": compact,
            "relinquish_all": relinquish_all,
        }
        response = await revit_post("/sync_with_central/", data, ctx, timeout=120.0)
        return format_response(response)
