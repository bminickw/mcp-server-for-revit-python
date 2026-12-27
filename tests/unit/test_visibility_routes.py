"""Run the Revit-side visibility routes against a stand-in Revit API (tests/unit/revit_stub.py)."""
import pytest

from . import revit_stub as R

visibility = R.load_module("visibility")


def _model():
    """A workshared model: two plans (one templated), filters, links, categories, worksets."""
    doc = R.Document()
    template = doc.add(R.View("Plan Template", is_template=True))
    template.uncontrolled = set()  # controls everything
    level1 = doc.add(R.View("Level 1", eid=7001))
    furniture = doc.add(R.View("Level 1 - Furniture", eid=7002, template=template))
    schedule = doc.add(R.View("Door Schedule", eid=7003, overrides_allowed=False, supports_filters=False))
    fire = doc.add(R.ParameterFilterElement("Fire Rated Walls", eid=9001))
    existing = doc.add(R.ParameterFilterElement("Existing Phase", eid=9002))
    clash = doc.add(R.SelectionFilterElement("Clash Set", eid=9005))
    level1.AddFilter(fire.Id)
    level1.AddFilter(existing.Id)
    level1.SetFilterVisibility(existing.Id, False)
    furniture.AddFilter(fire.Id)
    str_type = doc.add(R.RevitLinkType("CLT101-STR.rvt"))
    mep_type = doc.add(R.RevitLinkType("CLT101-MEP.rvt", loaded=False))
    str_inst = doc.add(R.RevitLinkInstance(str_type))
    mep_inst = doc.add(R.RevitLinkInstance(mep_type))
    walls = doc.add_category(R.Category("Walls", -2000011, R.DB.CategoryType.Model, subs=2))
    topo = doc.add_category(R.Category("Topography", -2001260, R.DB.CategoryType.Model))
    grids = doc.add_category(R.Category("Grids", -2000220, R.DB.CategoryType.Annotation))
    doc.add_category(R.Category("Internal thing", -2009999, R.DB.CategoryType.Internal))
    doc.add_category(R.Category("Hidden in UI", -2009998, R.DB.CategoryType.Model, visible_in_ui=False))
    cams = doc.add_category(R.Category("Cameras", -2000111, R.DB.CategoryType.Model))
    level1.non_hideable.add(cams.Id)
    level1.SetCategoryHidden(topo.Id, True)
    doc.worksets = [
        R.Workset(0, "Architecture", editable=True, owner="bminick"),
        R.Workset(1, "Structure"),
        R.Workset(2, "MEP", is_open=False),
        R.Workset(3, "Site", visible_by_default=False),
    ]
    uidoc = type("UIDoc", (), {"ActiveView": level1, "RefreshActiveView": lambda self: None})()
    api = R.Api()
    visibility.register_visibility_routes(api)
    R.Transaction.log.clear()
    R.WorksharingUtils.calls.clear()
    return dict(doc=doc, uidoc=uidoc, api=api, level1=level1, furniture=furniture, schedule=schedule,
                fire=fire, existing=existing, clash=clash, str_type=str_type, mep_type=mep_type,
                str_inst=str_inst, mep_inst=mep_inst, walls=walls, topo=topo, grids=grids, cams=cams)


@pytest.fixture
def m():
    return _model()


# ---- view resolution -------------------------------------------------------------------

class TestResolveView:
    def test_by_id_name_and_default(self, m):
        assert visibility._resolve_view(m["doc"], m["uidoc"], {"view_id": "7002"}) is m["furniture"]
        assert visibility._resolve_view(m["doc"], m["uidoc"], {"view_name": "Level 1"}) is m["level1"]
        assert visibility._resolve_view(m["doc"], m["uidoc"], {}) is m["level1"]

    def test_templates_and_unknowns_are_not_views(self, m):
        assert visibility._resolve_view(m["doc"], m["uidoc"], {"view_name": "Plan Template"}) is None
        assert visibility._resolve_view(m["doc"], m["uidoc"], {"view_name": "Nope"}) is None
        assert visibility._resolve_view(m["doc"], m["uidoc"], {"view_id": "abc"}) is None

    def test_template_lock_detection(self, m):
        P = R.DB.BuiltInParameter
        assert visibility._template_controls(m["doc"], m["furniture"], P.VIS_GRAPHICS_FILTERS) is True
        assert visibility._template_controls(m["doc"], m["level1"], P.VIS_GRAPHICS_FILTERS) is False
        # a template that leaves filters uncontrolled does not lock them
        m["doc"].GetElement(m["furniture"].ViewTemplateId).uncontrolled.add(P.VIS_GRAPHICS_FILTERS.value)
        assert visibility._template_controls(m["doc"], m["furniture"], P.VIS_GRAPHICS_FILTERS) is False


# ---- worksets ----------------------------------------------------------------------------

class TestWorksets:
    def test_list_for_view(self, m):
        res = m["api"].post("/worksets/", m["doc"], m["uidoc"], {"view_name": "Level 1"})
        assert res.status == 200
        rows = {w["name"]: w for w in res.data["worksets"]}
        assert res.data["count"] == 4 and res.data["view_id"] == 7001 and res.data["locked_by_template"] is False
        assert rows["Architecture"]["is_active"] and rows["Architecture"]["owner"] == "bminick"
        assert rows["MEP"]["is_open"] is False and rows["Site"]["visible_by_default"] is False
        assert rows["Structure"]["view_visibility"] == "default"

    def test_get_without_view_uses_active(self, m):
        res = m["api"].get("/worksets/", m["doc"], m["uidoc"])
        assert res.status == 200 and res.data["view_name"] == "Level 1"

    def test_unknown_view_is_404(self, m):
        assert m["api"].post("/worksets/", m["doc"], m["uidoc"], {"view_name": "Nope"}).status == 404

    def test_not_workshared(self):
        doc = R.Document(workshared=False)
        api = R.Api()
        visibility.register_visibility_routes(api)
        res = api.get("/worksets/", doc, None)
        assert res.status == 200 and res.data["workshared"] is False and res.data["worksets"] == []
        assert api.post("/worksets/open/", doc, None, {"workset_ids": [1]}).status == 400

    def test_close_and_open(self, m):
        res = m["api"].post("/worksets/open/", m["doc"], m["uidoc"], {"workset_ids": [1], "open": False})
        assert res.status == 200 and res.data["open"] is False
        assert R.WorksharingUtils.calls == [("close", [1])]
        assert next(w for w in res.data["worksets"] if w["workset_id"] == 1)["is_open"] is False
        res = m["api"].post("/worksets/open/", m["doc"], m["uidoc"], {"workset_ids": ["1"]})
        assert res.status == 200 and R.WorksharingUtils.calls[-1] == ("open", [1])

    def test_close_active_is_refused(self, m):
        res = m["api"].post("/worksets/open/", m["doc"], m["uidoc"], {"workset_ids": [0], "open": False})
        assert res.status == 400 and "Architecture" in res.data["error"]
        assert R.WorksharingUtils.calls == []

    def test_open_inside_transaction_is_409_and_bad_ids_400(self, m):
        m["doc"].IsModifiable = True
        assert m["api"].post("/worksets/open/", m["doc"], m["uidoc"], {"workset_ids": [1]}).status == 409
        m["doc"].IsModifiable = False
        assert m["api"].post("/worksets/open/", m["doc"], m["uidoc"], {"workset_ids": ["x"]}).status == 400

    def test_visibility_in_view(self, m):
        res = m["api"].post("/worksets/visibility/", m["doc"], m["uidoc"], {"workset_ids": [3], "visibility": "visible", "view_name": "Level 1"})
        assert res.status == 200 and "Set 1 workset(s) to visible in 'Level 1'" == res.data["message"]
        assert m["level1"].GetWorksetVisibility(R.WorksetId(3)) is R.DB.WorksetVisibility.Visible
        assert R.Transaction.log == [("commit", "Workset visibility via MCP")]
        res = m["api"].post("/worksets/visibility/", m["doc"], m["uidoc"], {"workset_ids": [3], "visibility": False})
        assert res.status == 200 and res.data["visibility"] == "hidden"

    def test_visibility_errors(self, m):
        api, doc, ui = m["api"], m["doc"], m["uidoc"]
        assert api.post("/worksets/visibility/", doc, ui, {"workset_ids": [3], "visibility": "sometimes"}).status == 400
        assert api.post("/worksets/visibility/", doc, ui, {"workset_ids": [], "visibility": "hidden"}).status == 400
        assert api.post("/worksets/visibility/", doc, ui, {"workset_ids": [3], "visibility": "hidden", "view_name": "Nope"}).status == 404
        res = api.post("/worksets/visibility/", doc, ui, {"workset_ids": [3], "visibility": "hidden", "view_name": "Level 1 - Furniture"})
        assert res.status == 409 and "view template" in res.data["error"]
        assert R.Transaction.log == []

    def test_active_workset(self, m):
        res = m["api"].post("/worksets/active/", m["doc"], m["uidoc"], {"workset_id": 1})
        assert res.status == 200 and m["doc"].active_workset == R.WorksetId(1)
        assert m["api"].post("/worksets/active/", m["doc"], m["uidoc"], {"workset_id": 2}).status == 400  # closed
        assert m["api"].post("/worksets/active/", m["doc"], m["uidoc"], {}).status == 400
        assert m["api"].post("/worksets/active/", m["doc"], m["uidoc"], {"workset_id": 99}).status == 400


# ---- view filters ------------------------------------------------------------------------

class TestFilters:
    def test_list(self, m):
        res = m["api"].post("/view_filters/", m["doc"], m["uidoc"], {"view_name": "Level 1"})
        assert res.status == 200
        applied = {f["name"]: f for f in res.data["filters"]}
        assert set(applied) == {"Fire Rated Walls", "Existing Phase"}
        assert applied["Existing Phase"]["visible"] is False and applied["Fire Rated Walls"]["enabled"] is True
        assert applied["Fire Rated Walls"]["line_color"] == "#FF0000" and applied["Fire Rated Walls"]["fill_color"] == "#0000FF"
        assert [f["name"] for f in res.data["available_filters"]] == ["Clash Set"]
        assert res.data["available_filters"][0]["kind"] == "selection"
        assert res.data["locked_by_template"] is False and res.data["overrides_allowed"] is True

    def test_schedule_has_no_filters_but_no_error(self, m):
        res = m["api"].post("/view_filters/", m["doc"], m["uidoc"], {"view_name": "Door Schedule"})
        assert res.status == 200 and res.data["filters"] == [] and res.data["overrides_allowed"] is False

    def test_set_enable_and_visibility(self, m):
        res = m["api"].post("/view_filters/set/", m["doc"], m["uidoc"], {"filter_id": 9001, "enabled": False, "view_name": "Level 1"})
        assert res.status == 200 and res.data["message"] == "Filter 'Fire Rated Walls' disabled"
        assert m["level1"].GetIsFilterEnabled(m["fire"].Id) is False
        res = m["api"].post("/view_filters/set/", m["doc"], m["uidoc"], {"filter_id": 9002, "enabled": True, "visible": True})
        assert res.data["message"] == "Filter 'Existing Phase' enabled and visible"
        assert R.Transaction.log == [("commit", "View filters via MCP")] * 2

    def test_set_on_unapplied_filter_applies_it(self, m):
        res = m["api"].post("/view_filters/set/", m["doc"], m["uidoc"], {"filter_id": 9005, "visible": False})
        assert res.status == 200 and any(f["filter_id"] == 9005 and f["visible"] is False for f in res.data["filters"])

    def test_add_and_remove(self, m):
        res = m["api"].post("/view_filters/add/", m["doc"], m["uidoc"], {"filter_id": 9005})
        assert res.status == 200 and res.data["message"] == "Added filter 'Clash Set'" and res.data["available_filters"] == []
        res = m["api"].post("/view_filters/remove/", m["doc"], m["uidoc"], {"filter_id": 9005})
        assert res.status == 200 and [f["name"] for f in res.data["available_filters"]] == ["Clash Set"]

    def test_errors(self, m):
        api, doc, ui = m["api"], m["doc"], m["uidoc"]
        assert api.post("/view_filters/set/", doc, ui, {"enabled": False}).status == 400
        assert api.post("/view_filters/set/", doc, ui, {"filter_id": 7001, "enabled": False}).status == 404  # a view, not a filter
        assert api.post("/view_filters/set/", doc, ui, {"filter_id": 9001, "enabled": False, "view_name": "Nope"}).status == 404
        res = api.post("/view_filters/set/", doc, ui, {"filter_id": 9001, "enabled": False, "view_name": "Level 1 - Furniture"})
        assert res.status == 409 and "view template" in res.data["error"]
        res = api.post("/view_filters/add/", doc, ui, {"filter_id": 9001, "view_name": "Door Schedule"})
        assert res.status == 409 and "does not support view filters" in res.data["error"]
        assert R.Transaction.log == []

    def test_failure_inside_transaction_rolls_back(self, m, monkeypatch):
        def boom(*_a, **_k):
            raise Exception("Revit said no")
        monkeypatch.setattr(m["level1"], "SetFilterVisibility", boom)
        res = m["api"].post("/view_filters/set/", m["doc"], m["uidoc"], {"filter_id": 9001, "visible": False})
        assert res.status == 500 and "Revit said no" in res.data["error"]
        assert R.Transaction.log == [("rollback", "View filters via MCP")]
        assert m["doc"].IsModifiable is False


# ---- Revit links ---------------------------------------------------------------------------

class TestLinks:
    def test_list(self, m):
        res = m["api"].post("/links/", m["doc"], m["uidoc"], {"view_name": "Level 1"})
        assert res.status == 200 and res.data["count"] == 2 and res.data["links_category_hidden"] is False
        rows = {l["name"]: l for l in res.data["links"]}
        assert rows["CLT101-STR.rvt"]["loaded"] is True and rows["CLT101-STR.rvt"]["status"] == "Loaded"
        assert rows["CLT101-MEP.rvt"]["loaded"] is False and rows["CLT101-MEP.rvt"]["visible_in_view"] is False
        assert rows["CLT101-STR.rvt"]["visible_in_view"] is True and rows["CLT101-STR.rvt"]["path"].endswith(".rvt")
        assert rows["CLT101-STR.rvt"]["link_id"] == m["str_inst"].Id.Value and rows["CLT101-STR.rvt"]["type_id"] == m["str_type"].Id.Value

    def test_unload_and_reload_by_instance_or_type_id(self, m):
        res = m["api"].post("/links/load/", m["doc"], m["uidoc"], {"link_ids": [m["str_inst"].Id.Value], "load": False})
        assert res.status == 200 and m["str_type"].calls == ["unload"] and res.data["results"][0]["result"] == "Unloaded"
        res = m["api"].post("/links/load/", m["doc"], m["uidoc"], {"link_ids": [m["str_type"].Id.Value]})
        assert res.status == 200 and m["str_type"].calls == ["unload", "reload"] and res.data["results"][0]["result"] == "LinkLoaded"
        assert next(l for l in res.data["links"] if l["name"] == "CLT101-STR.rvt")["loaded"] is True

    def test_load_errors(self, m):
        api, doc, ui = m["api"], m["doc"], m["uidoc"]
        assert api.post("/links/load/", doc, ui, {}).status == 400
        res = api.post("/links/load/", doc, ui, {"link_ids": [7001]})
        assert res.status == 400 and res.data["errors"][0]["error"] == "Not a Revit link"
        doc.IsModifiable = True
        assert api.post("/links/load/", doc, ui, {"link_ids": [m["str_type"].Id.Value]}).status == 409

    def test_hide_and_show_in_view(self, m):
        inst = m["str_inst"]
        res = m["api"].post("/links/visibility/", m["doc"], m["uidoc"], {"link_ids": [inst.Id.Value], "visible": False, "view_name": "Level 1"})
        assert res.status == 200 and inst.Id in m["level1"].hidden_elements and res.data["message"] == "Hid 1 link(s) in 'Level 1'"
        assert next(l for l in res.data["links"] if l["name"] == "CLT101-STR.rvt")["visible_in_view"] is False
        # hide the links category too, then "show" must turn it back on
        cat_id = R.ElementId(R.DB.BuiltInCategory.OST_RvtLinks)
        m["level1"].SetCategoryHidden(cat_id, True)
        res = m["api"].post("/links/visibility/", m["doc"], m["uidoc"], {"link_ids": [inst.Id.Value], "visible": True})
        assert res.status == 200 and inst.Id not in m["level1"].hidden_elements and not m["level1"].GetCategoryHidden(cat_id)
        assert R.Transaction.log == [("commit", "Link visibility via MCP")] * 2

    def test_visibility_errors(self, m):
        api, doc, ui = m["api"], m["doc"], m["uidoc"]
        assert api.post("/links/visibility/", doc, ui, {"link_ids": [m["str_type"].Id.Value], "visible": False}).status == 400  # a type, not an instance
        res = api.post("/links/visibility/", doc, ui, {"link_ids": [m["str_inst"].Id.Value], "visible": False, "view_name": "Level 1 - Furniture"})
        assert res.status == 409 and "view template" in res.data["error"]


# ---- categories ------------------------------------------------------------------------------

class TestCategories:
    def test_list(self, m):
        res = m["api"].post("/view_categories/", m["doc"], m["uidoc"], {"view_name": "Level 1"})
        assert res.status == 200
        model = {c["name"]: c for c in res.data["model"]}
        assert set(model) == {"Walls", "Topography"}  # Cameras cannot be hidden; internal/UI-hidden skipped
        assert model["Topography"]["hidden"] is True and model["Walls"]["hidden"] is False and model["Walls"]["subcategories"] == 2
        assert [c["name"] for c in res.data["annotation"]] == ["Grids"]
        assert res.data["locked_by_template"] == {"model": False, "annotation": False, "analytical": False}
        locked = m["api"].post("/view_categories/", m["doc"], m["uidoc"], {"view_name": "Level 1 - Furniture"}).data
        assert locked["locked_by_template"]["model"] is True

    def test_hide_show_and_partial_errors(self, m):
        api, doc, ui = m["api"], m["doc"], m["uidoc"]
        res = api.post("/view_categories/visibility/", doc, ui, {"category_ids": [-2000011, -2000220], "visible": False})
        assert res.status == 200 and res.data["message"] == "Hid 2 categories in 'Level 1'" and res.data["errors"] == []
        assert m["level1"].GetCategoryHidden(m["walls"].Id) and m["level1"].GetCategoryHidden(m["grids"].Id)
        res = api.post("/view_categories/visibility/", doc, ui, {"category_ids": [-2001260, -2000111, -2009999, 12345], "hidden": False})
        assert res.status == 200 and res.data["message"] == "Showed 1 category in 'Level 1'"
        errors = {e["category_id"]: e["error"] for e in res.data["errors"]}
        assert "cannot be hidden" in errors[-2000111] and "Not a model or annotation" in errors[-2009999] and 12345 in errors
        assert R.Transaction.log == [("commit", "Category visibility via MCP")] * 2

    def test_nothing_changed_is_409(self, m):
        res = m["api"].post("/view_categories/visibility/", m["doc"], m["uidoc"], {"category_ids": [-2000111], "visible": False})
        assert res.status == 409 and "cannot be hidden" in res.data["error"]
        res = m["api"].post("/view_categories/visibility/", m["doc"], m["uidoc"], {"category_ids": [-2000011], "visible": False, "view_name": "Level 1 - Furniture"})
        assert res.status == 409 and "view template" in res.data["error"]
        assert m["api"].post("/view_categories/visibility/", m["doc"], m["uidoc"], {"category_ids": []}).status == 400


class TestNoDocument:
    def test_every_handler_answers_503(self):
        api = R.Api()
        visibility.register_visibility_routes(api)
        for (path, method), fn in api.handlers.items():
            res = fn(None, None, R.Request({})) if method == "POST" else fn(None, None)
            assert res.status == 503, (path, method, res.status)
