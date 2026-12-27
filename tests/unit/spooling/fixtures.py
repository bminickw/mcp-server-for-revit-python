# -*- coding: utf-8 -*-
"""Synthetic copper domestic-water runs for spooling tests.

Builder keeps connector bookkeeping honest: ``connect(a, ia, b, ib)``
wires both sides so build_joints sees a symmetric graph like Revit does.
"""
from revit_mcp.spooling.model import ConnectorData, FieldJointMark, PartData

PIPE_RADIUS = 0.05   # ~1-1/4" OD copper, in feet


class RunBuilder(object):
    def __init__(self):
        self.parts = []
        self.marks = []
        self._next_id = 1000

    def _id(self):
        self._next_id += 1
        return self._next_id

    def straight(self, a, b, service="DCW", size='1"', joint="Press", level="LEVEL 01", **kw):
        eid = self._id()
        d = tuple(bi - ai for ai, bi in zip(a, b))
        n = sum(c * c for c in d) ** 0.5
        u = tuple(c / n for c in d)
        bbox = (tuple(min(ai, bi) - PIPE_RADIUS for ai, bi in zip(a, b)),
                tuple(max(ai, bi) + PIPE_RADIUS for ai, bi in zip(a, b)))
        part = PartData(eid, is_straight=True, service_abbrev=service, service_name="Domestic Cold Water",
                        description="Copper Tube Type L", product_code="CU-L-{}".format(size.strip('"')),
                        size=size, material="Copper", length_ft=n, level_name=level, bbox=bbox,
                        connectors=[
                            ConnectorData(0, a, tuple(-c for c in u), size=size, joint_type=joint),
                            ConnectorData(1, b, u, size=size, joint_type=joint),
                        ], **kw)
        self.parts.append(part)
        return part

    def fitting(self, center, dirs, desc="90 Elbow", service="DCW", size='1"', joint="Press",
                level="LEVEL 01", material="Copper", category="OST_FabricationPipework", leg=0.15, **kw):
        """Fitting at ``center`` with one connector per outward direction in dirs."""
        eid = self._id()
        conns = []
        pts = [center]
        for i, d in enumerate(dirs):
            n = sum(c * c for c in d) ** 0.5
            u = tuple(c / n for c in d)
            origin = tuple(ci + ui * leg for ci, ui in zip(center, u))
            pts.append(origin)
            conns.append(ConnectorData(i, origin, u, size=size, joint_type=joint))
        bbox = (tuple(min(p[i] for p in pts) - PIPE_RADIUS for i in range(3)),
                tuple(max(p[i] for p in pts) + PIPE_RADIUS for i in range(3)))
        part = PartData(eid, is_straight=False, service_abbrev=service, description=desc,
                        product_code="{}-{}".format(desc.replace(" ", ""), size.strip('"')), size=size,
                        material=material, length_ft=0.0, level_name=level, bbox=bbox,
                        connectors=conns, category=category, center=center, **kw)
        self.parts.append(part)
        return part

    def hanger(self, point):
        eid = self._id()
        part = PartData(eid, category="OST_FabricationHangers", is_hanger=True, description="Clevis Hanger",
                        material="Steel", bbox=(tuple(c - 0.1 for c in point), tuple(c + 0.1 for c in point)),
                        connectors=[], center=point)
        self.parts.append(part)
        return part

    def connect(self, a, ia, b, ib):
        ca, cb = a.connector(ia), b.connector(ib)
        ca.connected_part_id, ca.connected_index = b.element_id, ib
        cb.connected_part_id, cb.connected_index = a.element_id, ia

    def field_mark(self, point, family="Field Joint Symbol"):
        mark = FieldJointMark(self._id(), point, family_name=family)
        self.marks.append(mark)
        return mark

    def by_id(self):
        return dict((p.element_id, p) for p in self.parts)


def simple_l_run():
    """10 ft horizontal straight -> elbow -> 6 ft riser. One spool, no field joints."""
    b = RunBuilder()
    s1 = b.straight((0, 0, 10), (9.85, 0, 10))
    el = b.fitting((10, 0, 10), [(-1, 0, 0), (0, 0, 1)])
    s2 = b.straight((10, 0, 10.15), (10, 0, 16))
    b.connect(s1, 1, el, 0)
    b.connect(el, 1, s2, 0)
    return b, [s1, el, s2]


def main_with_tee_and_field_joint():
    """Horizontal main with a coupling marked as a field joint, a tee with a
    branch, a hanger (excluded) and a flanged valve (excluded) on the branch.

    Expected: two spools split at the field joint; valve is a boundary.
    """
    b = RunBuilder()
    # main run along +X at z=10, y=0
    s1 = b.straight((0, 0, 10), (19.85, 0, 10))
    cp = b.fitting((20, 0, 10), [(-1, 0, 0), (1, 0, 0)], desc="Coupling", leg=0.15)
    s2 = b.straight((20.15, 0, 10), (29.85, 0, 10))
    tee = b.fitting((30, 0, 10), [(-1, 0, 0), (1, 0, 0), (0, 1, 0)], desc="Tee")
    s3 = b.straight((30.15, 0, 10), (39.85, 0, 10))
    cap = b.fitting((40, 0, 10), [(-1, 0, 0)], desc="Cap", leg=0.15)
    # branch along +Y
    s4 = b.straight((30, 0.15, 10), (30, 4.85, 10))
    valve = b.fitting((30, 5.5, 10), [(0, -1, 0), (0, 1, 0)], desc="Butterfly Valve Flanged",
                      joint="Flanged", leg=0.65)
    s5 = b.straight((30, 6.15, 10), (30, 10, 10))
    hanger = b.hanger((10, 0, 10.5))

    b.connect(s1, 1, cp, 0)
    b.connect(cp, 1, s2, 0)
    b.connect(s2, 1, tee, 0)
    b.connect(tee, 1, s3, 0)
    b.connect(s3, 1, cap, 0)
    b.connect(tee, 2, s4, 0)
    b.connect(s4, 1, valve, 0)
    b.connect(valve, 1, s5, 0)
    # field joint at the coupling's downstream joint (between cp and s2)
    b.field_mark((20.15, 0, 10))
    return b, {"s1": s1, "cp": cp, "s2": s2, "tee": tee, "s3": s3, "cap": cap,
               "s4": s4, "valve": valve, "s5": s5, "hanger": hanger}
