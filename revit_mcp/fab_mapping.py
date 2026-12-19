# -*- coding: UTF-8 -*-
"""
Pure-Python mapping engine for Spatial BIM Fabrication pushes.

Turns raw per-element parameter dictionaries (as read from Revit) into the
JSON payload the Fabrication API ingests.  Deliberately free of any Revit /
pyRevit imports so it runs under IronPython 2.7 inside Revit *and* under
CPython for unit tests.

Mapping rows come from the Fabrication API (/parameter-mappings/export) or
from DEFAULT_MAPPINGS below when the API is unreachable.  Each row:

    {"target": "item.size", "sources": ["Size", "Product Size"],
     "category": None, "transform": "trim", "required": True}

`sources` are tried in order; the first parameter present with a non-empty
value wins.  `target` is a dotted path: package.*, spool.*, item.* and
item.attrs.* / spool.attrs.* for free-form extras.
"""

import re

DEFAULT_MAPPINGS = [
    {"target": "spool.name", "sources": ["Spool Name", "SBIM_Spool", "Fabrication Spool Name", "MSUITE_Spool", "STRATUS_Package"], "category": None, "transform": "trim", "required": True},
    {"target": "spool.service", "sources": ["Fabrication Service Abbreviation", "System Abbreviation", "SBIM_Service"], "category": None, "transform": "upper", "required": False},
    {"target": "spool.system", "sources": ["Fabrication Service Name", "Fabrication Service", "System Type", "System Name"], "category": None, "transform": "trim", "required": False},
    {"target": "spool.level", "sources": ["Reference Level", "Level", "Schedule Level", "SBIM_Level"], "category": None, "transform": "trim", "required": False},
    {"target": "spool.material_hint", "sources": ["SBIM_Material_Type", "Specification", "Fabrication Specification", "Material"], "category": None, "transform": "trim", "required": False},
    {"target": "spool.priority", "sources": ["SBIM_Priority"], "category": None, "transform": "lower", "required": False},
    {"target": "item.item_number", "sources": ["Item Number", "Mark", "SBIM_Item"], "category": None, "transform": "trim", "required": False},
    {"target": "item.description", "sources": ["Product Entry", "Fabrication Product Entry", "Description", "Family and Type"], "category": None, "transform": "trim", "required": False},
    {"target": "item.size", "sources": ["Size", "Product Size", "Overall Size", "Diameter"], "category": None, "transform": "trim", "required": True},
    {"target": "item.length_in", "sources": ["Length", "Centerline Length", "Overall Length"], "category": None, "transform": "feet_to_inches", "required": False},
    {"target": "item.cut_length_in", "sources": ["Cut Length", "SBIM_Cut_Length", "Fabrication Cut Length"], "category": None, "transform": "feet_to_inches", "required": False},
    {"target": "item.material", "sources": ["Material", "Fabrication Material", "Pipe Material", "Segment Material"], "category": None, "transform": "trim", "required": False},
    {"target": "item.specification", "sources": ["Specification", "Fabrication Specification", "Pipe Segment"], "category": None, "transform": "trim", "required": False},
    {"target": "item.service", "sources": ["Fabrication Service Abbreviation", "System Abbreviation"], "category": None, "transform": "upper", "required": False},
    {"target": "item.insulation", "sources": ["Insulation Specification", "Insulation Type", "Insulation Thickness"], "category": None, "transform": "trim", "required": False},
    {"target": "item.weight_lb", "sources": ["Weight", "Fabrication Weight"], "category": None, "transform": "number", "required": False},
    {"target": "item.attrs.end_prep_1", "sources": ["SBIM_End_Prep_1", "Connector 1 Type", "End 1"], "category": None, "transform": "trim", "required": False},
    {"target": "item.attrs.end_prep_2", "sources": ["SBIM_End_Prep_2", "Connector 2 Type", "End 2"], "category": None, "transform": "trim", "required": False},
    {"target": "item.attrs.alias", "sources": ["Alias", "Fabrication Alias"], "category": None, "transform": "trim", "required": False},
    {"target": "item.attrs.comments", "sources": ["Comments", "Fabrication Notes", "Notes"], "category": None, "transform": "trim", "required": False},
    {"target": "item.attrs.elevation", "sources": ["Bottom Elevation", "Bottom of Pipe", "Offset"], "category": None, "transform": "trim", "required": False},
]

# Element fields the route always provides, regardless of mapping.
PASSTHROUGH_ITEM_FIELDS = ("revit_element_id", "revit_unique_id", "category", "family", "type_name",
                           "is_cut_item", "joint_count", "quantity")

_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _is_empty(v):
    if v is None:
        return True
    if isinstance(v, (list, tuple, dict)):
        return len(v) == 0
    try:
        return len(v.strip()) == 0  # strings
    except AttributeError:
        return False


def _to_number(v):
    if isinstance(v, (int, float)):
        return float(v)
    m = _NUM_RE.search(u"%s" % v)
    return float(m.group(0)) if m else None


def transform(value, kind):
    """Apply a named transform.  Unknown kinds return the value unchanged."""
    if _is_empty(value):
        return None
    if kind == "trim":
        return u"%s" % value if not isinstance(value, float) else value
    if kind == "upper":
        return (u"%s" % value).strip().upper()
    if kind == "lower":
        return (u"%s" % value).strip().lower()
    if kind == "number":
        return _to_number(value)
    if kind == "feet_to_inches":
        n = _to_number(value)
        return round(n * 12.0, 3) if n is not None else None
    if kind == "inches":
        return _to_number(value)
    if kind == "date":
        return (u"%s" % value).strip()[:10]
    return value


def resolve(raw, mapping):
    """Pick the first non-empty source parameter and transform it."""
    for name in mapping.get("sources") or []:
        if name in raw and not _is_empty(raw[name]):
            return transform(raw[name], mapping.get("transform"))
    return None


def _category_matches(mapping, raw):
    cat = mapping.get("category")
    if not cat:
        return True
    return (raw.get("category") or u"").lower() == cat.lower()


def _set_path(target_dict, path, value):
    """`attrs.foo` -> target_dict['attrs']['foo'];  `size` -> target_dict['size']."""
    parts = path.split(".")
    d = target_dict
    for p in parts[:-1]:
        d = d.setdefault(p, {})
    d[parts[-1]] = value


def apply_mappings(raw, mappings, scope):
    """Return a dict of mapped fields for one scope ('item', 'spool' or 'package')."""
    out = {}
    missing = []
    prefix = scope + "."
    for m in mappings:
        tgt = m.get("target") or ""
        if not tgt.startswith(prefix) or not _category_matches(m, raw):
            continue
        val = resolve(raw, m)
        if val is None:
            if m.get("required"):
                missing.append(tgt)
            continue
        _set_path(out, tgt[len(prefix):], val)
    return out, missing


def build_payload(elements, mappings=None, package=None, project=None, source=None,
                  default_spool=None):
    """Group raw element dicts into packages -> spools -> items.

    elements: list of dicts {param name: value, plus passthrough fields}
    package:  {"name": ..., "sheet_number": ..., "sheet_name": ..., "level": ..., "due_date": ...}
    project:  {"job_code": ..., "name": ...}
    Returns (payload_dict, warnings_list).
    """
    mappings = mappings or DEFAULT_MAPPINGS
    warnings = []
    spools = {}
    unspooled = 0
    for raw in elements:
        item, missing = apply_mappings(raw, mappings, "item")
        for f in PASSTHROUGH_ITEM_FIELDS:
            if f in raw and raw[f] is not None:
                item[f] = raw[f]
        if "quantity" not in item:
            item["quantity"] = 1
        spool_fields, spool_missing = apply_mappings(raw, mappings, "spool")
        spool_name = spool_fields.pop("name", None) or default_spool
        if not spool_name:
            unspooled += 1
            continue
        if missing:
            warnings.append(u"%s / element %s missing %s" % (spool_name, raw.get("revit_element_id"), ", ".join(missing)))
        sp = spools.get(spool_name)
        if sp is None:
            sp = {"name": spool_name, "items": [], "attrs": {}}
            spools[spool_name] = sp
        # first non-empty value wins for spool-level fields
        for k, v in spool_fields.items():
            if k == "attrs":
                for ak, av in v.items():
                    sp["attrs"].setdefault(ak, av)
            elif sp.get(k) in (None, u""):
                sp[k] = v
        sp["items"].append(item)

    if unspooled:
        warnings.append(u"%d element(s) had no spool name and were skipped" % unspooled)

    for sp in spools.values():
        connected = sum(int(i.get("joint_count") or 0) for i in sp["items"])
        if connected:
            # per-item joint_count from Revit is "connected connector ends"; two ends make one joint
            sp["joint_count"] = int(round(connected / 2.0))
        for i in sp["items"]:
            i.pop("joint_count", None)
        if "material_hint" not in sp:
            hints = [u"%s" % (i.get("specification") or i.get("material") or u"") for i in sp["items"]]
            hints = [h for h in hints if h]
            if hints:
                sp["material_hint"] = max(set(hints), key=hints.count)

    pkg = dict(package or {})
    pkg.setdefault("name", (pkg.get("sheet_number") or u"UNNAMED"))
    pkg["spools"] = sorted(spools.values(), key=lambda s: s["name"])
    payload = {
        "source": source or {"app": "revit"},
        "project": project or {"job_code": "UNKNOWN"},
        "packages": [pkg],
    }
    return payload, warnings


def job_code_from_filename(file_name):
    """CLT103-PMI-10-ZZ-3D-P-00001.rvt -> CLT103.  Falls back to the stem."""
    if not file_name:
        return None
    stem = file_name.rsplit(".", 1)[0]
    stem = stem.split("\\")[-1].split("/")[-1]
    for sep in ("-", "_", " "):
        if sep in stem:
            return stem.split(sep)[0].strip() or stem
    return stem
