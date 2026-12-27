# -*- coding: utf-8 -*-
import json

from revit_mcp.spooling import layout
from revit_mcp.spooling.config import SpoolConfig, load_config
from revit_mcp.spooling.engine import analyze
from revit_mcp.spooling.model import DimensionIntent
from .fixtures import RunBuilder, main_with_tee_and_field_joint, simple_l_run


def _labels(views):
    return [v.label for v in views]


def test_horizontal_run_needs_only_plan():
    b = RunBuilder()
    s = b.straight((0, 0, 10), (10, 0, 10))
    views, unshown = layout.choose_views(b.parts, SpoolConfig())
    assert _labels(views) == ["ISO", "PLAN"]
    assert unshown == []


def test_riser_adds_front_elevation():
    b, parts = simple_l_run()
    views, unshown = layout.choose_views(b.parts, SpoolConfig())
    assert _labels(views) == ["ISO", "PLAN", "ELEV-FRONT"]


def test_stacked_pipes_add_elevation_for_occluded_part():
    b = RunBuilder()
    top = b.straight((0, 0, 12), (10, 0, 12))
    low = b.straight((0, 0, 10), (10, 0, 10))   # directly below -> hidden in plan
    views, unshown = layout.choose_views(b.parts, SpoolConfig())
    assert "ELEV-FRONT" in _labels(views)
    assert unshown == []


def test_slots_split_elevations_evenly():
    cfg = SpoolConfig()
    from revit_mcp.spooling.model import ViewPlan
    views = [ViewPlan("ISO"), ViewPlan("PLAN"), ViewPlan("ELEV", "FRONT"), ViewPlan("ELEV", "RIGHT")]
    layout.assign_slots(views, cfg)
    ex, ey, ew, eh = cfg.slot("ELEV")
    assert abs(views[2].slot[2] * 2 + 0.25 - ew) < 1e-9
    assert views[3].slot[0] > views[2].slot[0]


def test_pick_scale_prefers_largest_that_fits():
    scales = [12, 24, 48, 96]
    slot = (0, 0, 5.0, 5.0)
    # 10 ft wide at 1:24 = 5" -> needs band, so 1:48
    scale, ok = layout.pick_scale([((10.0, 2.0), slot)], scales, 0.75)
    assert (scale, ok) == (48, True)
    scale, ok = layout.pick_scale([((200.0, 2.0), slot)], scales, 0.75)
    assert (scale, ok) == (96, False)


def test_engine_simple_run_dimensions_and_views():
    b, parts = simple_l_run()
    r = analyze(b.parts, b.marks, SpoolConfig(), sector="01", bundle="02")
    assert r.package_name == "L-01_DW-S-01-B-02"
    assert len(r.spools) == 1
    sp = r.spools[0]
    assert sp.name == "L-01_DCW-S-01-B-02-01"
    assert _labels(sp.views) == ["ISO", "PLAN", "ELEV-FRONT"]
    plan = sp.views[1]
    assert len(plan.dimensions) == 1
    assert plan.dimensions[0].kinds == [DimensionIntent.END_TO_CENTER]
    front = sp.views[2]
    kinds = sorted(tuple(d.kinds) for d in front.dimensions)
    assert kinds == [(DimensionIntent.END_TO_CENTER,), (DimensionIntent.END_TO_CENTER,)]
    # the horizontal string sits below the pipe, the vertical string left of the riser
    horiz = [d for d in front.dimensions if abs(d.axis[0]) > 0.9][0]
    vert = [d for d in front.dimensions if abs(d.axis[2]) > 0.9][0]
    assert horiz.offset_ft < 10.0
    assert vert.offset_ft < 0.0
    # same scale across ortho views, ISO independent
    assert plan.scale == front.scale
    json.dumps(r.to_dict())   # serialisable for the Routes response


def test_engine_splits_at_field_joint_and_tracks_partner():
    b, d = main_with_tee_and_field_joint()
    r = analyze(b.parts, b.marks, SpoolConfig(), level="L-01", sector="01", bundle="02")
    names = [s.name for s in r.spools]
    assert names == ["L-01_DCW-S-01-B-02-01", "L-01_DCW-S-01-B-02-02", "L-01_DCW-S-01-B-02-03"]
    first = r.spools[0]
    field = [j for j in first.joints if j.kind == "FIELD"][0]
    assert field.partner_spool == "L-01_DCW-S-01-B-02-02"
    second = r.spools[1]
    field2 = [j for j in second.joints if j.kind == "FIELD"][0]
    assert field2.partner_spool == first.name
    # chained dimension string along the main: end -> tee center -> cap center
    plan = second.views[1]
    main_string = [dim for dim in plan.dimensions if len(dim.points) == 3][0]
    assert main_string.kinds == [DimensionIntent.END_TO_CENTER, DimensionIntent.CENTER_TO_CENTER]
    assert d["hanger"].element_id in r.excluded
    assert d["valve"].element_id in r.excluded
    rows = second.joint_rows
    assert [row["JOINT"] for row in rows] == ["J1", "J2", "J3", "J4", "J5", "J6"]
    assert rows[0]["SHOP/FIELD"] == "FIELD"


def test_engine_warns_on_long_straight_and_non_editable():
    b = RunBuilder()
    s = b.straight((0, 0, 10), (25, 0, 10), owner="someone.else", editable=False)
    r = analyze(b.parts, [], SpoolConfig())
    w = " ".join(r.spools[0].warnings)
    assert "over the 20.0 ft stock length" in w
    assert "owned by someone.else" in w


def test_config_overlay_and_json_load(tmp_path):
    cfg = SpoolConfig({"msuite_params": {"spool": "M_SpoolName"}, "sheet": {"slots": {"ISO": [1, 1, 2, 2]}}})
    assert cfg.msuite_params["spool"] == "M_SpoolName"
    assert cfg.msuite_params["package"] == "M_Package"     # untouched sibling
    assert cfg.slot("ISO") == (1, 1, 2, 2)
    assert cfg.slot("PLAN") == tuple(SpoolConfig().sheet["slots"]["PLAN"])
    path = tmp_path / "spooling_config.json"
    path.write_text(json.dumps({"iso_direction": "SE"}))
    loaded = load_config(str(path))
    assert loaded.iso_direction == "SE"
