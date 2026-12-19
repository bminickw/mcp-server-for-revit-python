# -*- coding: UTF-8 -*-
"""
Fabrication Module for Revit MCP
Extracts spool / part data from the model for Spatial BIM Fabrication.

Routes:
    GET  /fabrication/parameters/        parameter names seen on fab elements in the active view
    POST /fabrication/extract/           build the ingest payload for a scope
    GET  /fabrication/sheets/            sheets with their placed 3D views (package candidates)

Runs inside Revit under IronPython via pyRevit Routes, so it stays Python-2
compatible.  All mapping logic lives in fab_mapping.py (pure Python).
"""

from pyrevit import routes, revit, DB
import logging
import datetime

from utils import normalize_string, get_element_name, element_id_value
from fab_mapping import build_payload, job_code_from_filename, DEFAULT_MAPPINGS

logger = logging.getLogger(__name__)

FAB_CATEGORIES = [
    DB.BuiltInCategory.OST_FabricationPipework,
    DB.BuiltInCategory.OST_FabricationHangers,
    DB.BuiltInCategory.OST_FabricationDuctwork,
    DB.BuiltInCategory.OST_FabricationContainment,
    DB.BuiltInCategory.OST_PipeCurves,
    DB.BuiltInCategory.OST_PipeFitting,
    DB.BuiltInCategory.OST_PipeAccessory,
    DB.BuiltInCategory.OST_FlexPipeCurves,
    DB.BuiltInCategory.OST_PipeInsulations,
    DB.BuiltInCategory.OST_DuctCurves,
    DB.BuiltInCategory.OST_DuctFitting,
    DB.BuiltInCategory.OST_Sprinklers,
    DB.BuiltInCategory.OST_MechanicalEquipment,
    DB.BuiltInCategory.OST_PlumbingFixtures,
]
SKIP_CATEGORIES = ("Pipe Insulations",)
CUT_CATEGORIES = ("Pipes", "Flex Pipes", "Ducts", "Conduits")


# --------------------------------------------------------------------------- parameter reading

def _param_value(doc, p):
    """Convert a Revit Parameter to a plain Python value (feet stay feet)."""
    try:
        if not p.HasValue:
            return None
        st = p.StorageType
        if st == DB.StorageType.String:
            return normalize_string(p.AsString())
        if st == DB.StorageType.Double:
            return float(p.AsDouble())
        if st == DB.StorageType.Integer:
            # Yes/No and enum-like ints are more useful as their display string
            vs = p.AsValueString()
            if vs and not vs.strip().lstrip("-").isdigit():
                return normalize_string(vs)
            return int(p.AsInteger())
        if st == DB.StorageType.ElementId:
            eid = p.AsElementId()
            if eid is None or element_id_value(eid) < 0:
                vs = p.AsValueString()
                return normalize_string(vs) if vs else None
            el = doc.GetElement(eid)
            return normalize_string(get_element_name(el)) if el is not None else None
    except Exception:
        return None
    return None


def _collect_params(doc, element, raw, overwrite):
    for p in element.Parameters:
        try:
            name = normalize_string(p.Definition.Name)
        except Exception:
            continue
        if not overwrite and name in raw and raw[name] not in (None, u""):
            continue
        val = _param_value(doc, p)
        if val is None and name in raw:
            continue
        raw[name] = val


def _connector_counts(element):
    """(total connectors, connected connectors) for parts, pipes and fittings."""
    try:
        if hasattr(element, "ConnectorManager") and element.ConnectorManager is not None:
            cm = element.ConnectorManager
        elif hasattr(element, "MEPModel") and element.MEPModel is not None:
            cm = element.MEPModel.ConnectorManager
        else:
            return 0, 0
        total = connected = 0
        for c in cm.Connectors:
            total += 1
            try:
                if c.IsConnected:
                    connected += 1
            except Exception:
                pass
        return total, connected
    except Exception:
        return 0, 0


def element_to_raw(doc, element):
    """Flatten one element into {parameter name: value} plus passthrough fields."""
    raw = {}
    try:
        cat_name = normalize_string(element.Category.Name) if element.Category else u""
    except Exception:
        cat_name = u""
    raw["category"] = cat_name
    raw["revit_element_id"] = str(element_id_value(element.Id))
    raw["revit_unique_id"] = normalize_string(element.UniqueId)

    # type parameters first (lowest priority), instance parameters overwrite
    try:
        type_el = doc.GetElement(element.GetTypeId())
        if type_el is not None:
            _collect_params(doc, type_el, raw, overwrite=True)
            raw["type_name"] = normalize_string(get_element_name(type_el))
            try:
                raw["family"] = normalize_string(type_el.FamilyName)
            except Exception:
                pass
    except Exception:
        pass
    _collect_params(doc, element, raw, overwrite=True)

    # Fabrication part API properties exposed as pseudo-parameters
    is_fab = isinstance(element, DB.FabricationPart)
    if is_fab:
        props = {
            "Spool Name": "SpoolName", "Alias": "Alias", "Item Number": "ItemNumber", "Product Code": "ProductCode",
            "Fabrication Service Abbreviation": "ServiceAbbreviation", "Fabrication Service Name": "ServiceName",
            "Size": "Size", "Centerline Length": "CenterlineLength", "Level Offset": "LevelOffset",
        }
        for pname, attr in props.items():
            try:
                val = getattr(element, attr)
            except Exception:
                continue
            if val is None:
                continue
            if isinstance(val, float):
                pass
            else:
                val = normalize_string(val)
            if raw.get(pname) in (None, u""):
                raw[pname] = val
        try:
            raw["Product Entry"] = raw.get("Product Entry") or normalize_string(element.ProductCode)
        except Exception:
            pass
        try:
            raw["family"] = raw.get("family") or normalize_string(get_element_name(element))
        except Exception:
            pass
        try:
            raw["is_cut_item"] = bool(element.IsAStraight())
        except Exception:
            raw["is_cut_item"] = False
    else:
        raw["is_cut_item"] = cat_name in CUT_CATEGORIES
        if cat_name in CUT_CATEGORIES and raw.get("family") in (None, u""):
            raw["family"] = raw.get("type_name")

    # level
    try:
        lvl = doc.GetElement(element.LevelId) if element.LevelId is not None else None
        if lvl is not None and raw.get("Level") in (None, u""):
            raw["Level"] = normalize_string(get_element_name(lvl))
    except Exception:
        pass

    total, connected = _connector_counts(element)
    raw["connector_count"] = total
    raw["joint_count"] = connected
    raw["quantity"] = 1
    return raw


# --------------------------------------------------------------------------- scopes

def _collector_for_view(doc, view):
    return DB.FilteredElementCollector(doc, view.Id)


def _elements_in_scope(doc, uidoc, scope, view_name=None, sheet_number=None):
    """Return (elements, scope_description, views_used)."""
    cat_filter = DB.ElementMulticategoryFilter(DB.List_BuiltInCategory(FAB_CATEGORIES)) \
        if hasattr(DB, "List_BuiltInCategory") else None
    if cat_filter is None:
        from System.Collections.Generic import List
        cats = List[DB.BuiltInCategory](FAB_CATEGORIES)
        cat_filter = DB.ElementMulticategoryFilter(cats)

    def filt(collector):
        return [e for e in collector.WherePasses(cat_filter).WhereElementIsNotElementType().ToElements()
                if e.Category and normalize_string(e.Category.Name) not in SKIP_CATEGORIES]

    if scope == "selection":
        ids = uidoc.Selection.GetElementIds()
        els = [doc.GetElement(i) for i in ids]
        els = [e for e in els if e is not None and e.Category and e.Category.Id is not None]
        bics = set(int(c) for c in FAB_CATEGORIES)
        els = [e for e in els if element_id_value(e.Category.Id) in bics]
        return els, u"selection (%d elements)" % len(els), []

    if scope == "model":
        return filt(DB.FilteredElementCollector(doc)), u"entire model", []

    if scope == "view":
        view = None
        if view_name:
            for v in DB.FilteredElementCollector(doc).OfClass(DB.View).ToElements():
                if not v.IsTemplate and normalize_string(get_element_name(v)) == normalize_string(view_name):
                    view = v
                    break
            if view is None:
                raise ValueError(u"View '%s' not found" % view_name)
        else:
            view = uidoc.ActiveView
        return filt(_collector_for_view(doc, view)), u"view '%s'" % normalize_string(get_element_name(view)), [view]

    if scope == "sheet":
        sheet = None
        for s in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet).ToElements():
            if normalize_string(s.SheetNumber) == normalize_string(sheet_number):
                sheet = s
                break
        if sheet is None:
            raise ValueError(u"Sheet '%s' not found" % sheet_number)
        views = []
        for vid in sheet.GetAllPlacedViews():
            v = doc.GetElement(vid)
            if v is not None and v.ViewType in (DB.ViewType.ThreeD, DB.ViewType.FloorPlan, DB.ViewType.Section,
                                                 DB.ViewType.Elevation, DB.ViewType.CeilingPlan):
                views.append(v)
        seen = set()
        els = []
        for v in views:
            for e in filt(_collector_for_view(doc, v)):
                k = element_id_value(e.Id)
                if k not in seen:
                    seen.add(k)
                    els.append(e)
        return els, u"sheet %s (%d views)" % (normalize_string(sheet.SheetNumber), len(views)), views + [sheet]

    raise ValueError(u"Unknown scope '%s' (use view, sheet, selection or model)" % scope)


def _sheet_info(doc, sheet):
    info = {"sheet_number": normalize_string(sheet.SheetNumber), "sheet_name": normalize_string(sheet.Name)}
    for pname in ("SBIM_Due_Date", "Due Date"):
        p = sheet.LookupParameter(pname)
        if p is not None and p.HasValue:
            v = _param_value(doc, p)
            if v:
                info["due_date"] = (u"%s" % v)[:10]
                break
    return info


# --------------------------------------------------------------------------- routes

def register_fabrication_routes(api):
    """Register fabrication extraction routes with the API"""

    @api.route("/fabrication/parameters/", methods=["GET"])
    def fabrication_parameters(doc, uidoc):
        """List parameter names (and a sample value) on fab elements in the active view,
        so office users can decide what to map in Spatial BIM Fabrication settings."""
        try:
            if not doc:
                return routes.make_response(data={"error": "No active Revit document"}, status=503)
            els, desc, _ = _elements_in_scope(doc, uidoc, "view")
            names = {}
            cats = {}
            for e in els[:400]:
                raw = element_to_raw(doc, e)
                cats[raw["category"]] = cats.get(raw["category"], 0) + 1
                for k, v in raw.items():
                    if k not in names and v not in (None, u""):
                        names[k] = u"%s" % v
            return {
                "status": "success", "scope": desc, "element_count": len(els),
                "categories": cats, "parameters": [{"name": k, "sample": names[k]} for k in sorted(names)],
            }
        except Exception as e:
            logger.error("fabrication_parameters failed: %s", str(e))
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/fabrication/sheets/", methods=["GET"])
    def fabrication_sheets(doc):
        """Sheets that have a 3D view placed: the package candidates."""
        try:
            if not doc:
                return routes.make_response(data={"error": "No active Revit document"}, status=503)
            out = []
            for s in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet).ToElements():
                views = []
                for vid in s.GetAllPlacedViews():
                    v = doc.GetElement(vid)
                    if v is not None and v.ViewType == DB.ViewType.ThreeD:
                        views.append(normalize_string(get_element_name(v)))
                if views:
                    out.append({"sheet_number": normalize_string(s.SheetNumber), "sheet_name": normalize_string(s.Name),
                                "views_3d": views})
            out.sort(key=lambda x: x["sheet_number"])
            return {"status": "success", "count": len(out), "sheets": out}
        except Exception as e:
            return routes.make_response(data={"error": str(e)}, status=500)

    @api.route("/fabrication/extract/", methods=["POST"])
    def fabrication_extract(doc, uidoc, request):
        """
        Build the Spatial BIM Fabrication ingest payload.

        Body: {
          "scope": "view" | "sheet" | "selection" | "model",
          "view_name": "...",          (scope=view, optional; default active view)
          "sheet_number": "L-01_...",  (scope=sheet)
          "package_name": "...",       (optional; defaults to sheet number / view name)
          "mappings": [...],           (optional; from the Fabrication API, else defaults)
          "job_code": "...",           (optional; default parsed from file name)
          "project_name": "...",
          "due_date": "YYYY-MM-DD"
        }
        """
        try:
            if not doc:
                return routes.make_response(data={"error": "No active Revit document"}, status=503)
            data = request.data if isinstance(request.data, dict) else {}
            scope = data.get("scope") or "view"
            mappings = data.get("mappings") or DEFAULT_MAPPINGS

            els, desc, views = _elements_in_scope(doc, uidoc, scope, data.get("view_name"), data.get("sheet_number"))
            raws = []
            for e in els:
                try:
                    raws.append(element_to_raw(doc, e))
                except Exception as ex:
                    logger.warning("Skipping element %s: %s", e.Id, ex)

            sheet = None
            for v in views:
                if isinstance(v, DB.ViewSheet):
                    sheet = v
            package = {}
            if sheet is not None:
                package.update(_sheet_info(doc, sheet))
                package["name"] = package["sheet_number"]
            if data.get("package_name"):
                package["name"] = data["package_name"]
            if not package.get("name"):
                if views:
                    package["name"] = normalize_string(get_element_name(views[0]))
                else:
                    package["name"] = u"%s-%s" % (scope.upper(), datetime.datetime.now().strftime("%Y%m%d-%H%M"))
            if data.get("due_date"):
                package["due_date"] = data["due_date"]
            default_spool = None
            if scope == "view" and views:
                default_spool = normalize_string(get_element_name(views[0]))

            file_name = normalize_string(doc.Title)
            try:
                if doc.PathName:
                    file_name = normalize_string(doc.PathName).split("\\")[-1].split("/")[-1]
            except Exception:
                pass
            job_code = data.get("job_code") or job_code_from_filename(file_name) or u"UNKNOWN"
            project = {"job_code": job_code}
            if data.get("project_name"):
                project["name"] = data["project_name"]
            else:
                try:
                    pinfo = doc.ProjectInformation
                    pn = normalize_string(pinfo.Name)
                    if pn and pn.lower() not in ("unnamed", "project name"):
                        project["name"] = pn
                    jn = normalize_string(pinfo.Number)
                    if jn and jn.lower() not in ("unnamed", "project number"):
                        project["job_number"] = jn
                    cn = normalize_string(pinfo.ClientName)
                    if cn and cn.lower() not in ("unnamed", "owner"):
                        project["customer"] = cn
                except Exception:
                    pass

            source = {"app": "revit", "app_version": normalize_string(doc.Application.VersionNumber),
                      "file_name": file_name, "pushed_at": datetime.datetime.now().isoformat(),
                      "pushed_by": normalize_string(doc.Application.Username)}
            payload, warnings = build_payload(raws, mappings, package=package, project=project,
                                              source=source, default_spool=default_spool)
            spools = payload["packages"][0]["spools"]
            return {
                "status": "success", "scope": desc, "element_count": len(raws),
                "spool_count": len(spools), "item_count": sum(len(s["items"]) for s in spools),
                "warnings": warnings, "payload": payload,
            }
        except ValueError as e:
            return routes.make_response(data={"error": str(e)}, status=404)
        except Exception as e:
            import traceback
            logger.error("fabrication_extract failed: %s", traceback.format_exc())
            return routes.make_response(data={"error": str(e), "traceback": traceback.format_exc()}, status=500)
