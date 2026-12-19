# -*- coding: utf-8 -*-
"""Tests for the pure-Python Revit -> Fabrication mapping engine."""
from revit_mcp.fab_mapping import (
    DEFAULT_MAPPINGS, apply_mappings, build_payload, job_code_from_filename, resolve, transform,
)


def test_transforms():
    assert transform(4.0, "feet_to_inches") == 48.0
    assert transform("3.5", "feet_to_inches") == 42.0
    assert transform(" dcw ", "upper") == "DCW"
    assert transform("", "trim") is None
    assert transform(None, "number") is None
    assert transform("12.5 lb", "number") == 12.5
    assert transform("2026-01-15T00:00:00", "date") == "2026-01-15"


def test_resolve_first_non_empty_source():
    m = {"sources": ["Spool Name", "SBIM_Spool"], "transform": "trim"}
    assert resolve({"Spool Name": "", "SBIM_Spool": "L-01_DCW-001"}, m) == "L-01_DCW-001"
    assert resolve({"Other": "x"}, m) is None


def test_apply_mappings_sets_nested_attrs_and_reports_required():
    raw = {"category": "MEP Fabrication Pipework", "Size": '2"', "Length": 5.0, "Alias": "ELL90"}
    item, missing = apply_mappings(raw, DEFAULT_MAPPINGS, "item")
    assert item["size"] == '2"'
    assert item["length_in"] == 60.0
    assert item["attrs"]["alias"] == "ELL90"
    assert missing == []
    _, missing = apply_mappings({"category": "Pipes"}, DEFAULT_MAPPINGS, "item")
    assert "item.size" in missing


def test_category_filter_only_applies_to_matching_category():
    maps = [{"target": "package.name", "sources": ["Sheet Number"], "category": "Sheets", "transform": "trim"}]
    assert apply_mappings({"category": "Sheets", "Sheet Number": "L-01"}, maps, "package")[0] == {"name": "L-01"}
    assert apply_mappings({"category": "Pipes", "Sheet Number": "L-01"}, maps, "package")[0] == {}


def _el(eid, spool, desc, length=None, joints=0, cut=False, service="DCW", spec="Copper Press"):
    d = {"revit_element_id": eid, "revit_unique_id": "u" + str(eid), "category": "MEP Fabrication Pipework",
         "family": "Pipe", "type_name": "Type L", "Spool Name": spool, "Fabrication Service Abbreviation": service,
         "Fabrication Service Name": "Domestic Cold Water", "Reference Level": "Level 1", "Product Entry": desc,
         "Size": '1 1/2"', "Specification": spec, "Material": "Copper", "joint_count": joints, "is_cut_item": cut}
    if length is not None:
        d["Length"] = length
    return d


def test_build_payload_groups_by_spool_and_counts_joints():
    elements = [
        _el(1, "SP-001", "Pipe", length=4.0, joints=2, cut=True),
        _el(2, "SP-001", "90 Elbow", joints=2),
        _el(3, "SP-001", "Pipe", length=2.5, joints=1, cut=True),   # one open end
        _el(4, "SP-002", "Tee", joints=3),
        _el(5, "", "Loose fitting"),                                  # unspooled
    ]
    payload, warnings = build_payload(
        elements, package={"name": "L-01_DW-S-01-B-01", "sheet_name": "LEVEL 01 DW"},
        project={"job_code": "CLT103", "name": "Building D"}, source={"app": "revit", "file_name": "CLT103.rvt"})
    assert payload["project"]["job_code"] == "CLT103"
    pkg = payload["packages"][0]
    assert pkg["name"] == "L-01_DW-S-01-B-01"
    assert [s["name"] for s in pkg["spools"]] == ["SP-001", "SP-002"]
    sp1 = pkg["spools"][0]
    assert sp1["service"] == "DCW" and sp1["system"] == "Domestic Cold Water" and sp1["level"] == "Level 1"
    assert sp1["joint_count"] == 2            # (2+2+1)/2 rounded
    assert sp1["material_hint"] == "Copper Press"
    assert len(sp1["items"]) == 3
    assert sp1["items"][0]["length_in"] == 48.0 and sp1["items"][0]["is_cut_item"] is True
    assert "joint_count" not in sp1["items"][0]
    assert any("no spool name" in w for w in warnings)


def test_default_spool_used_when_no_spool_param():
    payload, _ = build_payload([_el(1, "", "Pipe", length=1.0)], default_spool="VIEW-A")
    assert payload["packages"][0]["spools"][0]["name"] == "VIEW-A"


def test_job_code_from_filename():
    assert job_code_from_filename("CLT103-PMI-10-ZZ-3D-P-00001.rvt") == "CLT103"
    assert job_code_from_filename(r"C:\models\DEMO101_model.rvt") == "DEMO101"
    assert job_code_from_filename("plain.rvt") == "plain"
    assert job_code_from_filename(None) is None
