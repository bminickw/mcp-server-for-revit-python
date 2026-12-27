# -*- coding: UTF-8 -*-
"""
Dimension planning.

Dimension points ("nodes") are:
  CENTER  the center of a fitting (where its connector axes meet)
  END     the cut end of a straight at an open, field or boundary joint
  FACE    a fitting face at an open, field or boundary joint, or the
          joint between two straights

Each straight yields one segment between the nodes at its two ends;
each fitting with an open/field/boundary connector yields a segment
from its center to that face. Segments sharing a node along the same
axis are merged into one dimension string. Per orthographic view only
strings whose axis lies in the view plane are drawn, each in its own
row below / beside the spool, plus an overall string per axis when a
view holds more than one string along that axis.

Segment kinds follow the owner's vocabulary: end-to-center,
center-to-center, face-to-face, face-to-center.
"""
from __future__ import division

from .geometry import (closest_point_between_lines, cross, distance, dot, is_parallel,
                       normalize, sub)
from .model import DimRef, DimensionIntent, JointData

IN_PLANE_TOL = 0.05
MIN_SEGMENT_FT = 1.0 / 48.0   # ignore strings shorter than 1/4"


def fitting_center(part):
    """Where the connector axes of a fitting meet."""
    conns = part.connectors
    if not conns:
        return part.center
    if len(conns) == 1:
        return conns[0].origin
    # pick the two connectors whose axes are least parallel (elbow/tee
    # legs); for a coupling / reducer both are collinear and we fall back
    # to the midpoint handled inside closest_point_between_lines
    best = None
    best_score = None
    for i in range(len(conns)):
        for j in range(i + 1, len(conns)):
            score = abs(dot(normalize(conns[i].direction), normalize(conns[j].direction)))
            if best_score is None or score < best_score:
                best, best_score = (conns[i], conns[j]), score
    a, b = best
    return closest_point_between_lines(a.origin, a.direction, b.origin, b.direction)


def _joint_at(joints_by_part, pid, idx):
    for joint in joints_by_part.get(pid, []):
        if (joint.part_a == pid and joint.index_a == idx) or (joint.part_b == pid and joint.index_b == idx):
            return joint
    return None


def build_nodes_and_segments(parts, joints):
    """Return (nodes: {key: (point, DimRef)}, segments: [(key_a, key_b, kind)])."""
    by_id = dict((p.element_id, p) for p in parts)
    jbp = {}
    for joint in joints:
        for pid in (joint.part_a, joint.part_b):
            if pid is not None:
                jbp.setdefault(pid, []).append(joint)

    nodes = {}
    segments = []

    def center_key(part):
        key = ("C", part.element_id)
        if key not in nodes:
            nodes[key] = (fitting_center(part), DimRef(DimRef.CENTER, part.element_id, point=fitting_center(part)))
        return key

    def end_key_for(part, conn):
        """Node key at a straight's connector."""
        joint = _joint_at(jbp, part.element_id, conn.index)
        if joint is None or joint.kind in (JointData.OPEN, JointData.FIELD, JointData.BOUNDARY):
            key = ("E", part.element_id, conn.index)
            if key not in nodes:
                nodes[key] = (conn.origin, DimRef(DimRef.END, part.element_id, conn.index, conn.origin))
            return key
        other = by_id.get(joint.other(part.element_id))
        if other is None:
            key = ("E", part.element_id, conn.index)
            nodes.setdefault(key, (conn.origin, DimRef(DimRef.END, part.element_id, conn.index, conn.origin)))
            return key
        if other.is_straight:
            key = ("J", joint.key)
            if key not in nodes:
                nodes[key] = (joint.point or conn.origin,
                              DimRef(DimRef.FACE, part.element_id, conn.index, joint.point or conn.origin))
            return key
        return center_key(other)

    for part in parts:
        if part.is_straight and len(part.connectors) >= 2:
            c0, c1 = part.connectors[0], part.connectors[1]
            k0 = end_key_for(part, c0)
            k1 = end_key_for(part, c1)
            if k0 != k1:
                segments.append((k0, k1, _kind(nodes[k0][1].kind, nodes[k1][1].kind)))
        elif not part.is_straight:
            for conn in part.connectors:
                joint = _joint_at(jbp, part.element_id, conn.index)
                if joint is not None and joint.kind in (JointData.OPEN, JointData.FIELD, JointData.BOUNDARY):
                    ck = center_key(part)
                    fk = ("F", part.element_id, conn.index)
                    if fk not in nodes:
                        nodes[fk] = (conn.origin, DimRef(DimRef.FACE, part.element_id, conn.index, conn.origin))
                    if distance(nodes[ck][0], conn.origin) > MIN_SEGMENT_FT:
                        segments.append((ck, fk, DimensionIntent.FACE_TO_CENTER))
    return nodes, segments


def _kind(kind_a, kind_b):
    kinds = sorted([kind_a, kind_b])
    if kinds == [DimRef.CENTER, DimRef.CENTER]:
        return DimensionIntent.CENTER_TO_CENTER
    if DimRef.CENTER in kinds:
        other = kinds[0] if kinds[1] == DimRef.CENTER else kinds[1]
        return DimensionIntent.END_TO_CENTER if other == DimRef.END else DimensionIntent.FACE_TO_CENTER
    return DimensionIntent.FACE_TO_FACE


def build_chains(nodes, segments):
    """Merge collinear, node-sharing segments into ordered chains.

    Returns list of dicts: {"axis": unit vec, "keys": [node keys in order],
    "kinds": [segment kinds]}.
    """
    chains = []
    used = [False] * len(segments)
    seg_axis = []
    for ka, kb, _ in segments:
        pa, pb = nodes[ka][0], nodes[kb][0]
        seg_axis.append(normalize(sub(pb, pa)))

    for i, seg in enumerate(segments):
        if used[i] or seg_axis[i] == (0.0, 0.0, 0.0):
            continue
        used[i] = True
        axis = seg_axis[i]
        members = [i]
        changed = True
        while changed:
            changed = False
            keys_in_chain = set()
            for m in members:
                keys_in_chain.add(segments[m][0])
                keys_in_chain.add(segments[m][1])
            for j, other in enumerate(segments):
                if used[j]:
                    continue
                if not is_parallel(seg_axis[j], axis):
                    continue
                if other[0] in keys_in_chain or other[1] in keys_in_chain:
                    # must also be collinear: the shared node lies on the axis by definition
                    used[j] = True
                    members.append(j)
                    changed = True
        # order nodes along axis
        key_set = {}
        for m in members:
            for k in (segments[m][0], segments[m][1]):
                key_set[k] = dot(nodes[k][0], axis)
        ordered = sorted(key_set, key=lambda k: key_set[k])
        kinds = []
        seg_by_pair = {}
        for m in members:
            a, b, kind = segments[m]
            seg_by_pair[frozenset([a, b])] = kind
        for a, b in zip(ordered, ordered[1:]):
            kinds.append(seg_by_pair.get(frozenset([a, b]), DimensionIntent.CENTER_TO_CENTER))
        chains.append({"axis": axis, "keys": ordered, "kinds": kinds})
    return chains


def plan_dimensions(views, parts, joints, bbox, config):
    """Fill ViewPlan.dimensions for every orthographic view."""
    nodes, segments = build_nodes_and_segments(parts, joints)
    chains = build_chains(nodes, segments)
    for view in views:
        if view.kind == "ISO":
            continue
        view.dimensions = _dimensions_for_view(view, chains, nodes, bbox, config)
    return views


def _dimensions_for_view(view, chains, nodes, bbox, config):
    vd = normalize(view.view_dir)
    band_ft = float(config.dimension_band_in) * view.scale / 12.0
    margin = float(config.view_margin_ft) * 0.5
    intents = []
    rows = {}        # perpendicular direction key -> rows used
    per_axis = {}    # axis key -> list of (min, max, perp, side_min)

    for chain in chains:
        axis = chain["axis"]
        if abs(dot(axis, vd)) > IN_PLANE_TOL:
            continue       # not in the view plane
        points = [nodes[k][0] for k in chain["keys"]]
        refs = [nodes[k][1] for k in chain["keys"]]
        if distance(points[0], points[-1]) < MIN_SEGMENT_FT:
            continue
        perp = normalize(cross(vd, axis))
        # choose the side of the spool (along perp) the dimension goes on:
        # the negative side, i.e. below for horizontal strings in an elevation
        perp_key = _axis_key(perp)
        if perp_key[0] == "-":
            perp = tuple(-c for c in perp)
            perp_key = perp_key[1:]
        side_min = min(dot(c, perp) for c in _corners(bbox))
        row = rows.get(perp_key, 0)
        rows[perp_key] = row + 1
        offset = side_min - margin - band_ft * (row + 1)
        intents.append(DimensionIntent(axis, points, offset, chain["kinds"], refs))
        intents[-1].perp = perp
        akey = _axis_key(axis)
        if akey[0] == "-":
            akey = akey[1:]
        per_axis.setdefault(akey, []).append((points, perp, perp_key))

    # overall strings where a view holds more than one chain along an axis
    for akey, entries in per_axis.items():
        if len(entries) < 2:
            continue
        axis = _key_axis(akey)
        all_points = [p for pts, _, _ in entries for p in pts]
        lo = min(all_points, key=lambda p: dot(p, axis))
        hi = max(all_points, key=lambda p: dot(p, axis))
        perp, perp_key = entries[0][1], entries[0][2]
        side_min = min(dot(c, perp) for c in _corners(bbox))
        row = rows.get(perp_key, 0)
        rows[perp_key] = row + 1
        offset = side_min - margin - band_ft * (row + 1)
        intent = DimensionIntent(axis, [lo, hi], offset, [DimensionIntent.OVERALL],
                                 [DimRef(DimRef.CENTER, None, point=lo), DimRef(DimRef.CENTER, None, point=hi)])
        intent.perp = perp
        intents.append(intent)
    return intents


def _corners(bbox):
    (x0, y0, z0), (x1, y1, z1) = bbox
    return [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]


def _axis_key(v):
    """Stable text key for a unit vector, e.g. '+X', '-Z', or rounded components."""
    names = ["X", "Y", "Z"]
    for i, c in enumerate(v):
        if abs(abs(c) - 1.0) < 0.02:
            return ("+" if c > 0 else "-") + names[i]
    return "+" + ",".join("{:.2f}".format(c) for c in v)


def _key_axis(key):
    sign = -1.0 if key.startswith("-") else 1.0
    body = key[1:] if key[0] in "+-" else key
    if body in ("X", "Y", "Z"):
        idx = "XYZ".index(body)
        v = [0.0, 0.0, 0.0]
        v[idx] = sign
        return tuple(v)
    return tuple(sign * float(c) for c in body.split(","))
