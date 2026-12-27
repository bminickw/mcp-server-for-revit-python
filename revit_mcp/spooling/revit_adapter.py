# -*- coding: UTF-8 -*-
"""
Revit side of the spooling tool (IronPython 2.7 inside Revit via pyRevit).

Reads MEP Fabrication Parts and field-joint symbols into the plain data
model, runs the engine, and writes the result back: parameters, 3D and
orthographic views, sheets, viewports, tags, dimensions, text-table
schedules, PDF export and a JSON sidecar.

Everything that touches a specific model (tag family present? title
block? reference-plane dimensions allowed?) is wrapped so one failure is
reported in ``warnings`` and the rest of the spool still builds. This file
has NOT yet run against a live model; the first live test should be done
with analyze (dry run) and then generate on a single small spool.
"""
from __future__ import division

import json
import os
import tempfile
import traceback

from pyrevit import DB, revit
from System.Collections.Generic import List

from .compat import text_type

from .engine import analyze
from .geometry import add, cross, dot, normalize, scale as vscale, sub
from .model import ConnectorData, DimRef, FieldJointMark, PartData

try:
    from ..utils import element_id_value, get_element_name, normalize_string
except (ImportError, ValueError):  # pragma: no cover
    from revit_mcp.utils import element_id_value, get_element_name, normalize_string


# ----------------------------------------------------------------------
# small helpers
# ----------------------------------------------------------------------

def _xyz(t):
    return DB.XYZ(float(t[0]), float(t[1]), float(t[2]))


def _tup(xyz):
    return (xyz.X, xyz.Y, xyz.Z)


def _eid(value):
    try:
        return DB.ElementId(System_Int64(value))
    except Exception:
        return DB.ElementId(int(value))


def System_Int64(value):
    import System
    return System.Int64(int(value))


def _param_string(elem, names, builtin=None):
    """First non-empty string from a built-in parameter or parameter names."""
    if builtin is not None:
        try:
            p = elem.get_Parameter(builtin)
            if p is not None:
                v = p.AsString() or p.AsValueString()
                if v:
                    return normalize_string(v)
        except Exception:
            pass
    for name in names:
        try:
            p = elem.LookupParameter(name)
            if p is not None:
                v = p.AsString() or p.AsValueString()
                if v:
                    return normalize_string(v)
        except Exception:
            pass
    return u""


def _param_double(elem, names, builtin=None, default=0.0):
    if builtin is not None:
        try:
            p = elem.get_Parameter(builtin)
            if p is not None and p.StorageType == DB.StorageType.Double:
                return float(p.AsDouble())
        except Exception:
            pass
    for name in names:
        try:
            p = elem.LookupParameter(name)
            if p is not None and p.StorageType == DB.StorageType.Double:
                return float(p.AsDouble())
        except Exception:
            pass
    return default


def _lookup(elem, name):
    if not name:
        return None
    try:
        return elem.LookupParameter(name)
    except Exception:
        return None


def _set_param(elem, name, value, warnings, label=None):
    """Write a parameter if it exists and is writable. Returns True on success."""
    p = _lookup(elem, name)
    if p is None:
        warnings.append("Parameter '{}' not found on element {}".format(name, element_id_value(elem.Id)))
        return False
    if p.IsReadOnly:
        warnings.append("Parameter '{}' is read-only on element {}".format(name, element_id_value(elem.Id)))
        return False
    try:
        st = p.StorageType
        if st == DB.StorageType.String:
            p.Set(text_type(value) if value is not None else u"")
        elif st == DB.StorageType.Integer:
            p.Set(int(value) if value not in (None, "") else 0)
        elif st == DB.StorageType.Double:
            p.Set(float(value) if value not in (None, "") else 0.0)
        else:
            p.Set(text_type(value))
        return True
    except Exception as exc:
        warnings.append("Could not set '{}' on {}: {}".format(name, element_id_value(elem.Id), exc))
        return False


def _category_name(elem):
    try:
        bic = DB.BuiltInCategory(elem.Category.Id.Value if hasattr(elem.Category.Id, "Value") else elem.Category.Id.IntegerValue)
        return str(bic)
    except Exception:
        try:
            return "OST_" + elem.Category.Name.replace(" ", "")
        except Exception:
            return ""


def _bbox(elem, view=None):
    try:
        bb = elem.get_BoundingBox(view)
        if bb is None:
            return None
        return (_tup(bb.Min), _tup(bb.Max))
    except Exception:
        return None


def _fab_config(doc):
    try:
        return DB.FabricationConfiguration.GetFabricationConfiguration(doc)
    except Exception:
        return None


# ----------------------------------------------------------------------
# READ
# ----------------------------------------------------------------------

def _connector_joint_type(conn, fab_cfg):
    """Name of the fabrication connector (e.g. 'Press', 'Solder Cup')."""
    try:
        info = conn.GetFabricationConnectorInfo()
        if info is not None and fab_cfg is not None:
            name = fab_cfg.GetFabricationConnectorName(info.BodyConnectorId)
            if name:
                return normalize_string(name)
    except Exception:
        pass
    try:
        return normalize_string(str(conn.ConnectorType))
    except Exception:
        return u""


def _connector_size(conn, part_size):
    try:
        if conn.Shape == DB.ConnectorProfileType.Round:
            inches = conn.Radius * 2.0 * 12.0
            from .geometry import feet_to_fraction_string
            return feet_to_fraction_string(inches / 12.0)
    except Exception:
        pass
    return part_size


def _connected_ref(conn, owner_id):
    """(other element id, other connector index) for a physical connection."""
    try:
        if not conn.IsConnected:
            return None, None
        for ref in conn.AllRefs:
            try:
                if ref.Owner is None or ref.Owner.Id == owner_id:
                    continue
                if ref.ConnectorType not in (DB.ConnectorType.End, DB.ConnectorType.Physical, DB.ConnectorType.Curve):
                    continue
                return element_id_value(ref.Owner.Id), int(ref.Id)
            except Exception:
                continue
    except Exception:
        pass
    return None, None


def read_part(doc, part, config, fab_cfg=None, workshared=False):
    """FabricationPart -> PartData."""
    eid = element_id_value(part.Id)
    fab_cfg = fab_cfg or _fab_config(doc)
    try:
        is_straight = bool(part.IsAStraight())
    except Exception:
        is_straight = False
    try:
        is_hanger = bool(part.IsAHanger())
    except Exception:
        is_hanger = False

    service_abbrev = u""
    service_name = u""
    try:
        service_name = normalize_string(part.ServiceName)
    except Exception:
        pass
    try:
        if fab_cfg is not None:
            svc = fab_cfg.GetService(part.ServiceId)
            if svc is not None:
                service_abbrev = normalize_string(svc.Abbreviation)
                service_name = service_name or normalize_string(svc.Name)
    except Exception:
        pass
    if not service_abbrev:
        service_abbrev = _param_string(part, ["Fabrication Service Abbreviation"],
                                       getattr(DB.BuiltInParameter, "FABRICATION_SERVICE_ABBREVIATION", None))

    material = u""
    try:
        if fab_cfg is not None:
            material = normalize_string(fab_cfg.GetMaterial(part.Material))
    except Exception:
        pass
    if not material:
        material = _param_string(part, ["Part Material", "Material"],
                                 getattr(DB.BuiltInParameter, "FABRICATION_PART_MATERIAL", None))

    description = _param_string(part, ["Product Name", "Family"],
                                getattr(DB.BuiltInParameter, "FABRICATION_PRODUCT_NAME", None))
    if not description:
        description = normalize_string(get_element_name(part))
    product_code = u""
    try:
        product_code = normalize_string(part.ProductCode)
    except Exception:
        product_code = _param_string(part, ["Product Code"], getattr(DB.BuiltInParameter, "FABRICATION_PRODUCT_CODE", None))
    size = u""
    try:
        size = normalize_string(part.Size)
    except Exception:
        size = _param_string(part, ["Size"])

    length_ft = _param_double(part, ["Length"], getattr(DB.BuiltInParameter, "FABRICATION_PART_LENGTH", None))
    if not length_ft and is_straight:
        try:
            length_ft = float(part.CenterlineLength)
        except Exception:
            length_ft = 0.0

    insulation = u""
    if config.include_insulation:
        try:
            if fab_cfg is not None:
                insulation = normalize_string(fab_cfg.GetInsulationSpecification(part.InsulationSpecification))
        except Exception:
            pass

    level_name = u""
    try:
        lvl = doc.GetElement(part.LevelId)
        if lvl is not None:
            level_name = normalize_string(get_element_name(lvl))
    except Exception:
        pass

    connectors = []
    try:
        for conn in part.ConnectorManager.Connectors:
            try:
                other_id, other_idx = _connected_ref(conn, part.Id)
                connectors.append(ConnectorData(
                    int(conn.Id), _tup(conn.Origin), _tup(conn.CoordinateSystem.BasisZ),
                    size=_connector_size(conn, size),
                    joint_type=_connector_joint_type(conn, fab_cfg),
                    connected_part_id=other_id, connected_index=other_idx,
                    domain=str(conn.Domain)))
            except Exception:
                continue
    except Exception:
        pass
    connectors.sort(key=lambda c: c.index)

    owner = u""
    editable = True
    if workshared:
        try:
            status = DB.WorksharingUtils.GetCheckoutStatus(doc, part.Id)
            if status == DB.CheckoutStatus.OwnedByOtherUser:
                editable = False
                info = DB.WorksharingUtils.GetWorksharingTooltipInfo(doc, part.Id)
                owner = normalize_string(info.Owner)
        except Exception:
            pass

    existing_spool = _param_string(part, [config.sb_params["spool_id"], config.msuite_params["spool"]])
    existing_item = None
    p_item = _lookup(part, config.sb_params["item"])
    if p_item is not None:
        try:
            if p_item.StorageType == DB.StorageType.Integer:
                existing_item = int(p_item.AsInteger()) or None
            else:
                txt = p_item.AsString()
                existing_item = int(txt) if txt and txt.strip().isdigit() else None
        except Exception:
            existing_item = None

    center = None
    try:
        loc = part.Location
        if isinstance(loc, DB.LocationPoint):
            center = _tup(loc.Point)
    except Exception:
        pass

    return PartData(
        eid, category=_category_name(part), is_straight=is_straight, is_hanger=is_hanger,
        service_abbrev=service_abbrev, service_name=service_name, description=description,
        product_code=product_code, size=size, material=material, length_ft=length_ft,
        connectors=connectors, bbox=_bbox(part), level_name=level_name, owner=owner,
        editable=editable, existing_spool_id=existing_spool, existing_item_number=existing_item,
        insulation=insulation, center=center)


def _is_field_joint_family(inst, config):
    try:
        fam = normalize_string(inst.Symbol.Family.Name).lower()
    except Exception:
        return False
    for kw in config.field_joint_family_keywords:
        if kw.lower() in fam:
            return True
    return False


def read_field_marks(doc, config):
    marks = []
    try:
        collector = DB.FilteredElementCollector(doc).OfClass(DB.FamilyInstance).WhereElementIsNotElementType()
        for inst in collector:
            if not _is_field_joint_family(inst, config):
                continue
            point = None
            try:
                loc = inst.Location
                if isinstance(loc, DB.LocationPoint):
                    point = _tup(loc.Point)
            except Exception:
                pass
            if point is None:
                bb = _bbox(inst)
                if bb is None:
                    continue
                point = tuple((bb[0][i] + bb[1][i]) / 2.0 for i in range(3))
            marks.append(FieldJointMark(element_id_value(inst.Id), point,
                                        family_name=normalize_string(inst.Symbol.Family.Name),
                                        type_name=normalize_string(get_element_name(inst.Symbol))))
    except Exception:
        pass
    return marks


def collect_fabrication_parts(doc, scope="selection", element_ids=None, uidoc=None, view=None):
    """Return FabricationPart elements for the requested scope, expanded
    through connectivity so a run is never cut by a selection boundary.
    """
    seeds = []
    if scope == "ids" and element_ids:
        for value in element_ids:
            el = doc.GetElement(_eid(value))
            if el is not None:
                seeds.append(el)
    elif scope == "selection":
        if uidoc is None:
            uidoc = revit.uidoc
        for eid in uidoc.Selection.GetElementIds():
            el = doc.GetElement(eid)
            if el is not None:
                seeds.append(el)
    elif scope == "view":
        view = view or (uidoc.ActiveView if uidoc else revit.active_view)
        seeds = list(DB.FilteredElementCollector(doc, view.Id).OfClass(DB.FabricationPart).WhereElementIsNotElementType())
    else:  # all
        seeds = list(DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart).WhereElementIsNotElementType())

    parts = {}
    queue = [el for el in seeds if isinstance(el, DB.FabricationPart)]
    while queue:
        part = queue.pop()
        pid = element_id_value(part.Id)
        if pid in parts:
            continue
        parts[pid] = part
        try:
            for conn in part.ConnectorManager.Connectors:
                if not conn.IsConnected:
                    continue
                for ref in conn.AllRefs:
                    owner = ref.Owner
                    if owner is None or owner.Id == part.Id:
                        continue
                    if isinstance(owner, DB.FabricationPart) and element_id_value(owner.Id) not in parts:
                        queue.append(owner)
        except Exception:
            continue
    return list(parts.values())


def read_model(doc, config, scope="selection", element_ids=None, uidoc=None):
    fab_cfg = _fab_config(doc)
    workshared = False
    try:
        workshared = bool(doc.IsWorkshared)
    except Exception:
        pass
    elements = collect_fabrication_parts(doc, scope, element_ids, uidoc)
    parts = [read_part(doc, el, config, fab_cfg, workshared) for el in elements]
    marks = read_field_marks(doc, config)
    existing = existing_spool_ids(doc, config)
    return parts, marks, existing


def existing_spool_ids(doc, config):
    """Spool ids already present on sheets (by SB param or sheet number)."""
    ids = set()
    try:
        for sheet in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet):
            sid = _param_string(sheet, [config.sb_params["sheet_spool_id"]])
            if sid:
                ids.add(sid)
    except Exception:
        pass
    return ids


# ----------------------------------------------------------------------
# PARAMETERS
# ----------------------------------------------------------------------

PARAM_BINDINGS = {
    # sb key: (categories, parameter type)
    "spool_id": (["OST_FabricationPipework", "OST_FabricationDuctwork", "OST_Sheets", "OST_Views"], "Text"),
    "item": (["OST_FabricationPipework", "OST_FabricationDuctwork"], "Integer"),
    "joint_a": (["OST_FabricationPipework", "OST_FabricationDuctwork"], "Text"),
    "joint_b": (["OST_FabricationPipework", "OST_FabricationDuctwork"], "Text"),
    "sheet_revision": (["OST_Sheets"], "Integer"),
}


def _spec(kind):
    if kind == "Integer":
        return DB.SpecTypeId.Int.Integer
    return DB.SpecTypeId.String.Text


def ensure_parameters(doc, config, warnings):
    """Create the SB_ shared parameters as instance project parameters.

    Uses a temporary shared parameter file, then restores the user's.
    Existing parameters (any origin) with the same name are left alone.
    """
    app = doc.Application
    needed = []
    for key, (cats, kind) in PARAM_BINDINGS.items():
        name = config.sb_params.get(key)
        if not name:
            continue
        if _project_parameter_exists(doc, name):
            continue
        needed.append((name, cats, kind))
    if not needed:
        return
    original = app.SharedParametersFilename
    tmp = os.path.join(tempfile.gettempdir(), "sb_spooling_shared_params.txt")
    try:
        if not os.path.exists(tmp):
            open(tmp, "w").close()
        app.SharedParametersFilename = tmp
        deffile = app.OpenSharedParameterFile()
        group = deffile.Groups.get_Item(config.shared_parameter_group) or deffile.Groups.Create(config.shared_parameter_group)
        for name, cats, kind in needed:
            definition = group.Definitions.get_Item(name)
            if definition is None:
                opts = DB.ExternalDefinitionCreationOptions(name, _spec(kind))
                definition = group.Definitions.Create(opts)
            catset = app.Create.NewCategorySet()
            for cat_name in cats:
                try:
                    bic = getattr(DB.BuiltInCategory, cat_name)
                    cat = doc.Settings.Categories.get_Item(bic)
                    if cat is not None:
                        catset.Insert(cat)
                except Exception:
                    continue
            binding = app.Create.NewInstanceBinding(catset)
            try:
                group_id = DB.GroupTypeId.IdentityData
                ok = doc.ParameterBindings.Insert(definition, binding, group_id)
            except Exception:
                ok = doc.ParameterBindings.Insert(definition, binding)
            if not ok:
                warnings.append("Could not bind parameter {}".format(name))
    except Exception as exc:
        warnings.append("Shared parameter setup failed: {}".format(exc))
    finally:
        try:
            app.SharedParametersFilename = original
        except Exception:
            pass


def _project_parameter_exists(doc, name):
    try:
        it = doc.ParameterBindings.ForwardIterator()
        it.Reset()
        while it.MoveNext():
            if it.Key.Name == name:
                return True
    except Exception:
        pass
    return False


def write_part_parameters(doc, plan, package_name, config, warnings):
    """Write SB_ and M_ parameters on the parts of one spool."""
    sb = config.sb_params
    ms = config.msuite_params
    joints_by_part = {}
    for joint in plan.joints:
        if joint.number is None:
            continue
        joints_by_part.setdefault(joint.part_a, {})[joint.index_a] = joint.number
        if joint.part_b is not None:
            joints_by_part.setdefault(joint.part_b, {})[joint.index_b] = joint.number
    local = []
    for part in plan.parts:
        if not part.editable:
            continue
        elem = doc.GetElement(_eid(part.element_id))
        if elem is None:
            continue
        item = plan.item_numbers.get(part.element_id)
        _set_param(elem, sb["spool_id"], plan.name, local)
        _set_param(elem, sb["item"], item, local)
        jmap = joints_by_part.get(part.element_id, {})
        conns = sorted(part.connectors, key=lambda c: c.index)
        if conns:
            _set_param(elem, sb["joint_a"], jmap.get(conns[0].index, ""), local)
        if len(conns) > 1:
            _set_param(elem, sb["joint_b"], jmap.get(conns[1].index, ""), local)
        # MSuite parameters: only when present, never created
        for key, value in (("spool", plan.name), ("package", package_name), ("item", item),
                           ("joint", jmap.get(conns[0].index, "") if conns else "")):
            name = ms.get(key)
            if name and _lookup(elem, name) is not None:
                _set_param(elem, name, value, local)
    # collapse repeated "not found" messages
    seen = set()
    for msg in local:
        key = msg.split(" on element")[0]
        if key not in seen:
            seen.add(key)
            warnings.append(msg if "not found" not in msg else key + " (skipped on all parts)")


# ----------------------------------------------------------------------
# VIEWS
# ----------------------------------------------------------------------

def _view_family_type(doc, family):
    for vft in DB.FilteredElementCollector(doc).OfClass(DB.ViewFamilyType):
        if vft.ViewFamily == family:
            return vft
    return None


def _find_view_by_name(doc, name):
    for v in DB.FilteredElementCollector(doc).OfClass(DB.View):
        try:
            if not v.IsTemplate and v.Name == name:
                return v
        except Exception:
            continue
    return None


def _find_sheet(doc, number):
    for s in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet):
        if s.SheetNumber == number:
            return s
    return None


def _apply_template(doc, view, kind, config, warnings):
    name = (config.view_templates or {}).get(kind) or ""
    if not name:
        return
    for v in DB.FilteredElementCollector(doc).OfClass(DB.View):
        try:
            if v.IsTemplate and v.Name == name:
                view.ViewTemplateId = v.Id
                return
        except Exception:
            continue
    warnings.append("View template '{}' not found for {}".format(name, kind))


def _hide_non_members(doc, view, member_ids, warnings):
    """Hide every element visible in the view that is not part of the spool."""
    keep = set(member_ids)
    to_hide = List[DB.ElementId]()
    try:
        for el in DB.FilteredElementCollector(doc, view.Id).WhereElementIsNotElementType():
            try:
                if element_id_value(el.Id) in keep:
                    continue
                if el.Category is None:
                    continue
                if el.CanBeHidden(view):
                    to_hide.Add(el.Id)
            except Exception:
                continue
        if to_hide.Count:
            view.HideElements(to_hide)
    except Exception as exc:
        warnings.append("Could not hide non-spool elements in {}: {}".format(view.Name, exc))
    for bic in ("OST_Levels", "OST_Grids", "OST_CLines", "OST_SectionBox", "OST_Cameras"):
        try:
            cat = doc.Settings.Categories.get_Item(getattr(DB.BuiltInCategory, bic))
            if cat is not None and view.CanCategoryBeHidden(cat.Id):
                view.SetCategoryHidden(cat.Id, True)
        except Exception:
            continue


def create_iso_view(doc, plan, view_plan, config, warnings):
    vft = _view_family_type(doc, DB.ViewFamily.ThreeDimensional)
    view = DB.View3D.CreateIsometric(doc, vft.Id)
    view.Name = view_plan.name
    (mn, mx) = plan.bbox
    center = tuple((mn[i] + mx[i]) / 2.0 for i in range(3))
    forward = normalize(view_plan.view_dir)
    up = normalize(view_plan.up)
    eye = add(center, vscale(forward, -100.0))
    try:
        view.SetOrientation(DB.ViewOrientation3D(_xyz(eye), _xyz(up), _xyz(forward)))
    except Exception as exc:
        warnings.append("Could not orient iso view: {}".format(exc))
    margin = float(config.view_margin_ft)
    box = DB.BoundingBoxXYZ()
    box.Min = _xyz(tuple(mn[i] - margin for i in range(3)))
    box.Max = _xyz(tuple(mx[i] + margin for i in range(3)))
    try:
        view.IsSectionBoxActive = True
        view.SetSectionBox(box)
    except Exception as exc:
        warnings.append("Could not set section box: {}".format(exc))
    try:
        view.Scale = int(view_plan.scale)
    except Exception:
        pass
    try:
        view.DetailLevel = DB.ViewDetailLevel.Fine
    except Exception:
        pass
    _apply_template(doc, view, "ISO", config, warnings)
    # keep the field-joint symbols of this spool visible on the iso
    keep = list(plan.element_ids) + [j.field_mark_id for j in plan.joints if j.field_mark_id]
    _hide_non_members(doc, view, keep, warnings)
    return view


def create_ortho_view(doc, plan, view_plan, config, warnings):
    """Plan and elevations are both ViewSections aimed by the view frame."""
    vft = _view_family_type(doc, DB.ViewFamily.Section)
    (mn, mx) = plan.bbox
    center = tuple((mn[i] + mx[i]) / 2.0 for i in range(3))
    right = normalize(view_plan.right)
    up = normalize(view_plan.up)
    toward_viewer = normalize(cross(right, up))   # Revit ViewDirection points at the viewer
    margin = float(config.view_margin_ft)
    band_ft = float(config.dimension_band_in) * view_plan.scale / 12.0 * 3.0  # room for 3 dimension rows

    corners = [(x, y, z) for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])]
    rel = [sub(c, center) for c in corners]
    half_w = max(abs(dot(r, right)) for r in rel) + margin + band_ft
    half_h = max(abs(dot(r, up)) for r in rel) + margin + band_ft
    half_d = max(abs(dot(r, toward_viewer)) for r in rel) + margin

    t = DB.Transform.Identity
    t.Origin = _xyz(center)
    t.BasisX = _xyz(right)
    t.BasisY = _xyz(up)
    t.BasisZ = _xyz(toward_viewer)
    box = DB.BoundingBoxXYZ()
    box.Transform = t
    # symmetric depth: the whole spool is inside the view volume, nothing is cut
    box.Min = DB.XYZ(-half_w, -half_h, -half_d)
    box.Max = DB.XYZ(half_w, half_h, half_d)
    view = DB.ViewSection.CreateSection(doc, vft.Id, box)
    view.Name = view_plan.name
    try:
        view.Scale = int(view_plan.scale)
    except Exception:
        pass
    try:
        view.CropBoxActive = True
        view.CropBoxVisible = False
    except Exception:
        pass
    try:
        view.DetailLevel = DB.ViewDetailLevel.Fine
    except Exception:
        pass
    _apply_template(doc, view, view_plan.kind, config, warnings)
    _hide_non_members(doc, view, plan.element_ids, warnings)
    return view


# ----------------------------------------------------------------------
# TAGS
# ----------------------------------------------------------------------

def _tag_type(doc, config):
    wanted = (config.tag_family or "").strip()
    fallback = None
    try:
        for sym in DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol).OfCategory(DB.BuiltInCategory.OST_FabricationPipeworkTags):
            if wanted and (sym.Family.Name == wanted or get_element_name(sym) == wanted):
                return sym
            if fallback is None:
                fallback = sym
    except Exception:
        pass
    return fallback if not wanted else (fallback if fallback is not None else None)


def tag_parts(doc, view, plan, view_plan, config, warnings):
    sym = _tag_type(doc, config)
    if sym is None:
        warnings.append("No Fabrication Pipework tag family loaded; ISO tags skipped")
        return
    if not sym.IsActive:
        sym.Activate()
    right = normalize(view_plan.right)
    up = normalize(view_plan.up)
    offset_ft = 0.4 * view_plan.scale / 12.0     # ~0.4" on paper
    for part in plan.parts:
        elem = doc.GetElement(_eid(part.element_id))
        if elem is None:
            continue
        head = add(add(part.center, vscale(right, offset_ft)), vscale(up, offset_ft))
        try:
            DB.IndependentTag.Create(doc, sym.Id, view.Id, DB.Reference(elem), True,
                                     DB.TagOrientation.Horizontal, _xyz(head))
        except Exception as exc:
            warnings.append("Tag failed for {}: {}".format(part.element_id, exc))


# ----------------------------------------------------------------------
# DIMENSIONS
# ----------------------------------------------------------------------

def _dimension_type(doc, config):
    name = (config.dimension_type or "").strip()
    if name:
        for dt in DB.FilteredElementCollector(doc).OfClass(DB.DimensionType):
            try:
                if get_element_name(dt) == name:
                    return dt
            except Exception:
                continue
    try:
        return doc.GetElement(doc.GetDefaultElementTypeId(DB.ElementTypeGroup.LinearDimensionType))
    except Exception:
        return None


def _planar_face_reference(elem, point, axis, tol=0.02):
    """Reference of a planar face of elem whose normal is along axis and
    whose plane passes through point."""
    opts = DB.Options()
    opts.ComputeReferences = True
    opts.DetailLevel = DB.ViewDetailLevel.Fine
    geo = elem.get_Geometry(opts)
    if geo is None:
        return None
    axis_n = normalize(axis)
    best = None
    best_d = None
    for obj in _iter_solids(geo):
        for face in obj.Faces:
            if not isinstance(face, DB.PlanarFace):
                continue
            n = _tup(face.FaceNormal)
            if abs(abs(dot(n, axis_n)) - 1.0) > 0.02:
                continue
            origin = _tup(face.Origin)
            d = abs(dot(sub(point, origin), n))
            if d < tol and (best_d is None or d < best_d) and face.Reference is not None:
                best, best_d = face.Reference, d
    return best


def _iter_solids(geo):
    for obj in geo:
        if isinstance(obj, DB.Solid) and obj.Volume > 1e-9:
            yield obj
        elif isinstance(obj, DB.GeometryInstance):
            for inner in obj.GetInstanceGeometry():
                if isinstance(inner, DB.Solid) and inner.Volume > 1e-9:
                    yield inner


def _reference_plane_ref(doc, view, point, axis, perp, length_ft, name):
    """Hidden reference plane through point, perpendicular to axis."""
    a = add(point, vscale(perp, -length_ft))
    b = add(point, vscale(perp, length_ft))
    cut = normalize(cross(axis, perp))
    rp = doc.Create.NewReferencePlane(_xyz(a), _xyz(b), _xyz(cut), view)
    try:
        rp.Name = name
    except Exception:
        pass
    return rp, rp.GetReference()


def create_dimensions(doc, view, plan, view_plan, config, warnings):
    dim_type = _dimension_type(doc, config)
    vd = normalize(view_plan.view_dir)
    view_origin = _tup(view.Origin)
    created = 0
    rp_count = 0
    for n, intent in enumerate(view_plan.dimensions):
        axis = normalize(intent.axis)
        perp = getattr(intent, "perp", None) or normalize(cross(vd, axis))
        refs = DB.ReferenceArray()
        ok = True
        for ref_info, point in zip(intent.refs, intent.points):
            reference = None
            if ref_info.kind in (DimRef.END, DimRef.FACE) and ref_info.part_id is not None:
                elem = doc.GetElement(_eid(ref_info.part_id))
                if elem is not None:
                    try:
                        reference = _planar_face_reference(elem, point, axis)
                    except Exception:
                        reference = None
            if reference is None:
                try:
                    rp_count += 1
                    rp, reference = _reference_plane_ref(
                        doc, view, point, axis, perp, 1.0,
                        "SB_DIM_{}_{}_{}".format(plan.name, view_plan.label, rp_count))
                except Exception as exc:
                    warnings.append("Dimension reference failed in {}: {}".format(view_plan.label, exc))
                    ok = False
                    break
            refs.Append(reference)
        if not ok or refs.Size < 2:
            continue
        # dimension line: along axis, at perpendicular offset, in the view plane
        p0 = intent.points[0]
        origin = add(p0, vscale(perp, intent.offset_ft - dot(p0, perp)))
        origin = sub(origin, vscale(vd, dot(sub(origin, view_origin), vd)))
        line = DB.Line.CreateUnbound(_xyz(origin), _xyz(axis))
        try:
            if dim_type is not None:
                doc.Create.NewDimension(view, line, refs, dim_type)
            else:
                doc.Create.NewDimension(view, line, refs)
            created += 1
        except Exception as exc:
            warnings.append("Dimension {} in {} failed: {}".format(n + 1, view_plan.label, exc))
    if rp_count:
        try:
            cat = doc.Settings.Categories.get_Item(DB.BuiltInCategory.OST_CLines)
            view.SetCategoryHidden(cat.Id, True)
        except Exception:
            pass
    return created


def delete_spool_reference_planes(doc, spool_name):
    prefix = "SB_DIM_{}_".format(spool_name)
    ids = List[DB.ElementId]()
    for rp in DB.FilteredElementCollector(doc).OfClass(DB.ReferencePlane):
        try:
            if rp.Name and rp.Name.startswith(prefix):
                ids.Add(rp.Id)
        except Exception:
            continue
    if ids.Count:
        doc.Delete(ids)


# ----------------------------------------------------------------------
# TEXT TABLES (BOM, cut list, joints) as drafting views
# ----------------------------------------------------------------------

def _text_type(doc):
    try:
        return doc.GetElement(doc.GetDefaultElementTypeId(DB.ElementTypeGroup.TextNoteType))
    except Exception:
        return None


def create_table_view(doc, name, columns, rows, slot_w_in, warnings, title=None):
    """Drafting view at 1:1 holding a text grid sized to slot width."""
    vft = _view_family_type(doc, DB.ViewFamily.Drafting)
    view = DB.ViewDrafting.Create(doc, vft.Id)
    view.Name = name
    try:
        view.Scale = 1
    except Exception:
        pass
    tt = _text_type(doc)
    text_h_ft = 3.0 / 32.0 / 12.0   # 3/32" text on paper
    try:
        text_h_ft = tt.get_Parameter(DB.BuiltInParameter.TEXT_SIZE).AsDouble()
    except Exception:
        pass
    row_h = text_h_ft * 1.8
    # column widths proportional to content length
    widths = []
    for col in columns:
        longest = max([len(str(col))] + [len(str(r.get(col, ""))) for r in rows]) if rows else len(str(col))
        widths.append(max(3, min(longest, 28)))
    total = float(sum(widths))
    slot_w_ft = slot_w_in / 12.0
    col_w = [slot_w_ft * w / total for w in widths]
    x_edges = [0.0]
    for w in col_w:
        x_edges.append(x_edges[-1] + w)
    n_rows = len(rows) + 1 + (1 if title else 0)
    y_top = 0.0
    y_bottom = -row_h * n_rows

    def note(x, y, text, bold=False):
        try:
            opts = DB.TextNoteOptions(tt.Id) if tt is not None else DB.TextNoteOptions()
            opts.HorizontalAlignment = DB.HorizontalTextAlignment.Left
            DB.TextNote.Create(doc, view.Id, DB.XYZ(x + text_h_ft * 0.3, y - row_h * 0.15, 0), text_type(text), opts)
        except Exception as exc:
            warnings.append("Text note failed in {}: {}".format(name, exc))

    def line(p, q):
        try:
            doc.Create.NewDetailCurve(view, DB.Line.CreateBound(DB.XYZ(p[0], p[1], 0), DB.XYZ(q[0], q[1], 0)))
        except Exception:
            pass

    y = y_top
    if title:
        note(x_edges[0], y, title)
        y -= row_h
        line((x_edges[0], y), (x_edges[-1], y))
    for i, col in enumerate(columns):
        note(x_edges[i], y, str(col))
    y -= row_h
    line((x_edges[0], y), (x_edges[-1], y))
    for row in rows:
        for i, col in enumerate(columns):
            note(x_edges[i], y, text_type(row.get(col, "")))
        y -= row_h
    # outer frame + column rules
    line((x_edges[0], y_top), (x_edges[-1], y_top))
    line((x_edges[0], y_bottom), (x_edges[-1], y_bottom))
    for x in x_edges:
        line((x, y_top), (x, y_bottom))
    return view, (slot_w_ft, -y_bottom)


def bom_rows(plan, config):
    from .bom import format_length
    rows = []
    for r in plan.bom:
        rows.append({
            "ITEM": r.item, "QTY": r.qty, "SIZE": r.size, "DESCRIPTION": r.description,
            "MATERIAL": r.material, "LENGTH": format_length(r.length_ft, config) if r.length_ft else "-",
            "END PREP": r.end_prep, "PART NO": r.part_no,
        })
    return rows


def cut_rows(plan, config):
    from .bom import format_length
    rows = []
    for r in plan.cut_list:
        rows.append({
            "ITEM": r.item, "QTY": r.qty, "SIZE": r.size, "CUT LENGTH": format_length(r.cut_length_ft, config),
            "END A": r.end_a, "END B": r.end_b, "JOINT A": r.joint_a, "JOINT B": r.joint_b,
        })
    return rows


# ----------------------------------------------------------------------
# SHEET
# ----------------------------------------------------------------------

def _title_block(doc, config, warnings):
    wanted = (config.sheet.get("title_block_family") or "").strip()
    fallback = None
    for sym in DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol).OfCategory(DB.BuiltInCategory.OST_TitleBlocks):
        fam = normalize_string(sym.Family.Name)
        if wanted and (fam == wanted or get_element_name(sym) == wanted):
            return sym
        if fallback is None or ("11" in fam and "17" in fam):
            fallback = sym
    if wanted:
        warnings.append("Title block '{}' not found; using '{}'".format(
            wanted, normalize_string(fallback.Family.Name) if fallback else "none"))
    return fallback


def _place(doc, sheet, view, slot, warnings, size_ft=None):
    """Place a view on the sheet centred (or top-left anchored) in a slot."""
    x, y, w, h = slot
    if size_ft is None:
        cx, cy = (x + w / 2.0) / 12.0, (y + h / 2.0) / 12.0
    else:
        cx = x / 12.0 + size_ft[0] / 2.0
        cy = (y + h) / 12.0 - size_ft[1] / 2.0
    try:
        if not DB.Viewport.CanAddViewToSheet(doc, sheet.Id, view.Id):
            warnings.append("View {} cannot be placed on the sheet".format(view.Name))
            return None
        vp = DB.Viewport.Create(doc, sheet.Id, view.Id, DB.XYZ(cx, cy, 0))
        try:
            vp.SetBoxCenter(DB.XYZ(cx, cy, 0))
        except Exception:
            pass
        return vp
    except Exception as exc:
        warnings.append("Placing {} failed: {}".format(view.Name, exc))
        return None


def _clear_sheet(doc, sheet, plan, config):
    """Remove the views this tool created earlier for the spool (sheet stays)."""
    names = set(v.name for v in plan.views)
    for kind in ("BOM", "CUT", "JOINTS"):
        names.add(config.schedule_names[kind].format(spool=plan.name))
    ids = List[DB.ElementId]()
    for v in DB.FilteredElementCollector(doc).OfClass(DB.View):
        try:
            if not v.IsTemplate and v.Name in names:
                ids.Add(v.Id)
        except Exception:
            continue
    if ids.Count:
        doc.Delete(ids)
    delete_spool_reference_planes(doc, plan.name)


def build_spool_sheet(doc, plan, package_name, config, warnings):
    """Create or refresh the sheet for one SpoolPlan. Returns the sheet."""
    sheet = _find_sheet(doc, plan.sheet_number)
    if sheet is not None:
        _clear_sheet(doc, sheet, plan, config)
    else:
        tb = _title_block(doc, config, warnings)
        sheet = DB.ViewSheet.Create(doc, tb.Id if tb is not None else DB.ElementId.InvalidElementId)
        sheet.SheetNumber = plan.sheet_number
    try:
        sheet.Name = plan.sheet_name
    except Exception:
        pass
    sheet_warn = []
    _set_param(sheet, config.sb_params["sheet_spool_id"], plan.name, sheet_warn)
    rev_param = _lookup(sheet, config.sb_params["sheet_revision"])
    if rev_param is not None and not rev_param.IsReadOnly:
        try:
            current = rev_param.AsInteger() if rev_param.StorageType == DB.StorageType.Integer else 0
            rev_param.Set(int(current) + 1)
        except Exception:
            pass
    for key, value in (("sheet_spool", plan.name), ("sheet_package", package_name)):
        name = config.msuite_params.get(key)
        if name and _lookup(sheet, name) is not None:
            _set_param(sheet, name, value, sheet_warn)

    if plan.bbox is None:
        warnings.append("No geometry; sheet {} created without views".format(plan.sheet_number))
        return sheet

    for view_plan in plan.views:
        try:
            if view_plan.kind == "ISO":
                view = create_iso_view(doc, plan, view_plan, config, warnings)
                tag_parts(doc, view, plan, view_plan, config, warnings)
            else:
                view = create_ortho_view(doc, plan, view_plan, config, warnings)
                create_dimensions(doc, view, plan, view_plan, config, warnings)
            _set_param(view, config.sb_params["sheet_spool_id"], plan.name, [])
            _place(doc, sheet, view, view_plan.slot, warnings)
        except Exception as exc:
            warnings.append("View {} failed: {}\n{}".format(view_plan.label, exc, traceback.format_exc()))

    tables = (
        ("BOM", config.bom_columns, bom_rows(plan, config)),
        ("CUT", config.cut_columns, cut_rows(plan, config)),
        ("JOINTS", config.joint_columns, getattr(plan, "joint_rows", [])),
    )
    for kind, columns, rows in tables:
        slot = config.slot(kind)
        name = config.schedule_names[kind].format(spool=plan.name)
        try:
            view, size_ft = create_table_view(doc, name, columns, rows, slot[2], warnings,
                                              title="{} - {}".format(plan.name, kind))
            _place(doc, sheet, view, slot, warnings, size_ft)
        except Exception as exc:
            warnings.append("Table {} failed: {}".format(kind, exc))
    return sheet


# ----------------------------------------------------------------------
# EXPORT
# ----------------------------------------------------------------------

def export_sheet_pdf(doc, sheet, folder, file_name, warnings):
    try:
        opts = DB.PDFExportOptions()
        opts.Combine = True
        opts.FileName = file_name
        opts.HideCropBoundaries = True
        opts.HideReferencePlane = True
        opts.HideScopeBoxes = True
        opts.HideUnreferencedViewTags = True
        opts.PaperFormat = DB.ExportPaperFormat.Default
        opts.ZoomType = DB.ZoomType.Zoom
        opts.ZoomPercentage = 100
        ids = List[DB.ElementId]()
        ids.Add(sheet.Id)
        if not os.path.isdir(folder):
            os.makedirs(folder)
        ok = doc.Export(folder, ids, opts)
        if not ok:
            warnings.append("PDF export returned false for {}".format(file_name))
            return None
        return os.path.join(folder, file_name + ".pdf")
    except Exception as exc:
        warnings.append("PDF export failed for {}: {}".format(file_name, exc))
        return None


def write_sidecar(folder, plan, result, config):
    data = plan.to_dict()
    data["package_name"] = result.package_name
    data["joint_rows"] = getattr(plan, "joint_rows", [])
    path = os.path.join(folder, plan.name + ".json")
    with open(path, "w") as handle:
        json.dump(data, handle, indent=2)
    return path


# ----------------------------------------------------------------------
# ORCHESTRATION
# ----------------------------------------------------------------------

def run_analyze(doc, uidoc, config, scope="selection", element_ids=None, level=None,
                sector="01", bundle="01", renumber=False):
    parts, marks, existing = read_model(doc, config, scope, element_ids, uidoc)
    result = analyze(parts, marks, config, level=level, sector=sector, bundle=bundle,
                     renumber=renumber, existing_spool_ids=existing)
    result.part_count = len(parts)
    return result


def run_generate(doc, uidoc, config, scope="selection", element_ids=None, level=None,
                 sector="01", bundle="01", renumber=False, export_pdf=False, output_folder=None,
                 spool_names=None):
    """Analyze, then build/refresh each spool in its own transaction."""
    result = run_analyze(doc, uidoc, config, scope, element_ids, level, sector, bundle, renumber)
    outcomes = []
    setup_warnings = []
    group = DB.TransactionGroup(doc, "Auto spooling")
    group.Start()
    t = DB.Transaction(doc, "Spooling parameters")
    t.Start()
    try:
        ensure_parameters(doc, config, setup_warnings)
        t.Commit()
    except Exception as exc:
        t.RollBack()
        setup_warnings.append("Parameter setup failed: {}".format(exc))

    folder = output_folder or config.pdf_output_folder or _default_folder(doc)
    for plan in result.spools:
        if spool_names and plan.name not in spool_names:
            continue
        warnings = []
        tx = DB.Transaction(doc, "Spool {}".format(plan.name))
        tx.Start()
        try:
            fh = tx.GetFailureHandlingOptions()
            fh.SetClearAfterRollback(True)
            tx.SetFailureHandlingOptions(fh)
        except Exception:
            pass
        sheet = None
        try:
            write_part_parameters(doc, plan, result.package_name, config, warnings)
            sheet = build_spool_sheet(doc, plan, result.package_name, config, warnings)
            tx.Commit()
            status = "built"
        except Exception as exc:
            tx.RollBack()
            status = "failed"
            warnings.append("{}: {}\n{}".format(type(exc).__name__, exc, traceback.format_exc()))
        outcome = {"spool": plan.name, "sheet_number": plan.sheet_number, "status": status,
                   "existing": plan.is_existing, "parts": len(plan.parts), "warnings": plan.warnings + warnings}
        if status == "built" and export_pdf and sheet is not None:
            pdf = export_sheet_pdf(doc, sheet, folder, plan.name, outcome["warnings"])
            outcome["pdf"] = pdf
            if config.write_json_sidecar:
                try:
                    outcome["json"] = write_sidecar(folder, plan, result, config)
                except Exception as exc:
                    outcome["warnings"].append("Sidecar failed: {}".format(exc))
        outcomes.append(outcome)
    group.Assimilate()
    return result, outcomes, setup_warnings


def run_export(doc, config, spool_names, output_folder=None):
    folder = output_folder or config.pdf_output_folder or _default_folder(doc)
    outcomes = []
    for name in spool_names:
        warnings = []
        sheet = _find_sheet(doc, name)
        if sheet is None:
            outcomes.append({"spool": name, "status": "no sheet", "warnings": []})
            continue
        pdf = export_sheet_pdf(doc, sheet, folder, name, warnings)
        outcomes.append({"spool": name, "status": "exported" if pdf else "failed", "pdf": pdf, "warnings": warnings})
    return outcomes


def _default_folder(doc):
    try:
        path = doc.PathName
        if path:
            return os.path.join(os.path.dirname(path), "Spools")
    except Exception:
        pass
    return os.path.join(tempfile.gettempdir(), "Spools")


def model_status(doc, config):
    """Cheap read-only status for the MCP status tool."""
    info = {"document": normalize_string(doc.Title), "workshared": False}
    try:
        info["workshared"] = bool(doc.IsWorkshared)
    except Exception:
        pass
    try:
        info["fabrication_parts"] = DB.FilteredElementCollector(doc).OfClass(DB.FabricationPart).WhereElementIsNotElementType().GetElementCount()
    except Exception:
        info["fabrication_parts"] = None
    info["field_joint_symbols"] = len(read_field_marks(doc, config))
    info["existing_spool_sheets"] = sorted(existing_spool_ids(doc, config))
    info["sb_parameters_present"] = dict((k, _project_parameter_exists(doc, v)) for k, v in config.sb_params.items())
    info["msuite_parameters_present"] = dict((k, _project_parameter_exists(doc, v)) for k, v in config.msuite_params.items())
    info["tag_family_found"] = _tag_type(doc, config) is not None
    tb = []
    try:
        for sym in DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol).OfCategory(DB.BuiltInCategory.OST_TitleBlocks):
            tb.append(normalize_string(sym.Family.Name) + " : " + normalize_string(get_element_name(sym)))
    except Exception:
        pass
    info["title_blocks"] = tb
    fab = _fab_config(doc)
    try:
        info["fabrication_configuration"] = normalize_string(fab.GetProfileName()) if fab else None
    except Exception:
        info["fabrication_configuration"] = None
    return info
