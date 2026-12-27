# -*- coding: UTF-8 -*-
"""
Visibility Module for Revit MCP
Worksets (open/close, active, per-view visibility), view filters
(enable, show/hide, add, remove) and Revit links (load/unload, show/hide
per view) for the phone app and the MCP tools.
"""

from pyrevit import routes, revit, DB
import json
import logging
from System.Collections.Generic import HashSet

from utils import normalize_string, get_element_name, element_id_value

logger = logging.getLogger(__name__)


def _parse_body(request):
    if not request or not request.data:
        return {}
    try:
        data = (
            json.loads(request.data)
            if isinstance(request.data, str)
            else request.data
        )
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _resolve_view(doc, uidoc, data):
    """The view a request is about: view_id, then view_name, else the active view."""
    view_id = data.get("view_id")
    if view_id is not None:
        try:
            candidate = doc.GetElement(DB.ElementId(int(view_id)))
            if isinstance(candidate, DB.View):
                return candidate
        except Exception:
            pass
        return None
    view_name = data.get("view_name")
    if view_name:
        for view in DB.FilteredElementCollector(doc).OfClass(DB.View).ToElements():
            try:
                if view.IsTemplate:
                    continue
                if normalize_string(get_element_name(view)) == view_name:
                    return view
            except Exception:
                continue
        return None
    return uidoc.ActiveView if uidoc else None


def _template_controls(doc, view, built_in_param):
    """True when the view's template owns this setting, so the view cannot change it."""
    try:
        template_id = view.ViewTemplateId
        if not template_id or template_id == DB.ElementId.InvalidElementId:
            return False
        template = doc.GetElement(template_id)
        if not template:
            return False
        wanted = element_id_value(DB.ElementId(built_in_param))
        for pid in template.GetNonControlledTemplateParameterIds():
            if element_id_value(pid) == wanted:
                return False
        return True
    except Exception:
        return False


def _workset_id_value(workset_id):
    """Integer value of a WorksetId on any Revit version."""
    try:
        return int(workset_id.IntegerValue)
    except AttributeError:
        return int(workset_id.Value)


def _workset_id_set(raw_ids):
    ids = HashSet[DB.WorksetId]()
    for raw in raw_ids or []:
        try:
            ids.Add(DB.WorksetId(int(raw)))
        except Exception:
            continue
    return ids


def _workset_visibility_name(view, workset_id):
    try:
        setting = view.GetWorksetVisibility(workset_id)
        if setting == DB.WorksetVisibility.Visible:
            return "visible"
        if setting == DB.WorksetVisibility.Hidden:
            return "hidden"
        return "default"
    except Exception:
        return None


def _color_hex(color):
    try:
        if color and color.IsValid:
            return "#{:02X}{:02X}{:02X}".format(color.Red, color.Green, color.Blue)
    except Exception:
        pass
    return None


def _filter_row(doc, view, filter_id):
    elem = doc.GetElement(filter_id)
    row = {
        "filter_id": element_id_value(filter_id),
        "name": normalize_string(get_element_name(elem)) if elem else "Filter {}".format(element_id_value(filter_id)),
        "enabled": True,
        "visible": True,
        "kind": "selection" if isinstance(elem, DB.SelectionFilterElement) else "rule",
    }
    try:
        row["enabled"] = bool(view.GetIsFilterEnabled(filter_id))
    except Exception:
        pass  # Revit 2018 and older have no enabled flag
    try:
        row["visible"] = bool(view.GetFilterVisibility(filter_id))
    except Exception:
        pass
    try:
        overrides = view.GetFilterOverrides(filter_id)
        row["halftone"] = bool(overrides.Halftone)
        row["transparency"] = int(overrides.Transparency)
        row["line_color"] = _color_hex(overrides.ProjectionLineColor)
        row["fill_color"] = _color_hex(overrides.SurfaceForegroundPatternColor)
    except Exception:
        pass
    return row


def _filters_response(doc, view):
    applied = []
    supported = True
    try:
        filter_ids = list(view.GetFilters())
    except Exception:
        filter_ids, supported = [], False  # schedules, legends and the like have no filters
    for fid in filter_ids:
        try:
            applied.append(_filter_row(doc, view, fid))
        except Exception as e:
            logger.warning("Could not describe filter {}: {}".format(fid, e))
    applied.sort(key=lambda f: f["name"].lower())
    applied_ids = set(f["filter_id"] for f in applied)
    available = []
    for elem in DB.FilteredElementCollector(doc).OfClass(DB.FilterElement).ToElements():
        try:
            fid = element_id_value(elem.Id)
            if fid in applied_ids:
                continue
            available.append({
                "filter_id": fid,
                "name": normalize_string(get_element_name(elem)),
                "kind": "selection" if isinstance(elem, DB.SelectionFilterElement) else "rule",
            })
        except Exception:
            continue
    available.sort(key=lambda f: f["name"].lower())
    allowed = supported
    try:
        allowed = supported and bool(view.AreGraphicsOverridesAllowed())
    except Exception:
        pass
    return {
        "status": "success",
        "view_name": normalize_string(get_element_name(view)),
        "view_id": element_id_value(view.Id),
        "filters": applied,
        "available_filters": available,
        "locked_by_template": _template_controls(doc, view, DB.BuiltInParameter.VIS_GRAPHICS_FILTERS),
        "overrides_allowed": allowed,
    }


def _worksets_response(doc, uidoc, view):
    if not doc.IsWorkshared:
        return {
            "status": "success",
            "workshared": False,
            "worksets": [],
            "message": "This model is not workshared, so it has no user worksets.",
        }
    active_id = None
    try:
        active_id = _workset_id_value(doc.GetWorksetTable().GetActiveWorksetId())
    except Exception:
        pass
    rows = []
    collector = DB.FilteredWorksetCollector(doc).OfKind(DB.WorksetKind.UserWorkset)
    for ws in collector:
        try:
            wid = _workset_id_value(ws.Id)
            row = {
                "workset_id": wid,
                "name": normalize_string(ws.Name),
                "is_open": bool(ws.IsOpen),
                "is_editable": bool(ws.IsEditable),
                "owner": normalize_string(ws.Owner) if ws.Owner else None,
                "is_active": wid == active_id,
                "visible_by_default": bool(ws.IsVisibleByDefault),
            }
            if view is not None:
                row["view_visibility"] = _workset_visibility_name(view, ws.Id)
                try:
                    row["visible_in_view"] = bool(view.IsWorksetVisible(ws.Id))
                except Exception:
                    row["visible_in_view"] = None
            rows.append(row)
        except Exception as e:
            logger.warning("Could not describe workset: {}".format(e))
    rows.sort(key=lambda r: r["name"].lower())
    data = {"status": "success", "workshared": True, "worksets": rows, "count": len(rows)}
    if view is not None:
        data["view_name"] = normalize_string(get_element_name(view))
        data["view_id"] = element_id_value(view.Id)
        data["locked_by_template"] = _template_controls(doc, view, DB.BuiltInParameter.VIS_GRAPHICS_WORKSETS)
    return data


def _open_or_close(doc, ids, open_them):
    """Open/close worksets. Needs Revit 2022 or newer; no transaction may be open."""
    utils = DB.WorksharingUtils
    method = getattr(utils, "OpenWorksets" if open_them else "CloseWorksets", None)
    if method is None:
        # Older builds expose these on the document (if at all)
        method = getattr(doc, "OpenWorksets" if open_them else "CloseWorksets", None)
        if method is None:
            raise Exception(
                "Opening and closing worksets from the API needs Revit 2022 or newer. "
                "Use Collaborate > Worksets in Revit instead."
            )
        return method(ids)
    return method(doc, ids)


def _link_rows(doc, view):
    """Revit links: load state model-wide and visibility in the given view."""
    rows = []
    types = {}
    for link_type in DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkType).ToElements():
        types[element_id_value(link_type.Id)] = link_type
    for inst in DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance).ToElements():
        try:
            type_id = element_id_value(inst.GetTypeId())
            link_type = types.get(type_id) or doc.GetElement(inst.GetTypeId())
            loaded = False
            status = "unknown"
            try:
                link_status = link_type.GetLinkedFileStatus()
                status = str(link_status).split(".")[-1]
                loaded = link_status == DB.LinkedFileStatus.Loaded
            except Exception:
                pass
            nested = False
            try:
                nested = bool(link_type.IsNestedLink)
            except Exception:
                pass
            row = {
                "link_id": element_id_value(inst.Id),
                "type_id": type_id,
                "name": normalize_string(get_element_name(link_type)) if link_type else normalize_string(get_element_name(inst)),
                "instance_name": normalize_string(get_element_name(inst)),
                "loaded": loaded,
                "status": status,
                "nested": nested,
            }
            try:
                row["path"] = normalize_string(
                    DB.ModelPathUtils.ConvertModelPathToUserVisiblePath(
                        link_type.GetExternalFileReference().GetAbsolutePath()
                    )
                )
            except Exception:
                row["path"] = None
            if view is not None:
                try:
                    row["hidden_in_view"] = bool(inst.IsHidden(view))
                except Exception:
                    row["hidden_in_view"] = None
                try:
                    # An unloaded link draws nothing, whatever the view says.
                    row["visible_in_view"] = bool(loaded) and not inst.IsHidden(view) and not view.GetCategoryHidden(
                        DB.ElementId(DB.BuiltInCategory.OST_RvtLinks)
                    )
                except Exception:
                    row["visible_in_view"] = None
            rows.append(row)
        except Exception as e:
            logger.warning("Could not describe link: {}".format(e))
    rows.sort(key=lambda r: r["name"].lower())
    return rows


def _links_response(doc, view):
    data = {"status": "success", "links": _link_rows(doc, view), }
    data["count"] = len(data["links"])
    if view is not None:
        data["view_name"] = normalize_string(get_element_name(view))
        data["view_id"] = element_id_value(view.Id)
        try:
            data["links_category_hidden"] = bool(
                view.GetCategoryHidden(DB.ElementId(DB.BuiltInCategory.OST_RvtLinks))
            )
        except Exception:
            data["links_category_hidden"] = None
        data["locked_by_template"] = _template_controls(doc, view, DB.BuiltInParameter.VIS_GRAPHICS_RVT_LINKS)
    return data


def _element_id_list(raw_ids):
    from System.Collections.Generic import List as NetList
    ids = NetList[DB.ElementId]()
    for raw in raw_ids or []:
        try:
            ids.Add(DB.ElementId(int(raw)))
        except Exception:
            continue
    return ids


def _category_kind(cat):
    try:
        kind = cat.CategoryType
        if kind == DB.CategoryType.Model:
            return "model"
        if kind == DB.CategoryType.Annotation:
            return "annotation"
        if kind == DB.CategoryType.AnalyticalModel:
            return "analytical"
    except Exception:
        pass
    return None


def _categories_response(doc, view):
    """Top-level model/annotation/analytical categories and whether each is hidden in the view."""
    groups = {"model": [], "annotation": [], "analytical": []}
    for cat in doc.Settings.Categories:
        try:
            kind = _category_kind(cat)
            if kind is None:
                continue
            try:
                if not cat.IsVisibleInUI:
                    continue
            except Exception:
                pass
            try:
                if not view.CanCategoryBeHidden(cat.Id):
                    continue
            except Exception:
                continue
            row = {
                "category_id": element_id_value(cat.Id),
                "name": normalize_string(cat.Name),
                "hidden": bool(view.GetCategoryHidden(cat.Id)),
                "kind": kind,
            }
            try:
                row["subcategories"] = cat.SubCategories.Size
            except Exception:
                pass
            groups[kind].append(row)
        except Exception as e:
            logger.warning("Could not describe category: {}".format(e))
    for rows in groups.values():
        rows.sort(key=lambda r: r["name"].lower())
    return {
        "status": "success",
        "view_name": normalize_string(get_element_name(view)),
        "view_id": element_id_value(view.Id),
        "model": groups["model"],
        "annotation": groups["annotation"],
        "analytical": groups["analytical"],
        "locked_by_template": {
            "model": _template_controls(doc, view, DB.BuiltInParameter.VIS_GRAPHICS_MODEL),
            "annotation": _template_controls(doc, view, DB.BuiltInParameter.VIS_GRAPHICS_ANNOTATION),
            "analytical": _template_controls(doc, view, DB.BuiltInParameter.VIS_GRAPHICS_ANALYTICAL_MODEL),
        },
    }


def register_visibility_routes(api):
    """Register workset, view-filter and Revit-link routes with the API."""

    # ---- worksets ------------------------------------------------------------

    def worksets_handler(doc, uidoc, request=None):
        try:
            if not doc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            view = _resolve_view(doc, uidoc, data)
            if (data.get("view_id") is not None or data.get("view_name")) and view is None:
                return routes.make_response(data={"error": "View not found"}, status=404)
            return routes.make_response(data=_worksets_response(doc, uidoc, view))
        except Exception as e:
            logger.error("List worksets failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/worksets/", methods=["GET"])
    def get_worksets(doc, uidoc):
        """Worksets with open/editable state and visibility in the active view."""
        return worksets_handler(doc, uidoc)

    @api.route("/worksets/", methods=["POST"])
    def query_worksets(doc, uidoc, request):
        """Same as GET, for a given view: {"view_name": "Level 1"} or {"view_id": 123}."""
        return worksets_handler(doc, uidoc, request)

    @api.route("/worksets/open/", methods=["POST"])
    def open_worksets(doc, uidoc, request):
        """Open or close worksets model-wide. Payload: {"workset_ids": [1, 2], "open": true}"""
        try:
            if not doc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            if not doc.IsWorkshared:
                return routes.make_response(
                    data={"error": "This model is not workshared"}, status=400
                )
            data = _parse_body(request)
            ids = _workset_id_set(data.get("workset_ids") or [data.get("workset_id")])
            if ids.Count == 0:
                return routes.make_response(
                    data={"error": "workset_ids is required"}, status=400
                )
            open_them = bool(data.get("open", True))
            if not open_them:
                try:
                    table = doc.GetWorksetTable()
                    active = table.GetActiveWorksetId()
                    if ids.Contains(active):
                        return routes.make_response(
                            data={"error": "The active workset '{}' cannot be closed. Make another workset active first.".format(
                                normalize_string(table.GetWorkset(active).Name))},
                            status=400,
                        )
                except Exception:
                    pass
            if doc.IsModifiable:
                return routes.make_response(
                    data={"error": "Finish the current edit in Revit first: worksets cannot be opened or closed inside a transaction"},
                    status=409,
                )
            _open_or_close(doc, ids, open_them)
            verb = "Opened" if open_them else "Closed"
            try:
                uidoc.RefreshActiveView()
            except Exception:
                pass
            return routes.make_response(
                data={
                    "status": "success",
                    "message": "{} {} workset(s)".format(verb, ids.Count),
                    "open": open_them,
                    "worksets": _worksets_response(doc, uidoc, uidoc.ActiveView if uidoc else None)["worksets"],
                }
            )
        except Exception as e:
            logger.error("Open/close worksets failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/worksets/visibility/", methods=["POST"])
    def set_workset_visibility(doc, uidoc, request):
        """Show/hide worksets in a view.

        Payload: {"workset_ids": [1], "visibility": "visible"|"hidden"|"default",
                  "view_name": optional, "view_id": optional}
        """
        try:
            if not doc or not uidoc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            view = _resolve_view(doc, uidoc, data)
            if view is None:
                return routes.make_response(data={"error": "View not found"}, status=404)
            ids = _workset_id_set(data.get("workset_ids") or [data.get("workset_id")])
            if ids.Count == 0:
                return routes.make_response(
                    data={"error": "workset_ids is required"}, status=400
                )
            wanted = data.get("visibility")
            if isinstance(wanted, bool):
                wanted = "visible" if wanted else "hidden"
            mapping = {
                "visible": DB.WorksetVisibility.Visible,
                "hidden": DB.WorksetVisibility.Hidden,
                "default": DB.WorksetVisibility.UseGlobalSetting,
            }
            if wanted not in mapping:
                return routes.make_response(
                    data={"error": "visibility must be visible, hidden or default"},
                    status=400,
                )
            if _template_controls(doc, view, DB.BuiltInParameter.VIS_GRAPHICS_WORKSETS):
                return routes.make_response(
                    data={"error": "Workset visibility in '{}' is controlled by its view template. Edit the template or detach it first.".format(
                        normalize_string(get_element_name(view)))},
                    status=409,
                )
            t = DB.Transaction(doc, "Workset visibility via MCP")
            t.Start()
            try:
                for wid in ids:
                    view.SetWorksetVisibility(wid, mapping[wanted])
                t.Commit()
            except Exception as tx_error:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise tx_error
            return routes.make_response(
                data={
                    "status": "success",
                    "message": "Set {} workset(s) to {} in '{}'".format(
                        ids.Count, wanted, normalize_string(get_element_name(view))
                    ),
                    "visibility": wanted,
                    "worksets": _worksets_response(doc, uidoc, view)["worksets"],
                }
            )
        except Exception as e:
            logger.error("Set workset visibility failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/worksets/active/", methods=["POST"])
    def set_active_workset(doc, uidoc, request):
        """Make a workset the active one. Payload: {"workset_id": 1}"""
        try:
            if not doc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            try:
                wid = DB.WorksetId(int(data.get("workset_id")))
            except Exception:
                return routes.make_response(
                    data={"error": "workset_id is required"}, status=400
                )
            table = doc.GetWorksetTable()
            ws = table.GetWorkset(wid)
            if ws is None or not ws.IsOpen:
                return routes.make_response(
                    data={"error": "Only an open workset can be made active"}, status=400
                )
            try:
                table.SetActiveWorksetId(wid)
            except Exception:
                t = DB.Transaction(doc, "Active workset via MCP")
                t.Start()
                try:
                    table.SetActiveWorksetId(wid)
                    t.Commit()
                except Exception as tx_error:
                    if t.HasStarted() and not t.HasEnded():
                        t.RollBack()
                    raise tx_error
            return routes.make_response(
                data={
                    "status": "success",
                    "message": "Active workset is now '{}'".format(normalize_string(ws.Name)),
                    "workset_id": _workset_id_value(wid),
                }
            )
        except Exception as e:
            logger.error("Set active workset failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    # ---- view filters ------------------------------------------------------

    def filters_handler(doc, uidoc, request=None):
        try:
            if not doc or not uidoc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            view = _resolve_view(doc, uidoc, data)
            if view is None:
                return routes.make_response(data={"error": "View not found"}, status=404)
            return routes.make_response(data=_filters_response(doc, view))
        except Exception as e:
            logger.error("List view filters failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/view_filters/", methods=["GET"])
    def get_view_filters(doc, uidoc):
        """Filters applied to the active view, plus the ones that could be added."""
        return filters_handler(doc, uidoc)

    @api.route("/view_filters/", methods=["POST"])
    def query_view_filters(doc, uidoc, request):
        """Same as GET for a given view: {"view_name": ...} or {"view_id": ...}."""
        return filters_handler(doc, uidoc, request)

    def _filter_mutation(doc, uidoc, request, action):
        if not doc or not uidoc:
            return routes.make_response(
                data={"error": "No active Revit document"}, status=503
            )
        data = _parse_body(request)
        view = _resolve_view(doc, uidoc, data)
        if view is None:
            return routes.make_response(data={"error": "View not found"}, status=404)
        try:
            fid = DB.ElementId(int(data.get("filter_id")))
        except Exception:
            return routes.make_response(data={"error": "filter_id is required"}, status=400)
        filter_elem = doc.GetElement(fid)
        if not isinstance(filter_elem, DB.FilterElement):
            return routes.make_response(data={"error": "Filter not found"}, status=404)
        view_name = normalize_string(get_element_name(view))
        try:
            if not view.AreGraphicsOverridesAllowed():
                return routes.make_response(
                    data={"error": "'{}' does not support view filters".format(view_name)}, status=409
                )
        except Exception:
            pass
        if _template_controls(doc, view, DB.BuiltInParameter.VIS_GRAPHICS_FILTERS):
            return routes.make_response(
                data={"error": "Filters in '{}' are controlled by its view template. Edit the template or detach it first.".format(view_name)},
                status=409,
            )
        t = DB.Transaction(doc, "View filters via MCP")
        t.Start()
        try:
            message = action(view, fid, data)
            t.Commit()
        except Exception as tx_error:
            if t.HasStarted() and not t.HasEnded():
                t.RollBack()
            raise tx_error
        result = _filters_response(doc, view)
        result["message"] = message
        return routes.make_response(data=result)

    @api.route("/view_filters/set/", methods=["POST"])
    def set_view_filter(doc, uidoc, request):
        """Enable/disable or show/hide a filter in a view.

        Payload: {"filter_id": 123, "enabled": true, "visible": false, "view_name": optional}
        """
        try:
            def action(view, fid, data):
                if not view.IsFilterApplied(fid):
                    view.AddFilter(fid)
                changes = []
                if "enabled" in data and data["enabled"] is not None:
                    if not hasattr(view, "SetIsFilterEnabled"):
                        raise Exception("Enabling/disabling a filter needs Revit 2021 or newer; use Visible to hide its elements instead")
                    view.SetIsFilterEnabled(fid, bool(data["enabled"]))
                    changes.append("enabled" if data["enabled"] else "disabled")
                if "visible" in data and data["visible"] is not None:
                    view.SetFilterVisibility(fid, bool(data["visible"]))
                    changes.append("visible" if data["visible"] else "hidden")
                return "Filter '{}' {}".format(
                    normalize_string(get_element_name(doc.GetElement(fid))),
                    " and ".join(changes) or "unchanged",
                )
            return _filter_mutation(doc, uidoc, request, action)
        except Exception as e:
            logger.error("Set view filter failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/view_filters/add/", methods=["POST"])
    def add_view_filter(doc, uidoc, request):
        """Apply an existing filter to a view. Payload: {"filter_id": 123, "view_name": optional}"""
        try:
            def action(view, fid, data):
                if not view.IsFilterApplied(fid):
                    view.AddFilter(fid)
                return "Added filter '{}'".format(normalize_string(get_element_name(doc.GetElement(fid))))
            return _filter_mutation(doc, uidoc, request, action)
        except Exception as e:
            logger.error("Add view filter failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/view_filters/remove/", methods=["POST"])
    def remove_view_filter(doc, uidoc, request):
        """Remove a filter from a view (the filter itself is kept). Payload: {"filter_id": 123}"""
        try:
            def action(view, fid, data):
                if view.IsFilterApplied(fid):
                    view.RemoveFilter(fid)
                return "Removed filter '{}'".format(normalize_string(get_element_name(doc.GetElement(fid))))
            return _filter_mutation(doc, uidoc, request, action)
        except Exception as e:
            logger.error("Remove view filter failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    # ---- Revit links -----------------------------------------------------

    def links_handler(doc, uidoc, request=None):
        try:
            if not doc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            view = _resolve_view(doc, uidoc, data)
            if (data.get("view_id") is not None or data.get("view_name")) and view is None:
                return routes.make_response(data={"error": "View not found"}, status=404)
            return routes.make_response(data=_links_response(doc, view))
        except Exception as e:
            logger.error("List links failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/links/", methods=["GET"])
    def get_links(doc, uidoc):
        """Revit links with load status and visibility in the active view."""
        return links_handler(doc, uidoc)

    @api.route("/links/", methods=["POST"])
    def query_links(doc, uidoc, request):
        """Same as GET for a given view: {"view_name": ...} or {"view_id": ...}."""
        return links_handler(doc, uidoc, request)

    @api.route("/links/load/", methods=["POST"])
    def load_links(doc, uidoc, request):
        """Load or unload links model-wide. Payload: {"link_ids": [..], "load": true}

        link_ids may be link instance ids or link type ids.
        """
        try:
            if not doc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            raw_ids = [r for r in (data.get("link_ids") or [data.get("link_id")]) if r is not None]
            if not raw_ids:
                return routes.make_response(data={"error": "link_ids is required"}, status=400)
            load = bool(data.get("load", True))
            if doc.IsModifiable:
                return routes.make_response(
                    data={"error": "Finish the current edit in Revit first: links cannot be loaded or unloaded inside a transaction"},
                    status=409,
                )
            done, errors = [], []
            for raw in raw_ids:
                try:
                    elem = doc.GetElement(DB.ElementId(int(raw)))
                    if isinstance(elem, DB.RevitLinkInstance):
                        elem = doc.GetElement(elem.GetTypeId())
                    if not isinstance(elem, DB.RevitLinkType):
                        errors.append({"link_id": raw, "error": "Not a Revit link"})
                        continue
                    name = normalize_string(get_element_name(elem))
                    if load:
                        result = elem.Reload()
                        try:
                            status = str(result.LoadResult).split(".")[-1]
                        except Exception:
                            status = "Loaded"
                        done.append({"link_id": raw, "name": name, "result": status})
                    else:
                        elem.Unload(None)
                        done.append({"link_id": raw, "name": name, "result": "Unloaded"})
                except Exception as e:
                    errors.append({"link_id": raw, "error": str(e)})
            if not done and errors:
                return routes.make_response(
                    data={"error": errors[0]["error"], "errors": errors}, status=400
                )
            try:
                uidoc.RefreshActiveView()
            except Exception:
                pass
            return routes.make_response(
                data={
                    "status": "success",
                    "message": "{} {} link(s)".format("Loaded" if load else "Unloaded", len(done)),
                    "load": load,
                    "results": done,
                    "errors": errors,
                    "links": _link_rows(doc, uidoc.ActiveView if uidoc else None),
                }
            )
        except Exception as e:
            logger.error("Load/unload links failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/links/visibility/", methods=["POST"])
    def set_link_visibility(doc, uidoc, request):
        """Show/hide link instances in a view.

        Payload: {"link_ids": [..], "visible": true, "view_name": optional, "view_id": optional}
        """
        try:
            if not doc or not uidoc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            view = _resolve_view(doc, uidoc, data)
            if view is None:
                return routes.make_response(data={"error": "View not found"}, status=404)
            ids = _element_id_list(data.get("link_ids") or [data.get("link_id")])
            kept = _element_id_list([])
            for eid in ids:
                if isinstance(doc.GetElement(eid), DB.RevitLinkInstance):
                    kept.Add(eid)
            if kept.Count == 0:
                return routes.make_response(
                    data={"error": "link_ids must name Revit link instances"}, status=400
                )
            visible = bool(data.get("visible", True))
            view_name = normalize_string(get_element_name(view))
            if _template_controls(doc, view, DB.BuiltInParameter.VIS_GRAPHICS_RVT_LINKS):
                return routes.make_response(
                    data={"error": "Link visibility in '{}' is controlled by its view template. Edit the template or detach it first.".format(view_name)},
                    status=409,
                )
            t = DB.Transaction(doc, "Link visibility via MCP")
            t.Start()
            try:
                if visible:
                    # Make sure the links category itself is on, then unhide the instances
                    try:
                        cat_id = DB.ElementId(DB.BuiltInCategory.OST_RvtLinks)
                        if view.GetCategoryHidden(cat_id):
                            view.SetCategoryHidden(cat_id, False)
                    except Exception:
                        pass
                    to_unhide = _element_id_list([])
                    for eid in kept:
                        if doc.GetElement(eid).IsHidden(view):
                            to_unhide.Add(eid)
                    if to_unhide.Count:
                        view.UnhideElements(to_unhide)
                else:
                    to_hide = _element_id_list([])
                    for eid in kept:
                        elem = doc.GetElement(eid)
                        if elem.CanBeHidden(view) and not elem.IsHidden(view):
                            to_hide.Add(eid)
                    if to_hide.Count:
                        view.HideElements(to_hide)
                t.Commit()
            except Exception as tx_error:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise tx_error
            return routes.make_response(
                data={
                    "status": "success",
                    "message": "{} {} link(s) in '{}'".format("Showed" if visible else "Hid", kept.Count, view_name),
                    "visible": visible,
                    "links": _link_rows(doc, view),
                }
            )
        except Exception as e:
            logger.error("Set link visibility failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    # ---- categories (Visibility/Graphics) ---------------------------------

    def categories_handler(doc, uidoc, request=None):
        try:
            if not doc or not uidoc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            view = _resolve_view(doc, uidoc, data)
            if view is None:
                return routes.make_response(data={"error": "View not found"}, status=404)
            return routes.make_response(data=_categories_response(doc, view))
        except Exception as e:
            logger.error("List categories failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/view_categories/", methods=["GET"])
    def get_view_categories(doc, uidoc):
        """Model/annotation/analytical categories and their visibility in the active view."""
        return categories_handler(doc, uidoc)

    @api.route("/view_categories/", methods=["POST"])
    def query_view_categories(doc, uidoc, request):
        """Same as GET for a given view: {"view_name": ...} or {"view_id": ...}."""
        return categories_handler(doc, uidoc, request)

    @api.route("/view_categories/visibility/", methods=["POST"])
    def set_category_visibility(doc, uidoc, request):
        """Show/hide categories in a view.

        Payload: {"category_ids": [-2000011], "visible": false, "view_name": optional}
        """
        try:
            if not doc or not uidoc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            view = _resolve_view(doc, uidoc, data)
            if view is None:
                return routes.make_response(data={"error": "View not found"}, status=404)
            ids = _element_id_list(data.get("category_ids") or [data.get("category_id")])
            if ids.Count == 0:
                return routes.make_response(
                    data={"error": "category_ids is required"}, status=400
                )
            if "visible" in data and data["visible"] is not None:
                hidden = not bool(data["visible"])
            else:
                hidden = bool(data.get("hidden", False))
            view_name = normalize_string(get_element_name(view))
            errors = []
            changed = 0
            t = DB.Transaction(doc, "Category visibility via MCP")
            t.Start()
            try:
                for cid in ids:
                    try:
                        cat = DB.Category.GetCategory(doc, cid)
                        kind = _category_kind(cat) if cat else None
                        if cat is None or kind is None:
                            errors.append({"category_id": element_id_value(cid), "error": "Not a model or annotation category"})
                            continue
                        param = {
                            "model": DB.BuiltInParameter.VIS_GRAPHICS_MODEL,
                            "annotation": DB.BuiltInParameter.VIS_GRAPHICS_ANNOTATION,
                            "analytical": DB.BuiltInParameter.VIS_GRAPHICS_ANALYTICAL_MODEL,
                        }[kind]
                        if _template_controls(doc, view, param):
                            errors.append({"category_id": element_id_value(cid), "error": "{} categories in '{}' are controlled by its view template".format(kind.capitalize(), view_name)})
                            continue
                        if not view.CanCategoryBeHidden(cid):
                            errors.append({"category_id": element_id_value(cid), "error": "'{}' cannot be hidden in this view".format(normalize_string(cat.Name))})
                            continue
                        view.SetCategoryHidden(cid, hidden)
                        changed += 1
                    except Exception as cat_error:
                        errors.append({"category_id": element_id_value(cid), "error": str(cat_error)})
                t.Commit()
            except Exception as tx_error:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise tx_error
            if not changed and errors:
                return routes.make_response(
                    data={"error": errors[0]["error"], "errors": errors}, status=409
                )
            result = _categories_response(doc, view)
            result["message"] = "{} {} categor{} in '{}'".format(
                "Hid" if hidden else "Showed", changed, "y" if changed == 1 else "ies", view_name
            )
            result["errors"] = errors
            return routes.make_response(data=result)
        except Exception as e:
            logger.error("Set category visibility failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    logger.info("Visibility routes registered successfully")
