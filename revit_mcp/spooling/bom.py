# -*- coding: UTF-8 -*-
"""
Item (tag) numbering, bill of materials, cut list and joint schedule.

Numbering rules (owner decisions):
  * Tags restart at 1 for every spool.
  * Identical items (same product code / description, size and, for
    straights, cut length) share one item number and are counted.
  * On re-run, a group keeps the lowest item number its members already
    carry; new groups append after the current maximum. Removed parts
    leave gaps. ``renumber=True`` throws that away and numbers 1..N.
"""
from __future__ import division

import re

from .geometry import feet_to_fraction_string
from .graph import ordered_traversal
from .model import BomRow, CutRow, JointData


def _rounded_length(length_ft, rounding_in):
    steps = round(length_ft * 12.0 / rounding_in)
    return steps * rounding_in / 12.0


def item_key(part, config):
    """Grouping key for identical items."""
    ident = part.product_code or part.description
    if part.is_straight:
        return ("S", ident, part.size, _rounded_length(part.length_ft, config.length_rounding_in))
    return ("F", ident, part.size, 0.0)


def assign_item_numbers(component, joints, parts_by_id, config, renumber=False):
    """Return {element_id: item_number} for the parts of one component."""
    order = ordered_traversal(component, joints, parts_by_id)
    groups = []           # list of (key, [element ids]) in traversal order
    index_of = {}
    for pid in order:
        part = parts_by_id[pid]
        key = item_key(part, config) if config.group_identical_items else ("U", pid)
        if key not in index_of:
            index_of[key] = len(groups)
            groups.append((key, []))
        groups[index_of[key]][1].append(pid)

    numbers = {}
    used = set()
    pending = []
    if not renumber:
        for key, members in groups:
            existing = [parts_by_id[pid].existing_item_number for pid in members
                        if parts_by_id[pid].existing_item_number]
            if existing:
                candidate = min(existing)
                if candidate in used:
                    pending.append(members)
                    continue
                used.add(candidate)
                for pid in members:
                    numbers[pid] = candidate
            else:
                pending.append(members)
    else:
        pending = [members for _, members in groups]

    next_number = (max(used) + 1) if used else 1
    for members in pending:
        while next_number in used:
            next_number += 1
        used.add(next_number)
        for pid in members:
            numbers[pid] = next_number
        next_number += 1
    return numbers


def _end_preps(part, joints_by_part):
    """Joint type at each connector, in connector order."""
    preps = []
    for conn in part.connectors:
        label = conn.joint_type or ""
        for joint in joints_by_part.get(part.element_id, []):
            if (joint.part_a == part.element_id and joint.index_a == conn.index) or \
               (joint.part_b == part.element_id and joint.index_b == conn.index):
                label = joint.joint_type or label
                break
        preps.append(label or "-")
    return preps


def _joints_by_part(joints):
    out = {}
    for joint in joints:
        for pid in (joint.part_a, joint.part_b):
            if pid is not None:
                out.setdefault(pid, []).append(joint)
    return out


def _joint_label_at(part_id, conn_index, joints_by_part):
    for joint in joints_by_part.get(part_id, []):
        if (joint.part_a == part_id and joint.index_a == conn_index) or \
           (joint.part_b == part_id and joint.index_b == conn_index):
            if joint.kind == JointData.OPEN:
                return "OPEN"
            return joint.number or joint.kind
    return "-"


def build_bom(component, numbers, joints, parts_by_id, config):
    """BomRow list ordered by item number."""
    jbp = _joints_by_part(joints)
    rows = {}
    for pid in component:
        part = parts_by_id[pid]
        item = numbers[pid]
        if item not in rows:
            preps = _end_preps(part, jbp)
            rows[item] = BomRow(
                item=item, qty=0, size=part.size,
                description=part.description,
                material=part.material,
                length_ft=_rounded_length(part.length_ft, config.length_rounding_in) if part.is_straight else 0.0,
                end_prep=" / ".join(sorted(set(preps))) if preps else "-",
                part_no=part.product_code,
                element_ids=[])
        rows[item].qty += 1
        rows[item].element_ids.append(pid)
    return [rows[k] for k in sorted(rows)]


def build_cut_list(component, numbers, joints, parts_by_id, config):
    """CutRow list for straights only, grouped by item number.

    Joint ids are given per end; when several identical straights share
    an item the joint columns list each straight's joints separated by ','.
    """
    jbp = _joints_by_part(joints)
    rows = {}
    for pid in component:
        part = parts_by_id[pid]
        if not part.is_straight:
            continue
        item = numbers[pid]
        conns = sorted(part.connectors, key=lambda c: c.index)
        end_a = conns[0] if conns else None
        end_b = conns[1] if len(conns) > 1 else None
        ja = _joint_label_at(pid, end_a.index, jbp) if end_a else "-"
        jb = _joint_label_at(pid, end_b.index, jbp) if end_b else "-"
        if item not in rows:
            rows[item] = CutRow(
                item=item, qty=0, size=part.size,
                cut_length_ft=_rounded_length(part.length_ft, config.length_rounding_in),
                end_a=(end_a.joint_type if end_a and end_a.joint_type else "-"),
                end_b=(end_b.joint_type if end_b and end_b.joint_type else "-"),
                joint_a=[], joint_b=[], element_ids=[])
        row = rows[item]
        row.qty += 1
        row.joint_a.append(str(ja))
        row.joint_b.append(str(jb))
        row.element_ids.append(pid)
    out = []
    for key in sorted(rows):
        row = rows[key]
        row.joint_a = ",".join(row.joint_a)
        row.joint_b = ",".join(row.joint_b)
        out.append(row)
    return out


def number_joints(component, joints, parts_by_id, config, prefix="J"):
    """Assign J1..Jn to the SHOP and FIELD joints of a component.

    Order follows the part traversal so numbering is stable. BOUNDARY
    joints are numbered after shop/field joints only when
    include_boundary_joints is set; OPEN ends are never numbered.
    """
    order = ordered_traversal(component, joints, parts_by_id)
    rank = dict((pid, i) for i, pid in enumerate(order))
    ids = set(component)

    def joint_rank(joint):
        ranks = [rank.get(p, 10 ** 6) for p in (joint.part_a, joint.part_b) if p in ids]
        return (min(ranks) if ranks else 10 ** 6, max(ranks) if ranks else 10 ** 6,
                joint.index_a or 0)

    primary = [j for j in joints if j.kind in (JointData.SHOP, JointData.FIELD)]
    secondary = [j for j in joints if j.kind == JointData.BOUNDARY] if config.include_boundary_joints else []
    n = 0
    for joint in sorted(primary, key=joint_rank) + sorted(secondary, key=joint_rank):
        n += 1
        joint.number = "{}{}".format(prefix, n)
    return joints


def joint_rows(joints, numbers, spool_name, config):
    """Rows for the joint schedule as plain dicts (column -> value)."""
    rows = []
    numbered = [j for j in joints if j.number is not None]
    numbered.sort(key=lambda j: _joint_sort_key(j.number))
    for joint in numbered:
        item_a = numbers.get(joint.part_a, "-")
        item_b = numbers.get(joint.part_b, "-") if joint.part_b is not None else "-"
        if joint.kind == JointData.FIELD:
            shop_field = "FIELD"
        elif joint.kind == JointData.BOUNDARY:
            shop_field = "FIELD ({})".format(joint.boundary_reason or "boundary")
        else:
            shop_field = "SHOP"
        rows.append({
            "JOINT": joint.number,
            "TYPE": joint.joint_type or "-",
            "SHOP/FIELD": shop_field,
            "SIZE": joint.size or "-",
            "ITEM A": item_a,
            "ITEM B": item_b if item_b != "-" or joint.kind != JointData.FIELD else "-",
            "PARTNER SPOOL": joint.partner_spool or ("-" if joint.kind != JointData.FIELD else "?"),
            "WELDER": "",
            "DATE": "",
        })
    return rows


def _joint_sort_key(label):
    m = re.match(r"([A-Za-z]*)(\d+)", str(label))
    if not m:
        return (str(label), 0)
    return (m.group(1), int(m.group(2)))


def format_length(length_ft, config):
    return feet_to_fraction_string(length_ft, config.length_rounding_in)
