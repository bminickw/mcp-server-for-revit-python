# -*- coding: UTF-8 -*-
"""
Elements Module for Revit MCP
Selection, element inspection and instance parameter editing.

These routes power the phone app's element browser as well as the
element tools exposed to the LLM through the MCP server.
"""

from pyrevit import routes, revit, DB
import json
import logging
from System.Collections.Generic import List

from utils import normalize_string, get_element_name, element_id_value

logger = logging.getLogger(__name__)

# Per-element result rows kept in a bulk set_parameter response.
MAX_RESULT_ROWS = 500


def _parse_body(request):
    """Return the JSON body of a request as a dict (empty dict if none)."""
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


def _to_element_ids(raw_ids):
    """Convert a list of ints/strings to a .NET List[ElementId]."""
    ids = List[DB.ElementId]()
    for raw in raw_ids or []:
        try:
            ids.Add(DB.ElementId(int(raw)))
        except Exception:
            continue
    return ids


def _element_summary(doc, elem):
    """Compact, JSON-safe description of an element."""
    info = {
        "element_id": element_id_value(elem.Id),
        "name": normalize_string(get_element_name(elem)),
        "category": None,
        "type_name": None,
        "level": None,
    }
    try:
        if elem.Category:
            info["category"] = normalize_string(elem.Category.Name)
    except Exception:
        pass
    try:
        type_id = elem.GetTypeId()
        if type_id and type_id != DB.ElementId.InvalidElementId:
            elem_type = doc.GetElement(type_id)
            if elem_type:
                info["type_name"] = normalize_string(get_element_name(elem_type))
    except Exception:
        pass
    try:
        level_id = getattr(elem, "LevelId", None)
        if level_id and level_id != DB.ElementId.InvalidElementId:
            level = doc.GetElement(level_id)
            if level:
                info["level"] = normalize_string(get_element_name(level))
    except Exception:
        pass
    return info


def _parameter_value(param):
    """Read a parameter value in the most human-friendly form available."""
    try:
        if not param.HasValue:
            return None
        storage = param.StorageType
        if storage == DB.StorageType.String:
            return normalize_string(param.AsString())
        if storage == DB.StorageType.Integer:
            value_string = param.AsValueString()
            if value_string:
                return normalize_string(value_string)
            return param.AsInteger()
        if storage == DB.StorageType.Double:
            value_string = param.AsValueString()
            if value_string:
                return normalize_string(value_string)
            return round(param.AsDouble(), 4)
        if storage == DB.StorageType.ElementId:
            eid = param.AsElementId()
            value_string = param.AsValueString()
            if value_string:
                return normalize_string(value_string)
            if eid is None or eid == DB.ElementId.InvalidElementId:
                return None
            return element_id_value(eid)
    except Exception:
        pass
    return None


def _parameter_info(param):
    """Describe one parameter (name, value, storage type, read-only flag)."""
    try:
        name = normalize_string(param.Definition.Name)
    except Exception:
        name = "Unknown"
    try:
        storage = str(param.StorageType).split(".")[-1]
    except Exception:
        storage = "Unknown"
    try:
        read_only = bool(param.IsReadOnly)
    except Exception:
        read_only = True
    return {
        "name": name,
        "value": _parameter_value(param),
        "storage_type": storage,
        "is_read_only": read_only,
    }


def _set_parameter_value(param, value):
    """Set a parameter from a JSON value, honouring its storage type."""
    storage = param.StorageType
    if storage == DB.StorageType.String:
        return param.Set(u"{}".format(value) if value is not None else u"")
    if storage == DB.StorageType.Integer:
        if isinstance(value, bool):
            return param.Set(1 if value else 0)
        try:
            return param.Set(int(value))
        except (TypeError, ValueError):
            # Yes/No and enumerated parameters accept their display text
            return param.SetValueString(u"{}".format(value))
    if storage == DB.StorageType.Double:
        # SetValueString understands project units ("10' 6\"", "3200 mm")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if param.SetValueString(u"{}".format(value)):
                return True
            return param.Set(float(value))
        if param.SetValueString(u"{}".format(value)):
            return True
        return param.Set(float(value))
    if storage == DB.StorageType.ElementId:
        try:
            return param.Set(DB.ElementId(int(value)))
        except (TypeError, ValueError):
            # e.g. a level or phase given by name
            return param.SetValueString(u"{}".format(value))
    raise ValueError("Unsupported storage type: {}".format(storage))


def register_element_routes(api):
    """Register selection and element editing routes with the API."""

    def _selection_response(doc, uidoc, limit=5000, search=u"", category_filter=None):
        """Summaries of the selected elements, bounded so a 100k selection
        does not stall Revit while every element is described."""
        selected_ids = list(uidoc.Selection.GetElementIds())
        elements = []
        category_counts = {}
        matched = 0
        for eid in selected_ids:
            try:
                elem = doc.GetElement(eid)
                if not elem:
                    continue
                cat_name = "Unknown"
                try:
                    if elem.Category:
                        cat_name = normalize_string(elem.Category.Name)
                except Exception:
                    pass
                category_counts[cat_name] = category_counts.get(cat_name, 0) + 1
                if category_filter and cat_name != category_filter:
                    continue
                if search:
                    haystack = u"{} {} {}".format(
                        normalize_string(get_element_name(elem)), cat_name, element_id_value(eid)
                    ).lower()
                    if search not in haystack:
                        continue
                matched += 1
                if len(elements) < limit:
                    elements.append(_element_summary(doc, elem))
            except Exception as e:
                logger.warning("Could not read selected element: {}".format(e))
        truncated = matched > len(elements)
        data = {
            "status": "success",
            "count": len(selected_ids),
            "matched_elements": matched,
            "returned_elements": len(elements),
            "limit": limit,
            "truncated": truncated,
            "elements": elements,
            "category_counts": category_counts,
        }
        if truncated:
            data["message"] = "Showing {} of {} selected elements. Narrow with search/category or raise limit.".format(
                len(elements), matched
            )
        return data

    @api.route("/selected_elements/", methods=["GET"])
    def get_selected_elements(doc, uidoc):
        """Return the elements currently selected in the Revit UI (first 5000)."""
        try:
            if not doc or not uidoc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            return routes.make_response(data=_selection_response(doc, uidoc))
        except Exception as e:
            logger.error("Get selected elements failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/selected_elements/", methods=["POST"])
    def query_selected_elements(doc, uidoc, request):
        """Selected elements with paging/filtering.

        Payload: {"limit": 800, "search": "desk", "category": "Furniture"}
        """
        try:
            if not doc or not uidoc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            try:
                limit = max(1, int(data.get("limit", 5000)))
            except (TypeError, ValueError):
                limit = 5000
            search = u"{}".format(data.get("search") or u"").strip().lower()
            return routes.make_response(
                data=_selection_response(doc, uidoc, limit, search, data.get("category") or None)
            )
        except Exception as e:
            logger.error("Query selected elements failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/select_elements/", methods=["POST"])
    def select_elements(doc, uidoc, request):
        """Select (and optionally zoom to) elements in the Revit UI.

        Payload: {"element_ids": [123, 456], "show": true}
        """
        try:
            if not doc or not uidoc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            ids = _to_element_ids(data.get("element_ids", []))
            uidoc.Selection.SetElementIds(ids)
            if data.get("show", False) and ids.Count > 0:
                try:
                    uidoc.ShowElements(ids)
                except Exception as e:
                    logger.warning("ShowElements failed: {}".format(e))
            return routes.make_response(
                data={
                    "status": "success",
                    "message": "Selected {} element(s)".format(ids.Count),
                    "selected_count": ids.Count,
                }
            )
        except Exception as e:
            logger.error("Select elements failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/element_info/<element_id>", methods=["GET"])
    def get_element_info(doc, element_id):
        """Return an element's summary plus all instance parameters."""
        try:
            if not doc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            try:
                elem = doc.GetElement(DB.ElementId(int(element_id)))
            except Exception:
                elem = None
            if not elem:
                return routes.make_response(
                    data={"error": "Element {} not found".format(element_id)},
                    status=404,
                )

            info = _element_summary(doc, elem)
            parameters = []
            for param in elem.Parameters:
                try:
                    parameters.append(_parameter_info(param))
                except Exception:
                    continue
            parameters.sort(key=lambda p: p["name"].lower())

            type_parameters = []
            try:
                type_id = elem.GetTypeId()
                if type_id and type_id != DB.ElementId.InvalidElementId:
                    elem_type = doc.GetElement(type_id)
                    if elem_type:
                        for param in elem_type.Parameters:
                            try:
                                type_parameters.append(_parameter_info(param))
                            except Exception:
                                continue
                        type_parameters.sort(key=lambda p: p["name"].lower())
            except Exception:
                pass

            try:
                bbox = elem.get_BoundingBox(None)
                if bbox:
                    info["bounding_box"] = {
                        "min": [round(bbox.Min.X, 3), round(bbox.Min.Y, 3), round(bbox.Min.Z, 3)],
                        "max": [round(bbox.Max.X, 3), round(bbox.Max.Y, 3), round(bbox.Max.Z, 3)],
                    }
            except Exception:
                pass

            info["parameters"] = parameters
            info["type_parameters"] = type_parameters
            info["status"] = "success"
            return routes.make_response(data=info)
        except Exception as e:
            logger.error("Get element info failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/set_parameter/", methods=["POST"])
    def set_parameter(doc, request):
        """Set an instance parameter on one or more elements.

        Payload: {"element_ids": [123], "parameter_name": "Comments", "value": "Checked"}
        """
        try:
            if not doc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            raw_ids = data.get("element_ids") or []
            if "element_id" in data and not raw_ids:
                raw_ids = [data["element_id"]]
            parameter_name = data.get("parameter_name")
            if not raw_ids or not parameter_name:
                return routes.make_response(
                    data={"error": "element_ids and parameter_name are required"},
                    status=400,
                )
            value = data.get("value")

            results = []
            t = DB.Transaction(doc, "Set '{}' via MCP".format(parameter_name))
            t.Start()
            try:
                for raw in raw_ids:
                    entry = {"element_id": raw, "success": False}
                    try:
                        elem = doc.GetElement(DB.ElementId(int(raw)))
                        if not elem:
                            entry["error"] = "Element not found"
                        else:
                            param = elem.LookupParameter(parameter_name)
                            if not param:
                                entry["error"] = "Parameter '{}' not found".format(
                                    parameter_name
                                )
                            elif param.IsReadOnly:
                                entry["error"] = "Parameter is read-only"
                            else:
                                ok = _set_parameter_value(param, value)
                                entry["success"] = bool(ok)
                                if not ok:
                                    entry["error"] = "Revit rejected the value"
                                else:
                                    entry["new_value"] = _parameter_value(param)
                    except Exception as elem_error:
                        entry["error"] = str(elem_error)
                    results.append(entry)
                t.Commit()
            except Exception as tx_error:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise tx_error

            succeeded = sum(1 for r in results if r["success"])
            payload = {
                "status": "success" if succeeded else "error",
                "message": "Updated '{}' on {} of {} element(s)".format(
                    parameter_name, succeeded, len(results)
                ),
                "parameter_name": parameter_name,
                "succeeded": succeeded,
                "failed": len(results) - succeeded,
                "results": results,
            }
            if len(results) > MAX_RESULT_ROWS:
                # A bulk edit of thousands of elements: report the failures,
                # not a row per success.
                failures = [r for r in results if not r["success"]]
                payload["results"] = failures[:MAX_RESULT_ROWS]
                payload["results_truncated"] = True
            return routes.make_response(data=payload, status=200 if succeeded else 400)
        except Exception as e:
            logger.error("Set parameter failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/delete_elements/", methods=["POST"])
    def delete_elements(doc, request):
        """Delete elements by id. Payload: {"element_ids": [123, 456]}"""
        try:
            if not doc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            data = _parse_body(request)
            ids = _to_element_ids(data.get("element_ids", []))
            if ids.Count == 0:
                return routes.make_response(
                    data={"error": "element_ids is required"}, status=400
                )
            t = DB.Transaction(doc, "Delete elements via MCP")
            t.Start()
            try:
                deleted = doc.Delete(ids)
                t.Commit()
            except Exception as tx_error:
                if t.HasStarted() and not t.HasEnded():
                    t.RollBack()
                raise tx_error
            deleted_count = deleted.Count if deleted is not None else 0
            return routes.make_response(
                data={
                    "status": "success",
                    "message": "Deleted {} element(s) (including dependents)".format(
                        deleted_count
                    ),
                    "deleted_count": deleted_count,
                }
            )
        except Exception as e:
            logger.error("Delete elements failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)

    logger.info("Element routes registered successfully")
