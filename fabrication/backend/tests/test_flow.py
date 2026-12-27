from tests.conftest import make_payload


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_reference_seeded(client, admin):
    wfs = client.get("/api/v1/workflows", headers=admin).json()
    assert any(w["is_default"] for w in wfs)
    assert {s["kind"] for w in wfs for s in w["stages"]} >= {"cut", "assemble", "qc", "ship"}
    mts = client.get("/api/v1/material-types", headers=admin).json()
    assert any(m["code"] == "CU-PRESS" for m in mts)
    maps = client.get("/api/v1/parameter-mappings", headers=admin).json()
    assert any(m["target_field"] == "spool.name" for m in maps)
    exp = client.get("/api/v1/parameter-mappings/export", headers=admin).json()
    assert exp["mappings"][0]["sources"]


def test_ingest_requires_auth(client):
    r = client.post("/api/v1/ingest/revit", json=make_payload())
    assert r.status_code == 401


def test_ingest_with_api_key_resolves_material_and_workflow(client, admin):
    r = client.post("/api/v1/ingest/revit", json=make_payload(), headers={"X-API-Key": "test-key"})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["project_created"] is True
    pkg = res["packages"][0]
    assert pkg["created"] and pkg["revision"] == 1
    sp = pkg["spools"][0]
    assert sp["material_type"] == "CU-PRESS"
    assert sp["workflow"] == "Copper Press / Solder"
    assert sp["item_count"] == 4

    detail = client.get(f"/api/v1/spools/{sp['spool_id']}", headers=admin).json()
    assert detail["status"] == "not_started"
    assert detail["current_stage_name"] == "Material Pull"
    assert detail["joint_count"] == 4           # two elbows x 2 joints
    assert len(detail["cuts"]) == 2             # two pipe items
    assert detail["total_length_in"] == 49 + 51
    assert detail["estimated_hours"] and detail["estimated_hours"] > 0

    # re-push bumps revision, keeps ids, replaces removed items
    p2 = make_payload(n_items=3)
    r2 = client.post("/api/v1/ingest/revit", json=p2, headers={"X-API-Key": "test-key"})
    res2 = r2.json()
    assert res2["packages"][0]["revision"] == 2
    assert res2["packages"][0]["spools"][0]["spool_id"] == sp["spool_id"]
    assert res2["packages"][0]["spools"][0]["item_count"] == 3


def test_steel_spool_gets_weld_workflow(client, admin):
    p = make_payload(job="T100", pkg="L-01_HHW-S-01-B-01", spool="L-01_HHWS-001",
                     material="Carbon Steel A53", spec="Sch 40 Weld", service="HHWS")
    res = client.post("/api/v1/ingest/revit", json=p, headers={"X-API-Key": "test-key"}).json()
    sp = res["packages"][0]["spools"][0]
    assert sp["material_type"] == "CS-WELD"
    assert sp["workflow"] == "Carbon Steel Weld"


def test_package_must_be_approved_before_work(client, users):
    pkgs = client.get("/api/v1/packages", headers=users["shop"]).json()
    pkg = next(p for p in pkgs if p["name"] == "L-01_DW-S-01-B-01")
    assert pkg["status"] == "pending_approval"
    spools = client.get(f"/api/v1/packages/{pkg['id']}/spools", headers=users["shop"]).json()
    sid = spools[0]["id"]
    r = client.post(f"/api/v1/spools/{sid}/action", headers=users["shop"], json={"action": "start"})
    assert r.status_code == 409

    # shop cannot approve, office can
    assert client.post(f"/api/v1/packages/{pkg['id']}/approve", headers=users["shop"]).status_code == 403
    r = client.post(f"/api/v1/packages/{pkg['id']}/approve", headers=users["office"])
    assert r.status_code == 200 and r.json()["status"] == "approved"


def _spool(client, hdr, name):
    page = client.get("/api/v1/spools", headers=hdr, params={"q": name}).json()
    return next(s for s in page["items"] if s["name"] == name)


def test_full_copper_flow_with_cuts_and_qc(client, users):
    shop, qc, viewer = users["shop"], users["qc"], users["viewer"]
    s = _spool(client, shop, "L-01_DCW-S-01-B-01-001")
    sid = s["id"]

    # viewer is read-only
    assert client.post(f"/api/v1/spools/{sid}/action", headers=viewer, json={"action": "start"}).status_code == 403

    # Material pull
    d = client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "start"}).json()
    assert d["status"] == "in_progress" and d["assigned_to_name"] == "Shop"
    d = client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "complete"}).json()
    assert d["current_stage_name"] == "Cut" and d["status"] == "not_started"
    assert d["events"][-1]["action"] == "complete" and d["events"][-1]["duration_minutes"] is not None

    # Cut stage blocks completion while cuts are open
    client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "start"})
    r = client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "complete"})
    assert r.status_code == 422 and "cut" in r.json()["detail"]
    for c in d["cuts"]:
        rc = client.patch(f"/api/v1/cuts/{c['id']}", headers=shop, json={"is_complete": True, "heat_number": "H123"})
        assert rc.status_code == 200 and rc.json()["cut_by_id"]
    d = client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "complete"}).json()
    assert d["current_stage_name"] == "Assemble"

    # joints: generate and complete
    joints = client.post(f"/api/v1/spools/{sid}/joints/generate", headers=shop).json()
    assert len(joints) == d["joint_count"] and joints[0]["joint_type"] == "press"
    for j in joints:
        client.patch(f"/api/v1/joints/{j['id']}", headers=shop, json={"status": "complete"})
    client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "start"})
    d = client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "complete"}).json()
    assert d["current_stage_name"] == "Quality Control"

    # shop cannot sign QC
    client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "start"})
    assert client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "complete"}).status_code == 403

    # QC fails -> rejected back to Assemble
    r = client.post(f"/api/v1/spools/{sid}/inspections", headers=qc, json={
        "result": "fail", "defects": "Joint J02 not fully pressed",
        "checklist": [{"item": "Joints fully pressed / soldered", "ok": False}]})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "rejected" and d["current_stage_name"] == "Assemble"
    assert d["inspections"][-1]["result"] == "fail"

    # rework, then QC pass
    client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "start", "notes": "Re-pressed J02"})
    client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "complete"})
    d = client.post(f"/api/v1/spools/{sid}/inspections", headers=qc, json={"result": "pass"}).json()
    assert d["current_stage_name"] == "Ready to Ship"
    assert all(j["status"] == "inspected" for j in d["joints"])

    # ship stage -> complete
    client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "start"})
    d = client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "complete"}).json()
    assert d["status"] == "complete" and d["percent_complete"] == 100 and d["current_stage_id"] is None
    assert d["actual_hours"] >= 0

    pkg = client.get(f"/api/v1/packages/{d['package_id']}", headers=shop).json()
    assert pkg["status"] == "complete" and pkg["spools_complete"] == 1

    # cannot change workflow after work started
    wfs = client.get("/api/v1/workflows", headers=users["office"]).json()
    r = client.patch(f"/api/v1/spools/{sid}", headers=users["office"], json={"workflow_id": wfs[0]["id"]})
    assert r.status_code == 409


def test_hold_and_release(client, users):
    office, shop = users["office"], users["shop"]
    pkgs = client.get("/api/v1/packages", headers=shop).json()
    pkg = next(p for p in pkgs if p["name"] == "L-01_HHW-S-01-B-01")
    client.post(f"/api/v1/packages/{pkg['id']}/approve", headers=office)
    s = _spool(client, shop, "L-01_HHWS-001")
    sid = s["id"]
    client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "start"})
    d = client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "hold", "notes": "Waiting on flanges"}).json()
    assert d["status"] == "on_hold"
    assert client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "start"}).status_code == 409
    d = client.post(f"/api/v1/spools/{sid}/action", headers=shop, json={"action": "release"}).json()
    assert d["status"] == "not_started" and d["current_stage_name"] == "Material Pull"


def test_shipment_and_bol(client, users):
    shop, field = users["shop"], users["field"]
    s = _spool(client, shop, "L-01_DCW-S-01-B-01-001")
    proj = client.get("/api/v1/projects", headers=shop).json()[0]
    r = client.post("/api/v1/shipments", headers=shop, json={
        "project_id": proj["id"], "shipment_number": "SH-0001", "truck": "Truck 2", "spool_ids": [s["id"]]})
    assert r.status_code == 201, r.text
    sh = r.json()
    r = client.patch(f"/api/v1/shipments/{sh['id']}", headers=shop, json={"status": "shipped", "bol_number": "BOL-1"})
    assert r.json()["status"] == "shipped"
    assert _spool(client, shop, "L-01_DCW-S-01-B-01-001")["status"] == "shipped"
    bol = client.get(f"/api/v1/shipments/{sh['id']}/bol", headers=shop).json()
    assert bol["spool_count"] == 1 and bol["lines"][0]["spool"] == "L-01_DCW-S-01-B-01-001"
    r = client.patch(f"/api/v1/shipments/{sh['id']}", headers=field, json={"status": "received", "received_by": "Foreman"})
    assert r.json()["status"] == "received"
    assert _spool(client, shop, "L-01_DCW-S-01-B-01-001")["status"] == "received"


def test_dashboard_bom_cutlist_stations(client, users):
    hdr = users["office"]
    dash = client.get("/api/v1/dashboard/summary", headers=hdr).json()
    assert dash["spools_total"] >= 2 and dash["spools_shipped"] >= 1
    assert dash["by_material"] and dash["recent_events"]
    pkgs = client.get("/api/v1/packages", headers=hdr).json()
    bom = client.get(f"/api/v1/packages/{pkgs[0]['id']}/bom", headers=hdr).json()
    assert bom["rows"]
    cuts = client.get("/api/v1/cut-list", headers=hdr).json()
    assert isinstance(cuts, list)
    st = client.get("/api/v1/stations", headers=hdr).json()
    assert any(s["station"] == "QC" for s in st)
    log = client.get("/api/v1/joint-log", headers=hdr).json()
    assert log and log[0]["joint_number"] == "J01"


def test_workflow_admin(client, users):
    office = users["office"]
    r = client.post("/api/v1/workflows", headers=office, json={
        "name": "Test Flow", "stages": [
            {"sequence": 1, "code": "CUT", "name": "Cut", "kind": "cut"},
            {"sequence": 2, "code": "QC", "name": "QC", "kind": "qc"}]})
    assert r.status_code == 201
    wf = r.json()
    r = client.patch(f"/api/v1/workflows/{wf['id']}", headers=office, json={"stages": [
        {"sequence": 1, "code": "CUT", "name": "Cut", "kind": "cut"},
        {"sequence": 2, "code": "ASSY", "name": "Assemble", "kind": "assemble"},
        {"sequence": 3, "code": "QC", "name": "QC", "kind": "qc"}]})
    assert r.status_code == 200, r.text
    assert [s["code"] for s in r.json()["stages"]] == ["CUT", "ASSY", "QC"]
    mts = client.get("/api/v1/material-types", headers=office).json()
    r = client.put("/api/v1/workflow-rules", headers=office,
                   json={"material_type_id": mts[0]["id"], "workflow_id": wf["id"]})
    assert r.status_code == 200 and r.json()["workflow_name"] == "Test Flow"
    assert client.post("/api/v1/workflows", headers=users["shop"], json={"name": "x", "stages": []}).status_code == 403


def test_validation_guards(client, users):
    """Edge cases found while clicking through the UI: bad input returns 4xx, never 500."""
    admin, office = users["admin"], users["office"]
    wfs = client.get("/api/v1/workflows", headers=office).json()
    wf = next(w for w in wfs if w["name"] == "Test Flow")
    stages = [{k: v for k, v in s.items() if k not in ("id", "workflow_id")} for s in wf["stages"]]
    # workflow stages: empty, duplicate codes, rename clash
    assert client.patch(f"/api/v1/workflows/{wf['id']}", headers=office, json={"stages": []}).status_code == 422
    dup = [dict(s) for s in stages]
    dup[1]["code"] = dup[0]["code"]
    r = client.patch(f"/api/v1/workflows/{wf['id']}", headers=office, json={"stages": dup})
    assert r.status_code == 422 and "Duplicate" in r.text
    assert client.patch(f"/api/v1/workflows/{wf['id']}", headers=office, json={"name": wfs[0]["name"]}).status_code == 409
    # removing a stage with spools on it is refused; removing an idle one works and keeps history names
    cu = next(w for w in wfs if w["name"].startswith("Copper"))
    cu_stages = [{k: v for k, v in s.items() if k not in ("id", "workflow_id")} for s in cu["stages"]]
    occupied = client.get(f"/api/v1/spools?stage_id={cu['stages'][0]['id']}", headers=office).json()["total"]
    if occupied:
        r = client.patch(f"/api/v1/workflows/{cu['id']}", headers=office, json={"stages": cu_stages[1:]})
        assert r.status_code == 409 and "currently at it" in r.text
    # parameter mappings: bad / duplicate targets
    assert client.post("/api/v1/parameter-mappings", headers=office,
                       json={"target_field": "nonsense", "label": "x", "source_params": ["a"]}).status_code == 422
    assert client.post("/api/v1/parameter-mappings", headers=office,
                       json={"target_field": "spool.name", "label": "x", "source_params": ["a"]}).status_code == 409
    # reject target must be at or before the current stage
    sp = client.get("/api/v1/spools?status=not_started&limit=1", headers=office).json()["items"]
    if sp:
        d = client.get(f"/api/v1/spools/{sp[0]['id']}", headers=office).json()
        pkg = client.get(f"/api/v1/packages/{d['package_id']}", headers=office).json()
        if d["stages"] and pkg["status"] in ("approved", "in_progress"):
            r = client.post(f"/api/v1/spools/{d['id']}/action", headers=office,
                            json={"action": "reject", "notes": "x", "stage_id": d["stages"][-1]["id"]})
            assert r.status_code == 422
    # shipments: only complete spools, unique number, no going backwards
    projects = client.get("/api/v1/projects", headers=office).json()
    pid = projects[0]["id"]
    ns = client.get(f"/api/v1/spools?project_id={pid}&status=not_started&limit=1", headers=office).json()["items"]
    if ns:
        r = client.post("/api/v1/shipments", headers=office,
                        json={"project_id": pid, "shipment_number": "SH-GUARD", "spool_ids": [ns[0]["id"]]})
        assert r.status_code == 422 and "not complete" in r.text
    r = client.post("/api/v1/shipments", headers=office, json={"project_id": pid, "shipment_number": "SH-GUARD", "spool_ids": []})
    assert r.status_code == 201
    sid = r.json()["id"]
    assert client.post("/api/v1/shipments", headers=office,
                       json={"project_id": pid, "shipment_number": "SH-GUARD", "spool_ids": []}).status_code == 409
    assert client.patch(f"/api/v1/shipments/{sid}", headers=office, json={"status": "shipped"}).status_code == 422
    assert client.patch(f"/api/v1/shipments/{sid}", headers=office, json={"status": "loading"}).status_code == 200
    assert client.patch(f"/api/v1/shipments/{sid}", headers=office, json={"status": "requested"}).status_code == 409
    # admins cannot lock themselves out
    me = client.get("/api/v1/auth/me", headers=admin).json()["id"]
    assert client.patch(f"/api/v1/users/{me}", headers=admin, json={"is_active": False}).status_code == 422
    assert client.patch(f"/api/v1/users/{me}", headers=admin, json={"role": "shop"}).status_code == 422
    # clearing a spool's material type is allowed and does not 404
    any_spool = client.get("/api/v1/spools?limit=1", headers=office).json()["items"][0]
    r = client.patch(f"/api/v1/spools/{any_spool['id']}", headers=office, json={"material_type_id": ""})
    assert r.status_code == 200 and r.json()["material_type_id"] is None
