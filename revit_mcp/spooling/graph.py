# -*- coding: UTF-8 -*-
"""
Connectivity graph over fabrication parts and segmentation into spools.

Pipeline:
    classify(parts, config)          -> in-scope part ids, excluded {id: reason}
    build_joints(parts)              -> JointData for every connector pair / open end
    snap_field_marks(marks, joints)  -> marks FIELD joints, returns warnings
    segment(parts, joints, scope)    -> list of part-id sets (one per spool)
"""
from __future__ import division

from .geometry import distance, midpoint
from .model import JointData


# ----------------------------------------------------------------------
# Scope / exclusions
# ----------------------------------------------------------------------

def _contains_any(text, keywords):
    text = (text or "").lower()
    for kw in keywords:
        if kw.lower() in text:
            return True
    return False


def exclusion_reason(part, config):
    """Return a short reason string if the part must be excluded, else ''."""
    if part.is_hanger or part.category == "OST_FabricationHangers":
        return "hanger"
    if part.category in config.excluded_categories:
        return "category {}".format(part.category)
    # flanged valve: product looks like a valve AND has a flange connector
    if _contains_any(part.description, config.exclude_product_keywords):
        for c in part.connectors:
            if _contains_any(c.joint_type, config.flange_connector_keywords):
                return "flanged valve"
    if config.material_keywords and not _contains_any(part.material, config.material_keywords):
        return "material '{}' out of scope".format(part.material or "?")
    if config.service_abbreviations and part.service_abbrev not in config.service_abbreviations:
        return "service '{}' out of scope".format(part.service_abbrev or "?")
    return ""


def classify(parts, config):
    """Split parts into (in_scope_ids:set, excluded:{id: reason})."""
    in_scope = set()
    excluded = {}
    for part in parts:
        reason = exclusion_reason(part, config)
        if reason:
            excluded[part.element_id] = reason
        else:
            in_scope.add(part.element_id)
    return in_scope, excluded


# ----------------------------------------------------------------------
# Joints
# ----------------------------------------------------------------------

def _joint_type(ca, cb):
    """Prefer a named joint type; press/solder detection is by connector name."""
    for c in (ca, cb):
        if c is not None and c.joint_type:
            return c.joint_type
    return ""


def build_joints(parts):
    """Create one JointData per connected connector pair, plus OPEN ends.

    Connections are taken from each connector's connected_part_id and
    deduplicated so A->B and B->A yield a single joint.
    """
    by_id = dict((p.element_id, p) for p in parts)
    seen = set()
    joints = []
    for part in sorted(parts, key=lambda p: p.sort_key):
        for conn in part.connectors:
            if conn.is_connected:
                other = by_id.get(conn.connected_part_id)
                other_conn = other.connector(conn.connected_index) if other else None
                if other is None:
                    # connected to something we did not load (e.g. native pipe)
                    joint = JointData(part.element_id, conn.index, None, None,
                                      point=conn.origin, joint_type=conn.joint_type,
                                      size=conn.size, kind=JointData.BOUNDARY)
                    joint.boundary_reason = "connected element not loaded"
                    key = joint.key
                else:
                    key = tuple(sorted([(part.element_id, conn.index),
                                        (other.element_id, conn.connected_index)]))
                    if key in seen:
                        continue
                    pt = midpoint(conn.origin, other_conn.origin) if other_conn else conn.origin
                    joint = JointData(part.element_id, conn.index, other.element_id,
                                      conn.connected_index, point=pt,
                                      joint_type=_joint_type(conn, other_conn),
                                      size=conn.size or (other_conn.size if other_conn else ""),
                                      kind=JointData.SHOP)
                seen.add(key)
                joints.append(joint)
            else:
                joint = JointData(part.element_id, conn.index, None, None,
                                  point=conn.origin, joint_type=conn.joint_type,
                                  size=conn.size, kind=JointData.OPEN)
                joints.append(joint)
    return joints


def apply_scope(joints, in_scope, excluded):
    """Turn joints that cross into excluded parts into BOUNDARY joints."""
    for joint in joints:
        if joint.kind != JointData.SHOP:
            continue
        a_in = joint.part_a in in_scope
        b_in = joint.part_b in in_scope
        if a_in and b_in:
            continue
        if not a_in and not b_in:
            joint.kind = "IGNORED"
            continue
        # exactly one side in scope: make the in-scope side part_a
        if not a_in:
            joint.part_a, joint.part_b = joint.part_b, joint.part_a
            joint.index_a, joint.index_b = joint.index_b, joint.index_a
        joint.kind = JointData.BOUNDARY
        joint.boundary_reason = excluded.get(joint.part_b, "out of scope")
    return joints


# ----------------------------------------------------------------------
# Field joints
# ----------------------------------------------------------------------

def snap_field_marks(marks, joints, config):
    """Match each field-joint symbol to the nearest SHOP joint.

    Returns a list of warning strings. With field_joint_strict the mark is
    left unsnapped when farther than the tolerance; otherwise it snaps and
    a warning is recorded.
    """
    warnings = []
    tol = float(config.field_joint_snap_tolerance_ft)
    candidates = [j for j in joints if j.kind == JointData.SHOP and j.point is not None]
    for mark in marks:
        best = None
        best_d = None
        for joint in candidates:
            d = distance(mark.point, joint.point)
            if best_d is None or d < best_d:
                best, best_d = joint, d
        if best is None:
            warnings.append("Field joint symbol {} has no shop joint to snap to".format(mark.element_id))
            continue
        if best_d > tol:
            msg = ("Field joint symbol {} is {:.2f} in from the nearest joint "
                   "(tolerance {:.2f} in)").format(mark.element_id, best_d * 12.0, tol * 12.0)
            if config.field_joint_strict:
                warnings.append(msg + "; rejected (strict mode)")
                continue
            warnings.append(msg + "; snapped anyway")
        if best.kind == JointData.FIELD and best.field_mark_id != mark.element_id:
            warnings.append("Field joint symbols {} and {} mark the same joint".format(
                best.field_mark_id, mark.element_id))
        best.kind = JointData.FIELD
        best.field_mark_id = mark.element_id
        mark.snapped_joint = best
        mark.snap_distance = best_d
    return warnings


# ----------------------------------------------------------------------
# Segmentation
# ----------------------------------------------------------------------

def segment(in_scope, joints):
    """Connected components over SHOP joints only -> list of sorted id lists.

    FIELD and BOUNDARY joints do not connect; they are the cuts.
    """
    adjacency = dict((pid, set()) for pid in in_scope)
    for joint in joints:
        if joint.kind != JointData.SHOP:
            continue
        if joint.part_a in adjacency and joint.part_b in adjacency:
            adjacency[joint.part_a].add(joint.part_b)
            adjacency[joint.part_b].add(joint.part_a)
    seen = set()
    components = []
    for start in sorted(adjacency):
        if start in seen:
            continue
        stack = [start]
        comp = []
        seen.add(start)
        while stack:
            node = stack.pop()
            comp.append(node)
            for nxt in adjacency[node]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        components.append(sorted(comp))
    return components


def joints_for(component, joints):
    """All non-ignored joints touching any part in the component."""
    ids = set(component)
    out = []
    for joint in joints:
        if joint.kind == "IGNORED":
            continue
        if joint.part_a in ids or (joint.part_b is not None and joint.part_b in ids):
            out.append(joint)
    return out


def ordered_traversal(component, joints, parts_by_id):
    """Deterministic BFS order of parts starting at the lowest sort_key.

    Used for item numbering and joint numbering so re-runs on an
    unchanged spool produce identical numbers.
    """
    ids = set(component)
    adjacency = dict((pid, []) for pid in component)
    for joint in joints:
        if joint.kind != JointData.SHOP:
            continue
        if joint.part_a in ids and joint.part_b in ids:
            adjacency[joint.part_a].append(joint.part_b)
            adjacency[joint.part_b].append(joint.part_a)
    start = min(component, key=lambda pid: parts_by_id[pid].sort_key)
    order = []
    seen = set([start])
    queue = [start]
    while queue:
        node = queue.pop(0)
        order.append(node)
        for nxt in sorted(adjacency[node], key=lambda pid: parts_by_id[pid].sort_key):
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    # disconnected leftovers (should not happen inside a component)
    for pid in sorted(component, key=lambda pid: parts_by_id[pid].sort_key):
        if pid not in seen:
            order.append(pid)
    return order
