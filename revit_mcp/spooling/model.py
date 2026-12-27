# -*- coding: UTF-8 -*-
"""
Plain data classes exchanged between the Revit adapter and the pure logic.

Everything here is deliberately dumb: tuples for points, strings for
names, ints for element ids. The adapter fills these from Revit; the
engine never sees a Revit object.
"""
from __future__ import division


class ConnectorData(object):
    """One connector on a fabrication part."""

    def __init__(self, index, origin, direction, size="", joint_type="",
                 connected_part_id=None, connected_index=None, domain="pipe"):
        self.index = index
        self.origin = tuple(origin)
        self.direction = tuple(direction)       # unit vector pointing OUT of the part
        self.size = size                        # display size, e.g. 3/4"
        self.joint_type = joint_type or ""      # Press, Solder, Flange, ...
        self.connected_part_id = connected_part_id
        self.connected_index = connected_index
        self.domain = domain

    @property
    def is_connected(self):
        return self.connected_part_id is not None

    def key(self, part_id):
        return (part_id, self.index)

    def to_dict(self):
        return {
            "index": self.index,
            "origin": list(self.origin),
            "direction": list(self.direction),
            "size": self.size,
            "joint_type": self.joint_type,
            "connected_part_id": self.connected_part_id,
            "connected_index": self.connected_index,
        }


class PartData(object):
    """One fabrication part (straight, fitting, in-line valve, ...)."""

    def __init__(self, element_id, category="OST_FabricationPipework", is_straight=False,
                 is_hanger=False, service_abbrev="", service_name="", description="",
                 product_code="", size="", material="", length_ft=0.0,
                 connectors=None, bbox=None, level_name="", owner="", editable=True,
                 existing_spool_id="", existing_item_number=None, insulation="",
                 center=None):
        self.element_id = int(element_id)
        self.category = category
        self.is_straight = bool(is_straight)
        self.is_hanger = bool(is_hanger)
        self.service_abbrev = service_abbrev or ""
        self.service_name = service_name or ""
        self.description = description or ""
        self.product_code = product_code or ""
        self.size = size or ""
        self.material = material or ""
        self.length_ft = float(length_ft or 0.0)
        self.connectors = list(connectors or [])
        self.bbox = bbox                        # ((xmin,ymin,zmin),(xmax,ymax,zmax))
        self.level_name = level_name or ""
        self.owner = owner or ""                # worksharing owner, "" if none
        self.editable = bool(editable)
        self.existing_spool_id = existing_spool_id or ""
        self.existing_item_number = existing_item_number
        self.insulation = insulation or ""
        self._center = tuple(center) if center else None

    @property
    def center(self):
        if self._center:
            return self._center
        if self.bbox:
            from .geometry import bbox_center
            return bbox_center(self.bbox)
        if self.connectors:
            from .geometry import midpoint
            pts = [c.origin for c in self.connectors]
            acc = pts[0]
            for p in pts[1:]:
                acc = midpoint(acc, p)
            return acc
        return (0.0, 0.0, 0.0)

    @property
    def sort_key(self):
        c = self.center
        return (round(c[0], 3), round(c[1], 3), round(c[2], 3), self.element_id)

    def connector(self, index):
        for c in self.connectors:
            if c.index == index:
                return c
        return None

    def to_dict(self):
        return {
            "element_id": self.element_id,
            "category": self.category,
            "is_straight": self.is_straight,
            "service_abbrev": self.service_abbrev,
            "description": self.description,
            "product_code": self.product_code,
            "size": self.size,
            "material": self.material,
            "length_ft": self.length_ft,
            "level_name": self.level_name,
            "owner": self.owner,
            "connectors": [c.to_dict() for c in self.connectors],
        }


class FieldJointMark(object):
    """A placed field-joint / field-weld symbol."""

    def __init__(self, element_id, point, family_name="", type_name=""):
        self.element_id = int(element_id)
        self.point = tuple(point)
        self.family_name = family_name or ""
        self.type_name = type_name or ""
        self.snapped_joint = None    # JointData once matched
        self.snap_distance = None

    def to_dict(self):
        return {
            "element_id": self.element_id,
            "point": list(self.point),
            "family_name": self.family_name,
            "snapped": self.snapped_joint.key if self.snapped_joint else None,
            "snap_distance_ft": self.snap_distance,
        }


class JointData(object):
    """A connection between two connectors (an edge of the graph)."""

    SHOP = "SHOP"
    FIELD = "FIELD"
    BOUNDARY = "BOUNDARY"   # one side excluded (flange / equipment / out of scope)
    OPEN = "OPEN"           # unconnected end

    def __init__(self, part_a, index_a, part_b=None, index_b=None, point=None,
                 joint_type="", size="", kind=SHOP):
        self.part_a = part_a
        self.index_a = index_a
        self.part_b = part_b
        self.index_b = index_b
        self.point = tuple(point) if point else None
        self.joint_type = joint_type or ""
        self.size = size or ""
        self.kind = kind
        self.number = None          # J1, J2 ... within a spool
        self.field_mark_id = None
        self.boundary_reason = ""
        self.partner_spool = ""     # for FIELD joints: spool on the other side

    @property
    def key(self):
        a = (self.part_a, self.index_a)
        b = (self.part_b, self.index_b) if self.part_b is not None else (None, None)
        return tuple(sorted([a, b]))

    def other(self, part_id):
        return self.part_b if part_id == self.part_a else self.part_a

    def touches(self, part_id):
        return part_id in (self.part_a, self.part_b)

    def to_dict(self):
        return {
            "number": self.number,
            "kind": self.kind,
            "joint_type": self.joint_type,
            "size": self.size,
            "part_a": self.part_a,
            "part_b": self.part_b,
            "point": list(self.point) if self.point else None,
            "partner_spool": self.partner_spool,
            "boundary_reason": self.boundary_reason,
        }


class BomRow(object):
    def __init__(self, item, qty, size, description, material, length_ft, end_prep, part_no, element_ids):
        self.item = item
        self.qty = qty
        self.size = size
        self.description = description
        self.material = material
        self.length_ft = length_ft
        self.end_prep = end_prep
        self.part_no = part_no
        self.element_ids = list(element_ids)

    def to_dict(self):
        return {
            "item": self.item, "qty": self.qty, "size": self.size,
            "description": self.description, "material": self.material,
            "length_ft": self.length_ft, "end_prep": self.end_prep,
            "part_no": self.part_no, "element_ids": list(self.element_ids),
        }


class CutRow(object):
    def __init__(self, item, qty, size, cut_length_ft, end_a, end_b, joint_a, joint_b, element_ids):
        self.item = item
        self.qty = qty
        self.size = size
        self.cut_length_ft = cut_length_ft
        self.end_a = end_a
        self.end_b = end_b
        self.joint_a = joint_a
        self.joint_b = joint_b
        self.element_ids = list(element_ids)

    def to_dict(self):
        return {
            "item": self.item, "qty": self.qty, "size": self.size,
            "cut_length_ft": self.cut_length_ft, "end_a": self.end_a, "end_b": self.end_b,
            "joint_a": self.joint_a, "joint_b": self.joint_b, "element_ids": list(self.element_ids),
        }


class ViewPlan(object):
    """One view the sheet needs."""

    def __init__(self, kind, side="", scale=48, slot=None, right=None, up=None, view_dir=None):
        self.kind = kind            # ISO | PLAN | ELEV
        self.side = side            # FRONT RIGHT BACK LEFT BOTTOM for ELEV
        self.scale = scale          # 1:N
        self.slot = slot            # (x, y, w, h) paper inches
        self.right = right          # world unit vector shown as +X on paper
        self.up = up                # world unit vector shown as +Y on paper
        self.view_dir = view_dir    # world unit vector from viewer INTO the scene
        self.dimensions = []        # DimensionIntent list
        self.name = ""

    @property
    def label(self):
        return self.kind if self.kind != "ELEV" else "ELEV-{}".format(self.side)

    def to_dict(self):
        return {
            "kind": self.kind, "side": self.side, "scale": self.scale, "slot": self.slot,
            "name": self.name, "dimensions": [d.to_dict() for d in self.dimensions],
        }


class DimensionIntent(object):
    """A dimension string to draw in one view: ordered points along an axis."""

    END_TO_CENTER = "END-CENTER"
    CENTER_TO_CENTER = "CENTER-CENTER"
    FACE_TO_FACE = "FACE-FACE"
    FACE_TO_CENTER = "FACE-CENTER"
    OVERALL = "OVERALL"

    def __init__(self, axis, points, offset_ft, kinds, refs):
        self.axis = tuple(axis)       # world unit vector the string runs along
        self.points = [tuple(p) for p in points]
        self.offset_ft = offset_ft    # perpendicular offset of the dimension line (world ft)
        self.kinds = list(kinds)      # kind per segment, len(points)-1
        self.refs = list(refs)        # DimRef per point

    def to_dict(self):
        return {
            "axis": list(self.axis), "points": [list(p) for p in self.points],
            "offset_ft": self.offset_ft, "kinds": list(self.kinds),
            "refs": [r.to_dict() for r in self.refs],
        }


class DimRef(object):
    """What a dimension point refers to so the adapter can find a Revit reference."""

    CENTER = "CENTER"     # fitting center: adapter uses a hidden reference plane
    END = "END"           # straight end face at a connector
    FACE = "FACE"         # fitting face at an open / boundary connector

    def __init__(self, kind, part_id, connector_index=None, point=None):
        self.kind = kind
        self.part_id = part_id
        self.connector_index = connector_index
        self.point = tuple(point) if point else None

    def to_dict(self):
        return {"kind": self.kind, "part_id": self.part_id,
                "connector_index": self.connector_index,
                "point": list(self.point) if self.point else None}


class SpoolPlan(object):
    """Everything needed to build (or refresh) one spool sheet."""

    def __init__(self, spool_id, name, parts, joints):
        self.spool_id = spool_id
        self.name = name
        self.parts = list(parts)          # PartData members
        self.joints = list(joints)        # JointData incl. FIELD/BOUNDARY edges on this spool
        self.item_numbers = {}            # element_id -> item number
        self.bom = []                     # BomRow
        self.cut_list = []                # CutRow
        self.views = []                   # ViewPlan
        self.sheet_number = ""
        self.sheet_name = ""
        self.warnings = []
        self.bbox = None
        self.service_abbrev = ""
        self.level_name = ""
        self.is_existing = False

    @property
    def element_ids(self):
        return [p.element_id for p in self.parts]

    def to_dict(self):
        return {
            "spool_id": self.spool_id,
            "name": self.name,
            "sheet_number": self.sheet_number,
            "sheet_name": self.sheet_name,
            "service": self.service_abbrev,
            "level": self.level_name,
            "is_existing": self.is_existing,
            "part_count": len(self.parts),
            "element_ids": self.element_ids,
            "item_numbers": dict((str(k), v) for k, v in self.item_numbers.items()),
            "bom": [r.to_dict() for r in self.bom],
            "cut_list": [r.to_dict() for r in self.cut_list],
            "joints": [j.to_dict() for j in self.joints],
            "views": [v.to_dict() for v in self.views],
            "bbox": [list(self.bbox[0]), list(self.bbox[1])] if self.bbox else None,
            "warnings": list(self.warnings),
        }
