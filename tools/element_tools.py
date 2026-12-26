# -*- coding: utf-8 -*-
"""Selection, inspection and parameter editing tools for the MCP server."""

import json
from typing import List, Optional, Union
from mcp.server.fastmcp import Context
from .utils import format_response


def _as_json(response):
    """Return dict responses as pretty JSON, pass error strings through."""
    if isinstance(response, dict):
        if response.get("status") == "success" or "error" not in response:
            return json.dumps(response, indent=2)
    return format_response(response)


def register_element_tools(mcp, revit_get, revit_post):
    """Register element tools with the MCP server."""

    @mcp.tool()
    async def get_selected_elements(
        limit: int = 5000, search: str = "", category: str = "", ctx: Context = None
    ) -> str:
        """Get the elements currently selected in the Revit user interface.

        Returns each element's id, name, category, type and level, plus
        count (everything selected) and category_counts. Useful when the
        user says "the selected wall" or "what I have selected". For huge
        selections use search/category to narrow instead of raising limit.
        """
        data = {"limit": limit}
        if search:
            data["search"] = search
        if category:
            data["category"] = category
        response = await revit_post("/selected_elements/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def select_elements(
        element_ids: List[int], show: bool = True, ctx: Context = None
    ) -> str:
        """Select elements in the Revit UI, optionally zooming the active view to them.

        Args:
            element_ids: Element ids to select.
            show: Zoom/scroll the active view to the selection (default True).
        """
        payload = {"element_ids": element_ids, "show": show}
        response = await revit_post("/select_elements/", payload, ctx)
        return format_response(response)

    @mcp.tool()
    async def get_element_info(element_id: int, ctx: Context = None) -> str:
        """Get an element's summary, bounding box and all instance and type parameters.

        Args:
            element_id: The element id to inspect.
        """
        response = await revit_get("/element_info/{}".format(element_id), ctx)
        return _as_json(response)

    @mcp.tool()
    async def set_element_parameter(
        element_ids: List[int],
        parameter_name: str,
        value: Union[str, int, float, bool],
        ctx: Context = None,
    ) -> str:
        """Set an instance parameter on one or more elements.

        Text parameters take a string, Yes/No parameters take true/false,
        and length/number parameters accept either a number in project units
        or a unit string such as "10' 6\"" or "3200 mm".

        Args:
            element_ids: Element ids to modify.
            parameter_name: Exact parameter name as shown in Revit (e.g. "Comments", "Mark").
            value: The new value.
        """
        payload = {
            "element_ids": element_ids,
            "parameter_name": parameter_name,
            "value": value,
        }
        response = await revit_post("/set_parameter/", payload, ctx)
        return _as_json(response)

    @mcp.tool()
    async def delete_elements(element_ids: List[int], ctx: Context = None) -> str:
        """Delete elements from the model by id. Dependent elements are deleted too.

        Args:
            element_ids: Element ids to delete.
        """
        response = await revit_post("/delete_elements/", {"element_ids": element_ids}, ctx)
        return format_response(response)

    @mcp.tool()
    async def activate_view(
        view_name: Optional[str] = None,
        view_id: Optional[int] = None,
        ctx: Context = None,
    ) -> str:
        """Switch the active view in the Revit UI by name or id.

        Args:
            view_name: Exact view name (see list_revit_views).
            view_id: View element id (alternative to view_name).
        """
        payload = {}
        if view_name is not None:
            payload["view_name"] = view_name
        if view_id is not None:
            payload["view_id"] = view_id
        response = await revit_post("/activate_view/", payload, ctx)
        return format_response(response)
