# -*- coding: utf-8 -*-
from revit_mcp.spooling import bom, graph, naming
from revit_mcp.spooling.config import SpoolConfig
from revit_mcp.spooling.geometry import feet_to_fraction_string
from .fixtures import main_with_tee_and_field_joint, simple_l_run


def test_level_and_system_codes():
    assert naming.level_code("LEVEL 01") == "L-01"
    assert naming.level_code("Level 3") == "L-03"
    assert naming.level_code("Roof") == "L-00"
    assert naming.system_code(["DCW", "DHW", "DHWC"]) == "DW"
    assert naming.system_code(["DCW"]) == "DW"
    assert naming.system_code(["SAN"]) == "SAN"
    assert naming.system_code(["DCW", "SAN"]) == "DW+SAN"


def test_names_from_templates():
    cfg = SpoolConfig()
    assert naming.sheet_name(cfg, "L-01", "DW", "01", "02") == "L-01_DW-S-01-B-02"
    assert naming.spool_name(cfg, "L-01", "DCW", "01", "02", 3) == "L-01_DCW-S-01-B-02-03"
    assert naming.view_name(cfg, "ELEV", "SP", "FRONT") == "SP-ELEV-FRONT"


def test_new_spool_names_skip_existing_ids():
    b, parts = simple_l_run()
    cfg = SpoolConfig()
    comps = [[p.element_id for p in parts]]
    names, warnings = naming.assign_spool_names(comps, b.by_id(), cfg, level="L-01", sector="01", bundle="02",
                                                existing=["L-01_DCW-S-01-B-02-01"])
    assert names[0] == ("L-01_DCW-S-01-B-02-02", False)
    assert warnings == []


def test_existing_spool_id_is_kept_and_mixed_ids_warn():
    b, d = main_with_tee_and_field_joint()
    cfg = SpoolConfig()
    for key in ("s2", "tee", "s3", "cap"):
        d[key].existing_spool_id = "L-01_DCW-S-01-B-02-07"
    d["s4"].existing_spool_id = "L-01_DCW-S-01-B-02-09"   # moved from another spool
    in_scope, excluded = graph.classify(b.parts, cfg)
    joints = graph.build_joints(b.parts)
    graph.apply_scope(joints, in_scope, excluded)
    graph.snap_field_marks(b.marks, joints, cfg)
    comps = graph.segment(in_scope, joints)
    names, warnings = naming.assign_spool_names(comps, b.by_id(), cfg, level="L-01")
    kept = [v for v in names.values() if v[1]]
    assert kept == [("L-01_DCW-S-01-B-02-07", True)]
    assert any("other spool id" in w for w in warnings)


def test_item_numbers_group_identical_and_stay_stable():
    b, d = main_with_tee_and_field_joint()
    cfg = SpoolConfig()
    in_scope, excluded = graph.classify(b.parts, cfg)
    joints = graph.build_joints(b.parts)
    graph.apply_scope(joints, in_scope, excluded)
    graph.snap_field_marks(b.marks, joints, cfg)
    comps = graph.segment(in_scope, joints)
    big = [c for c in comps if len(c) == 5][0]
    sj = graph.joints_for(big, joints)
    numbers = bom.assign_item_numbers(big, sj, b.by_id(), cfg)
    # s2 and s3 are identical 9.7 ft straights -> same item
    assert numbers[d["s2"].element_id] == numbers[d["s3"].element_id]
    assert sorted(set(numbers.values())) == [1, 2, 3, 4]

    # re-run with existing numbers: a removed part leaves a gap, new part appends
    for pid, n in numbers.items():
        b.by_id()[pid].existing_item_number = n
    d["cap"].existing_item_number = None          # pretend the cap is new
    d["s4"].existing_item_number = 9              # detailer had it as 9 before
    numbers2 = bom.assign_item_numbers(big, sj, b.by_id(), cfg)
    assert numbers2[d["s4"].element_id] == 9
    assert numbers2[d["s2"].element_id] == numbers[d["s2"].element_id]
    assert numbers2[d["cap"].element_id] == 10    # appended after the max

    numbers3 = bom.assign_item_numbers(big, sj, b.by_id(), cfg, renumber=True)
    assert sorted(set(numbers3.values())) == [1, 2, 3, 4]


def test_bom_cut_list_and_joint_rows():
    b, parts = simple_l_run()
    cfg = SpoolConfig()
    comp = [p.element_id for p in parts]
    joints = graph.build_joints(b.parts)
    bom.number_joints(comp, joints, b.by_id(), cfg)
    numbers = bom.assign_item_numbers(comp, joints, b.by_id(), cfg)
    rows = bom.build_bom(comp, numbers, joints, b.by_id(), cfg)
    assert [r.item for r in rows] == [1, 2, 3]
    assert rows[1].description == "90 Elbow" and rows[1].qty == 1
    cuts = bom.build_cut_list(comp, numbers, joints, b.by_id(), cfg)
    assert len(cuts) == 2
    assert cuts[0].joint_a == "OPEN" and cuts[0].joint_b == "J1"
    assert abs(cuts[0].cut_length_ft - 118.1875 / 12.0) < 1e-9   # 9.85 ft rounded to 1/16"
    jrows = bom.joint_rows(joints, numbers, "SP", cfg)
    assert [r["JOINT"] for r in jrows] == ["J1", "J2"]
    assert all(r["SHOP/FIELD"] == "SHOP" for r in jrows)


def test_fraction_formatting():
    assert feet_to_fraction_string(9.85) == '9\'-10 3/16"'
    assert feet_to_fraction_string(0.5) == '6"'
    assert feet_to_fraction_string(10.0) == '10\'-0"'
    assert feet_to_fraction_string(1.0 + 11.99 / 12.0) == '2\'-0"'
