# -*- coding: UTF-8 -*-
"""
Orchestrates the pure pipeline: parts + field-joint marks -> SpoolPlans.

    result = analyze(parts, marks, config, level="L-01", sector="01", bundle="02")
    result.spools        list of SpoolPlan
    result.excluded      {element_id: reason}
    result.warnings      model-wide warnings
    result.package_name  bundle / package (sheet) name for M_Package
"""
from __future__ import division

import copy

from . import bom as bom_mod
from . import graph
from . import layout
from . import naming
from .dimensions import plan_dimensions
from .model import JointData, SpoolPlan


class AnalysisResult(object):
    def __init__(self):
        self.spools = []
        self.excluded = {}
        self.warnings = []
        self.marks = []
        self.package_name = ""
        self.level = ""
        self.sector = ""
        self.bundle = ""

    def to_dict(self):
        return {
            "package_name": self.package_name,
            "level": self.level,
            "sector": self.sector,
            "bundle": self.bundle,
            "spool_count": len(self.spools),
            "spools": [s.to_dict() for s in self.spools],
            "excluded": dict((str(k), v) for k, v in self.excluded.items()),
            "field_joint_marks": [m.to_dict() for m in self.marks],
            "warnings": list(self.warnings),
        }

    def summary(self):
        lines = ["Package {}: {} spool(s)".format(self.package_name, len(self.spools))]
        for spool in self.spools:
            flag = "existing" if spool.is_existing else "new"
            lines.append("  {} [{}] {} parts, {} items, {} joints, views: {}".format(
                spool.name, flag, len(spool.parts), len(spool.bom),
                len([j for j in spool.joints if j.number]),
                ", ".join(v.label for v in spool.views)))
            for w in spool.warnings:
                lines.append("    ! " + w)
        if self.excluded:
            lines.append("  excluded {} element(s)".format(len(self.excluded)))
        for w in self.warnings:
            lines.append("  ! " + w)
        return "\n".join(lines)


def analyze(parts, marks, config, level=None, sector="01", bundle="01",
            renumber=False, existing_spool_ids=None):
    result = AnalysisResult()
    result.marks = list(marks)
    parts_by_id = dict((p.element_id, p) for p in parts)

    in_scope, excluded = graph.classify(parts, config)
    result.excluded = excluded
    if not in_scope:
        result.warnings.append("No in-scope fabrication parts found")
        return result

    joints = graph.build_joints(parts)
    graph.apply_scope(joints, in_scope, excluded)
    result.warnings.extend(graph.snap_field_marks(marks, joints, config))

    components = graph.segment(in_scope, joints)
    names, name_warnings = naming.assign_spool_names(
        components, parts_by_id, config, level=level, sector=sector, bundle=bundle,
        existing=existing_spool_ids)
    result.warnings.extend(name_warnings)

    part_to_spool = {}
    for idx, comp in enumerate(components):
        for pid in comp:
            part_to_spool[pid] = names[idx][0]

    services = [parts_by_id[pid].service_abbrev for comp in components for pid in comp]
    lvl = level or naming.level_code(naming._majority([parts_by_id[pid].level_name for comp in components for pid in comp]))
    result.level, result.sector, result.bundle = lvl, sector, bundle
    result.package_name = naming.sheet_name(config, lvl, naming.system_code(services), sector, bundle)

    for idx, comp in enumerate(components):
        spool_id, is_existing = names[idx]
        # FIELD joints are shared by the two spools they separate; give each
        # spool its own copy so numbering and partner names do not collide.
        spool_joints = []
        comp_set = set(comp)
        for joint in graph.joints_for(comp, joints):
            if joint.kind == JointData.FIELD:
                joint = copy.copy(joint)
                other = joint.part_b if joint.part_a in comp_set else joint.part_a
                joint.partner_spool = part_to_spool.get(other, "")
                if joint.part_a not in comp_set:
                    # keep this spool's part on the A side
                    joint.part_a, joint.part_b = joint.part_b, joint.part_a
                    joint.index_a, joint.index_b = joint.index_b, joint.index_a
            spool_joints.append(joint)
        plan = SpoolPlan(spool_id, spool_id, [parts_by_id[pid] for pid in comp], spool_joints)
        plan.is_existing = is_existing
        plan.sheet_number = naming.format_template(config.sheet_number_template, spool=spool_id)
        plan.sheet_name = naming.format_template(config.sheet_title_template, spool=spool_id)
        plan.service_abbrev = naming._majority([p.service_abbrev for p in plan.parts])
        plan.level_name = naming._majority([p.level_name for p in plan.parts])

        bom_mod.number_joints(comp, spool_joints, parts_by_id, config)
        plan.item_numbers = bom_mod.assign_item_numbers(comp, spool_joints, parts_by_id, config, renumber=renumber)
        plan.bom = bom_mod.build_bom(comp, plan.item_numbers, spool_joints, parts_by_id, config)
        plan.cut_list = bom_mod.build_cut_list(comp, plan.item_numbers, spool_joints, parts_by_id, config)
        plan.joint_rows = bom_mod.joint_rows(spool_joints, plan.item_numbers, spool_id, config)

        plan.bbox = layout.spool_bbox(plan.parts)
        if plan.bbox is not None:
            views, lw, _ = layout.plan_layout(plan.parts, plan.bbox, config)
            plan.warnings.extend(lw)
            for view in views:
                view.name = naming.view_name(config, view.kind, spool_id, view.side)
            plan.views = plan_dimensions(views, plan.parts, spool_joints, plan.bbox, config)
        else:
            plan.warnings.append("No geometry (bounding boxes) for this spool; views skipped")

        for part in plan.parts:
            if part.is_straight and part.length_ft > float(config.max_straight_length_ft) + 1e-6:
                plan.warnings.append("Straight {} is {:.2f} ft, over the {} ft stock length".format(
                    part.element_id, part.length_ft, config.max_straight_length_ft))
            if not part.editable:
                plan.warnings.append("Element {} is owned by {}; parameters cannot be written".format(
                    part.element_id, part.owner or "another user"))
        result.spools.append(plan)

    result.spools.sort(key=lambda s: s.name)
    return result
