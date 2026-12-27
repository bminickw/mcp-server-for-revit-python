"""A small stand-in for the Revit API, so the pyRevit route modules can run under CPython.

Only what revit_mcp/visibility.py touches is modelled. The point is to execute the
handlers' logic (view resolution, template locks, transactions, error branches),
not to emulate Revit faithfully.
"""
import importlib.util
import json
import os
import sys
import types


# ---- .NET generics -----------------------------------------------------------

class _Collection:
    def __init__(self):
        self._items = []

    def Add(self, item):
        if item not in self._items:
            self._items.append(item)

    def Contains(self, item):
        return item in self._items

    @property
    def Count(self):
        return len(self._items)

    def __iter__(self):
        return iter(list(self._items))

    def __len__(self):
        return len(self._items)


class _Generic:
    def __class_getitem__(cls, _item):
        return _Collection


HashSet = _Generic
NetList = _Generic


# ---- ids ---------------------------------------------------------------------

class ElementId:
    def __init__(self, value):
        self.Value = int(getattr(value, "value", value))

    @property
    def IntegerValue(self):
        return self.Value

    def __eq__(self, other):
        return isinstance(other, ElementId) and other.Value == self.Value

    def __hash__(self):
        return hash(("eid", self.Value))

    def __repr__(self):
        return "ElementId({})".format(self.Value)


ElementId.InvalidElementId = ElementId(-1)


class WorksetId:
    def __init__(self, value):
        self.IntegerValue = int(value)

    def __eq__(self, other):
        return isinstance(other, WorksetId) and other.IntegerValue == self.IntegerValue

    def __hash__(self):
        return hash(("wsid", self.IntegerValue))


class _Enum:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return "Enum.{}".format(self.name)

    __str__ = __repr__


class _EnumSpace:
    def __init__(self, *names):
        for n in names:
            setattr(self, n, _Enum(n))


# Builtin parameters/categories are "enum values" that ElementId() can wrap
class _BuiltIn:
    def __init__(self, name, value):
        self.name, self.value = name, value


class _BuiltInSpace:
    def __init__(self, base, *names):
        for i, n in enumerate(names):
            setattr(self, n, _BuiltIn(n, base - i))


# ---- elements ----------------------------------------------------------------

class Element:
    _next_id = 1000

    def __init__(self, name, eid=None):
        Element._next_id += 1
        self.Id = ElementId(eid if eid is not None else Element._next_id)
        self.Name = name


class View(Element):
    def __init__(self, name, eid=None, template=None, overrides_allowed=True, supports_filters=True,
                 is_template=False):
        Element.__init__(self, name, eid)
        self.IsTemplate = is_template
        self.ViewTemplateId = template.Id if template else ElementId.InvalidElementId
        self._template = template
        self._overrides_allowed = overrides_allowed
        self._supports_filters = supports_filters
        self.workset_vis = {}
        self.filters = []          # [ElementId]
        self.filter_enabled = {}
        self.filter_visible = {}
        self.hidden_categories = set()
        self.hidden_elements = set()
        self.non_hideable = set()
        self.uncontrolled = set()  # for templates: parameter ids the template does NOT control

    # worksets
    def GetWorksetVisibility(self, wsid):
        return self.workset_vis.get(wsid, DB.WorksetVisibility.UseGlobalSetting)

    def SetWorksetVisibility(self, wsid, setting):
        self.workset_vis[wsid] = setting

    def IsWorksetVisible(self, wsid):
        return self.workset_vis.get(wsid) != DB.WorksetVisibility.Hidden

    # filters
    def GetFilters(self):
        if not self._supports_filters:
            raise Exception("Filters are not supported for this view type")
        return list(self.filters)

    def IsFilterApplied(self, fid):
        return fid in self.filters

    def AddFilter(self, fid):
        if not self._overrides_allowed:
            raise Exception("Graphics overrides are not allowed")
        if fid not in self.filters:
            self.filters.append(fid)
            self.filter_enabled[fid] = True
            self.filter_visible[fid] = True

    def RemoveFilter(self, fid):
        self.filters.remove(fid)

    def GetIsFilterEnabled(self, fid):
        return self.filter_enabled.get(fid, True)

    def SetIsFilterEnabled(self, fid, flag):
        self.filter_enabled[fid] = flag

    def GetFilterVisibility(self, fid):
        return self.filter_visible.get(fid, True)

    def SetFilterVisibility(self, fid, flag):
        self.filter_visible[fid] = flag

    def GetFilterOverrides(self, fid):
        return types.SimpleNamespace(Halftone=False, Transparency=0,
                                     ProjectionLineColor=Color(255, 0, 0),
                                     SurfaceForegroundPatternColor=Color(0, 0, 255))

    def AreGraphicsOverridesAllowed(self):
        return self._overrides_allowed

    # categories
    def GetCategoryHidden(self, cid):
        return cid in self.hidden_categories

    def SetCategoryHidden(self, cid, hidden):
        if hidden:
            self.hidden_categories.add(cid)
        else:
            self.hidden_categories.discard(cid)

    def CanCategoryBeHidden(self, cid):
        return cid not in self.non_hideable

    # elements
    def HideElements(self, ids):
        for eid in ids:
            self.hidden_elements.add(eid)

    def UnhideElements(self, ids):
        for eid in ids:
            self.hidden_elements.discard(eid)

    # template side
    def GetNonControlledTemplateParameterIds(self):
        return [ElementId(p) for p in self.uncontrolled]


class Color:
    def __init__(self, r, g, b):
        self.Red, self.Green, self.Blue, self.IsValid = r, g, b, True


class FilterElement(Element):
    pass


class ParameterFilterElement(FilterElement):
    pass


class SelectionFilterElement(FilterElement):
    pass


class _LoadResult:
    def __init__(self, result):
        self.LoadResult = result


class RevitLinkType(Element):
    def __init__(self, name, loaded=True, path="C:\\Links\\x.rvt", nested=False):
        Element.__init__(self, name)
        self._loaded = loaded
        self.path = path
        self.IsNestedLink = nested
        self.calls = []

    def GetLinkedFileStatus(self):
        return DB.LinkedFileStatus.Loaded if self._loaded else DB.LinkedFileStatus.Unloaded

    def Reload(self):
        self.calls.append("reload")
        self._loaded = True
        return _LoadResult(_Enum("LinkLoaded"))

    def Unload(self, _cfg):
        self.calls.append("unload")
        self._loaded = False

    def GetExternalFileReference(self):
        path = self.path

        class _Ref:
            def GetAbsolutePath(self):
                return path
        return _Ref()


class RevitLinkInstance(Element):
    def __init__(self, link_type, name=None):
        Element.__init__(self, name or (link_type.Name + " : 1"))
        self._type = link_type

    def GetTypeId(self):
        return self._type.Id

    def IsHidden(self, view):
        return self.Id in view.hidden_elements

    def CanBeHidden(self, view):
        return True


class Category:
    def __init__(self, name, cid, kind, visible_in_ui=True, subs=0):
        self.Name = name
        self.Id = ElementId(cid)
        self.CategoryType = kind
        self.IsVisibleInUI = visible_in_ui
        self.SubCategories = types.SimpleNamespace(Size=subs)

    @staticmethod
    def GetCategory(doc, cid):
        return doc.categories_by_id.get(cid.Value)


class Workset:
    def __init__(self, wid, name, is_open=True, editable=False, owner=None, visible_by_default=True):
        self.Id = WorksetId(wid)
        self.Name = name
        self.IsOpen = is_open
        self.IsEditable = editable
        self.Owner = owner
        self.IsVisibleByDefault = visible_by_default


class WorksetTable:
    def __init__(self, doc):
        self.doc = doc

    def GetActiveWorksetId(self):
        return self.doc.active_workset

    def GetWorkset(self, wid):
        return next((w for w in self.doc.worksets if w.Id == wid), None)

    def SetActiveWorksetId(self, wid):
        self.doc.active_workset = wid


class Transaction:
    log = []

    def __init__(self, doc, name):
        self.doc, self.name = doc, name
        self.started = self.ended = False

    def Start(self):
        self.started = True
        self.doc.IsModifiable = True

    def Commit(self):
        self.ended = True
        self.doc.IsModifiable = False
        Transaction.log.append(("commit", self.name))

    def RollBack(self):
        self.ended = True
        self.doc.IsModifiable = False
        Transaction.log.append(("rollback", self.name))

    def HasStarted(self):
        return self.started

    def HasEnded(self):
        return self.ended


class FilteredElementCollector:
    def __init__(self, doc):
        self.doc = doc
        self.cls = None

    def OfClass(self, cls):
        self.cls = cls
        return self

    def ToElements(self):
        return [e for e in self.doc.elements if isinstance(e, self.cls)]


class FilteredWorksetCollector:
    def __init__(self, doc):
        self.doc = doc

    def OfKind(self, _kind):
        return list(self.doc.worksets)


class WorksharingUtils:
    calls = []

    @staticmethod
    def OpenWorksets(doc, ids):
        WorksharingUtils.calls.append(("open", sorted(i.IntegerValue for i in ids)))
        for w in doc.worksets:
            if w.Id in ids:
                w.IsOpen = True

    @staticmethod
    def CloseWorksets(doc, ids):
        WorksharingUtils.calls.append(("close", sorted(i.IntegerValue for i in ids)))
        for w in doc.worksets:
            if w.Id in ids:
                w.IsOpen = False


class ModelPathUtils:
    @staticmethod
    def ConvertModelPathToUserVisiblePath(path):
        return path


# ---- the DB namespace ----------------------------------------------------------

DB = types.SimpleNamespace(
    ElementId=ElementId, WorksetId=WorksetId, View=View, Element=Element, Color=Color,
    FilterElement=FilterElement, ParameterFilterElement=ParameterFilterElement,
    SelectionFilterElement=SelectionFilterElement, RevitLinkType=RevitLinkType,
    RevitLinkInstance=RevitLinkInstance, Category=Category, Transaction=Transaction,
    FilteredElementCollector=FilteredElementCollector, FilteredWorksetCollector=FilteredWorksetCollector,
    WorksharingUtils=WorksharingUtils, ModelPathUtils=ModelPathUtils, WorksetTable=WorksetTable,
    WorksetVisibility=_EnumSpace("Visible", "Hidden", "UseGlobalSetting"),
    WorksetKind=_EnumSpace("UserWorkset"),
    LinkedFileStatus=_EnumSpace("Loaded", "Unloaded", "NotFound"),
    CategoryType=_EnumSpace("Model", "Annotation", "AnalyticalModel", "Internal"),
    BuiltInParameter=_BuiltInSpace(-1006900, "VIS_GRAPHICS_MODEL", "VIS_GRAPHICS_ANNOTATION",
                                   "VIS_GRAPHICS_ANALYTICAL_MODEL", "VIS_GRAPHICS_FILTERS",
                                   "VIS_GRAPHICS_WORKSETS", "VIS_GRAPHICS_RVT_LINKS"),
    BuiltInCategory=_BuiltInSpace(-2001352, "OST_RvtLinks"),
)


# ---- document / routes ---------------------------------------------------------

class Document:
    def __init__(self, workshared=True):
        self.IsWorkshared = workshared
        self.IsModifiable = False
        self.elements = []
        self.worksets = []
        self.active_workset = WorksetId(0)
        self.categories = []
        self.categories_by_id = {}
        self.Settings = types.SimpleNamespace(Categories=self.categories)

    def add(self, element):
        self.elements.append(element)
        return element

    def add_category(self, cat):
        self.categories.append(cat)
        self.categories_by_id[cat.Id.Value] = cat
        return cat

    def GetElement(self, eid):
        return next((e for e in self.elements if e.Id == eid), None)

    def GetWorksetTable(self):
        return WorksetTable(self)


class Response:
    def __init__(self, data, status):
        self.data, self.status = data, status


class Request:
    def __init__(self, data=None):
        self.data = json.dumps(data) if data is not None else None


class Api:
    """Collects the handlers that register_*_routes registers."""

    def __init__(self):
        self.handlers = {}

    def route(self, path, methods=("GET",)):
        def deco(fn):
            for m in methods:
                self.handlers[(path, m)] = fn
            return fn
        return deco

    def post(self, path, doc, uidoc, body=None):
        return self.handlers[(path, "POST")](doc, uidoc, Request(body))

    def get(self, path, doc, uidoc):
        return self.handlers[(path, "GET")](doc, uidoc)


def load_module(name):
    """Import revit_mcp/<name>.py with the Revit stand-ins in place of pyrevit/System/utils."""
    root = os.path.join(os.path.dirname(__file__), "..", "..", "revit_mcp")
    pyrevit = types.ModuleType("pyrevit")
    pyrevit.DB = DB
    pyrevit.revit = types.SimpleNamespace()
    pyrevit.routes = types.SimpleNamespace(make_response=lambda data=None, status=200: Response(data, status))
    system = types.ModuleType("System")
    collections = types.ModuleType("System.Collections")
    generic = types.ModuleType("System.Collections.Generic")
    generic.HashSet = HashSet
    generic.List = NetList
    saved = {k: sys.modules.get(k) for k in ("pyrevit", "System", "System.Collections", "System.Collections.Generic", "utils")}
    sys.modules.update({"pyrevit": pyrevit, "System": system, "System.Collections": collections,
                        "System.Collections.Generic": generic})
    try:
        spec = importlib.util.spec_from_file_location("revit_stub_utils", os.path.join(root, "utils.py"))
        utils = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(utils)
        # normalize_string is written for IronPython 2 (unicode/str.decode); give it a CPython body.
        utils.normalize_string = lambda text: u"Unnamed" if text is None else str(text).strip()
        sys.modules["utils"] = utils
        spec = importlib.util.spec_from_file_location("revit_stub_" + name, os.path.join(root, name + ".py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        # The module imports System.Collections.Generic lazily inside functions, so the
        # .NET stand-ins stay registered; only a real "utils" module is put back.
        if saved["utils"] is not None:
            sys.modules["utils"] = saved["utils"]
        else:
            sys.modules.pop("utils", None)
