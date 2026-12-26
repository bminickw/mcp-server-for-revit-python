# -*- coding: utf-8 -*-
"""Worksets and view-filter tools for the Revit MCP server."""

import json
from typing import List, Optional

from mcp.server.fastmcp import Context


def _as_json(response) -> str:
    if isinstance(response, str):
        return response
    return json.dumps(response, indent=2)


def register_visibility_tools(mcp, revit_get, revit_post):
    """Register workset and view-filter tools with the MCP server."""

    @mcp.tool()
    async def get_worksets(view_name: str = "", ctx: Context = None) -> str:
        """List the model's user worksets: open/closed, editable, owner, which
        one is active, and how each is shown in a view (visible, hidden or
        default). Defaults to the active view; pass view_name for another.
        Non-workshared models return workshared=false.
        """
        data = {"view_name": view_name} if view_name else {}
        response = await revit_post("/worksets/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def set_worksets_open(
        workset_ids: List[int], open: bool = True, ctx: Context = None
    ) -> str:
        """Open or close worksets model-wide (like Collaborate > Worksets).
        Closed worksets are not loaded, which speeds up large models. Needs
        Revit 2022+ and no edit in progress.

        Args:
            workset_ids: Workset ids from get_worksets.
            open: True to open, False to close.
        """
        response = await revit_post(
            "/worksets/open/", {"workset_ids": workset_ids, "open": open}, ctx
        )
        return _as_json(response)

    @mcp.tool()
    async def set_workset_visibility(
        workset_ids: List[int],
        visibility: str = "visible",
        view_name: str = "",
        ctx: Context = None,
    ) -> str:
        """Show or hide worksets in a view (Visibility/Graphics > Worksets).

        Args:
            workset_ids: Workset ids from get_worksets.
            visibility: "visible", "hidden" or "default" (use the workset's global setting).
            view_name: The view to change; defaults to the active view.
        """
        data = {"workset_ids": workset_ids, "visibility": visibility}
        if view_name:
            data["view_name"] = view_name
        response = await revit_post("/worksets/visibility/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def set_active_workset(workset_id: int, ctx: Context = None) -> str:
        """Make a workset the active one, so new elements land in it."""
        response = await revit_post("/worksets/active/", {"workset_id": workset_id}, ctx)
        return _as_json(response)

    @mcp.tool()
    async def get_view_filters(view_name: str = "", ctx: Context = None) -> str:
        """List the filters applied to a view (enabled, visible, colours) and
        the other filters in the model that could be added. Defaults to the
        active view. locked_by_template=true means the view template owns the
        filter settings.
        """
        data = {"view_name": view_name} if view_name else {}
        response = await revit_post("/view_filters/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def set_view_filter(
        filter_id: int,
        enabled: Optional[bool] = None,
        visible: Optional[bool] = None,
        view_name: str = "",
        ctx: Context = None,
    ) -> str:
        """Enable/disable or show/hide a filter in a view. Adds the filter to the
        view first if it is not applied yet.

        Args:
            filter_id: Filter id from get_view_filters.
            enabled: Whether the filter's overrides take effect.
            visible: Whether elements matching the filter are shown.
            view_name: The view to change; defaults to the active view.
        """
        data = {"filter_id": filter_id}
        if enabled is not None:
            data["enabled"] = enabled
        if visible is not None:
            data["visible"] = visible
        if view_name:
            data["view_name"] = view_name
        response = await revit_post("/view_filters/set/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def add_view_filter(filter_id: int, view_name: str = "", ctx: Context = None) -> str:
        """Apply an existing filter to a view (see available_filters in get_view_filters)."""
        data = {"filter_id": filter_id}
        if view_name:
            data["view_name"] = view_name
        response = await revit_post("/view_filters/add/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def remove_view_filter(filter_id: int, view_name: str = "", ctx: Context = None) -> str:
        """Remove a filter from a view. The filter itself stays in the model."""
        data = {"filter_id": filter_id}
        if view_name:
            data["view_name"] = view_name
        response = await revit_post("/view_filters/remove/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def get_revit_links(view_name: str = "", ctx: Context = None) -> str:
        """List the Revit links in the model: loaded/unloaded status, file path,
        and whether each is visible in a view (defaults to the active view).
        """
        data = {"view_name": view_name} if view_name else {}
        response = await revit_post("/links/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def set_revit_links_loaded(
        link_ids: List[int], load: bool = True, ctx: Context = None
    ) -> str:
        """Load (reload) or unload Revit links model-wide, like Manage Links.
        Unloading frees memory and hides the link everywhere; loading brings it back.

        Args:
            link_ids: Link ids from get_revit_links (instance or type ids).
            load: True to load, False to unload.
        """
        response = await revit_post("/links/load/", {"link_ids": link_ids, "load": load}, ctx)
        return _as_json(response)

    @mcp.tool()
    async def set_revit_link_visibility(
        link_ids: List[int], visible: bool = True, view_name: str = "", ctx: Context = None
    ) -> str:
        """Show or hide Revit link instances in one view (the link stays loaded).

        Args:
            link_ids: Link instance ids from get_revit_links.
            visible: True to show, False to hide in the view.
            view_name: The view to change; defaults to the active view.
        """
        data = {"link_ids": link_ids, "visible": visible}
        if view_name:
            data["view_name"] = view_name
        response = await revit_post("/links/visibility/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def get_view_categories(view_name: str = "", ctx: Context = None) -> str:
        """List model, annotation and analytical categories with their hidden
        state in a view (Visibility/Graphics Overrides). Defaults to the
        active view. locked_by_template says which groups the view template owns.
        """
        data = {"view_name": view_name} if view_name else {}
        response = await revit_post("/view_categories/", data, ctx)
        return _as_json(response)

    @mcp.tool()
    async def set_category_visibility(
        category_ids: List[int], visible: bool = True, view_name: str = "", ctx: Context = None
    ) -> str:
        """Show or hide model/annotation categories in one view, like ticking
        them in Visibility/Graphics.

        Args:
            category_ids: Category ids from get_view_categories (e.g. -2000011 for Walls).
            visible: True to show, False to hide.
            view_name: The view to change; defaults to the active view.
        """
        data = {"category_ids": category_ids, "visible": visible}
        if view_name:
            data["view_name"] = view_name
        response = await revit_post("/view_categories/visibility/", data, ctx)
        return _as_json(response)

