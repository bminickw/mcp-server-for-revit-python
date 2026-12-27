# -*- coding: utf-8 -*-
from revit_mcp.spooling import graph
from revit_mcp.spooling.config import SpoolConfig
from revit_mcp.spooling.model import JointData
from .fixtures import main_with_tee_and_field_joint, simple_l_run


def test_classify_excludes_hanger_and_flanged_valve():
    b, d = main_with_tee_and_field_joint()
    in_scope, excluded = graph.classify(b.parts, SpoolConfig())
    assert d["hanger"].element_id in excluded and excluded[d["hanger"].element_id] == "hanger"
    assert excluded[d["valve"].element_id] == "flanged valve"
    assert d["s1"].element_id in in_scope and d["tee"].element_id in in_scope


def test_material_scope():
    b, parts = simple_l_run()
    parts[1].material = "PVC"
    in_scope, excluded = graph.classify(b.parts, SpoolConfig())
    assert parts[1].element_id in excluded
    assert "material" in excluded[parts[1].element_id]
    # empty keyword list means any material
    in_scope2, excluded2 = graph.classify(b.parts, SpoolConfig({"material_keywords": []}))
    assert not excluded2


def test_build_joints_dedupes_and_marks_open_ends():
    b, parts = simple_l_run()
    joints = graph.build_joints(b.parts)
    shop = [j for j in joints if j.kind == JointData.SHOP]
    open_ends = [j for j in joints if j.kind == JointData.OPEN]
    assert len(shop) == 2
    assert len(open_ends) == 2
    assert all(j.joint_type == "Press" for j in shop)


def test_field_mark_snaps_and_splits():
    b, d = main_with_tee_and_field_joint()
    cfg = SpoolConfig()
    in_scope, excluded = graph.classify(b.parts, cfg)
    joints = graph.build_joints(b.parts)
    graph.apply_scope(joints, in_scope, excluded)
    warnings = graph.snap_field_marks(b.marks, joints, cfg)
    assert warnings == []
    field = [j for j in joints if j.kind == JointData.FIELD]
    assert len(field) == 1
    assert set([field[0].part_a, field[0].part_b]) == set([d["cp"].element_id, d["s2"].element_id])
    comps = graph.segment(in_scope, joints)
    assert len(comps) == 3
    sizes = sorted(len(c) for c in comps)
    assert sizes == [1, 2, 5]


def test_field_mark_far_away_warns_or_rejects():
    b, parts = simple_l_run()
    b.field_mark((5.0, 0.0, 10.0))   # mid-pipe, 5 ft from the elbow joint
    cfg = SpoolConfig()
    in_scope, excluded = graph.classify(b.parts, cfg)
    joints = graph.build_joints(b.parts)
    warnings = graph.snap_field_marks(b.marks, joints, cfg)
    assert len(warnings) == 1 and "snapped anyway" in warnings[0]
    assert any(j.kind == JointData.FIELD for j in joints)

    b2, parts2 = simple_l_run()
    b2.field_mark((5.0, 0.0, 10.0))
    strict = SpoolConfig({"field_joint_strict": True})
    joints2 = graph.build_joints(b2.parts)
    warnings2 = graph.snap_field_marks(b2.marks, joints2, strict)
    assert "rejected" in warnings2[0]
    assert not any(j.kind == JointData.FIELD for j in joints2)


def test_boundary_joint_points_in_scope_side_first():
    b, d = main_with_tee_and_field_joint()
    cfg = SpoolConfig()
    in_scope, excluded = graph.classify(b.parts, cfg)
    joints = graph.build_joints(b.parts)
    graph.apply_scope(joints, in_scope, excluded)
    boundaries = [j for j in joints if j.kind == JointData.BOUNDARY]
    assert len(boundaries) == 2
    for j in boundaries:
        assert j.part_a in in_scope
        assert j.part_b == d["valve"].element_id
        assert j.boundary_reason == "flanged valve"


def test_ordered_traversal_is_deterministic():
    b, parts = simple_l_run()
    joints = graph.build_joints(b.parts)
    comp = [p.element_id for p in parts]
    order1 = graph.ordered_traversal(comp, joints, b.by_id())
    order2 = graph.ordered_traversal(list(reversed(comp)), joints, b.by_id())
    assert order1 == order2
    assert order1[0] == parts[0].element_id   # lowest x first
