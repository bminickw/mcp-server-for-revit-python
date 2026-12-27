# -*- coding: utf-8 -*-
"""A fake pyRevit Routes server for trying Revit Remote without Revit.

It mimics the JSON shapes of the real routes closely enough for the phone
app and the MCP tools, keeps a small in-memory "model" so edits are visible,
and draws simple PNG floor plans in pure Python (no Pillow needed).
"""

import base64
import copy
import json
import os
import re
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

# ---- tiny PNG rasteriser ---------------------------------------------------------


class Canvas:
    def __init__(self, width, height, background=(255, 255, 255)):
        self.w, self.h = width, height
        self.px = bytearray(background * width * height)

    def set(self, x, y, color):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            self.px[i : i + 3] = bytes(color)

    def rect(self, x0, y0, x1, y1, color, thickness=3):
        for t in range(thickness):
            for x in range(x0, x1 + 1):
                self.set(x, y0 + t, color)
                self.set(x, y1 - t, color)
            for y in range(y0, y1 + 1):
                self.set(x0 + t, y, color)
                self.set(x1 - t, y, color)

    def fill(self, x0, y0, x1, y1, color):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.set(x, y, color)

    def line(self, x0, y0, x1, y1, color, thickness=2):
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        steps = max(dx, dy, 1)
        for s in range(steps + 1):
            x = x0 + (x1 - x0) * s // steps
            y = y0 + (y1 - y0) * s // steps
            for ox in range(thickness):
                for oy in range(thickness):
                    self.set(x + ox, y + oy, color)

    def png(self):
        raw = bytearray()
        stride = self.w * 3
        for y in range(self.h):
            raw.append(0)
            raw.extend(self.px[y * stride : (y + 1) * stride])

        def chunk(tag, data):
            body = tag + data
            return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

        return (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b"")
        )


def draw_plan(title_seed, kind="plan"):
    c = Canvas(900, 640)
    ink = (40, 44, 52)
    wall = (30, 30, 30)
    accent = (14, 165, 233)
    light = (226, 232, 240)
    seed = sum(ord(ch) for ch in title_seed)
    if kind == "3d":
        # a faux axonometric box building
        c.fill(0, 0, 899, 639, (248, 250, 252))
        ox, oy = 220, 140
        c.line(ox, oy + 300, ox + 300, oy + 400, wall, 3)
        c.line(ox + 300, oy + 400, ox + 560, oy + 280, wall, 3)
        c.line(ox, oy + 300, ox, oy + 60, wall, 3)
        c.line(ox + 300, oy + 400, ox + 300, oy + 160, wall, 3)
        c.line(ox + 560, oy + 280, ox + 560, oy + 40, wall, 3)
        c.line(ox, oy + 60, ox + 300, oy + 160, wall, 3)
        c.line(ox + 300, oy + 160, ox + 560, oy + 40, wall, 3)
        c.line(ox, oy + 60, ox + 260, oy - 60, wall, 3)
        c.line(ox + 260, oy - 60, ox + 560, oy + 40, wall, 3)
        for i in range(1, 5):
            y = oy + 300 - i * 50
            c.line(ox + 20, y + 7, ox + 60, y + 20, accent, 2)
            c.line(ox + 80, y + 27, ox + 120, y + 40, accent, 2)
            c.line(ox + 340, y - 20, ox + 380, y - 38, accent, 2)
            c.line(ox + 420, y - 56, ox + 460, y - 74, accent, 2)
        return c.png()
    if kind == "section":
        c.fill(0, 0, 899, 639, (250, 250, 250))
        c.line(60, 560, 840, 560, wall, 4)
        for i in range(4):
            y = 560 - (i + 1) * 110
            c.line(80, y, 820, y, wall, 3)
            c.line(90, y + 8, 810, y + 8, light, 2)
        c.line(80, 120, 80, 560, wall, 4)
        c.line(820, 120, 820, 560, wall, 4)
        c.line(80, 120, 450, 40, wall, 4)
        c.line(450, 40, 820, 120, wall, 4)
        for i in range(4):
            y = 560 - (i + 1) * 110 + 30
            for x in range(140, 800, 160):
                c.rect(x, y, x + 70, y + 60, accent, 2)
        return c.png()
    # floor plan
    c.fill(0, 0, 899, 639, (255, 255, 255))
    c.rect(80, 70, 820, 570, wall, 6)
    c.line(80, 320 + seed % 40, 820, 320 + seed % 40, wall, 5)
    c.line(420 + seed % 60, 70, 420 + seed % 60, 570, wall, 5)
    c.line(620, 320 + seed % 40, 620, 570, wall, 4)
    for x in range(140, 800, 120):  # doors
        c.line(x, 70, x + 40, 70, (255, 255, 255), 6)
        c.line(x, 70, x, 110, ink, 2)
    for y in range(140, 540, 90):  # windows
        c.line(80, y, 80, y + 50, accent, 6)
        c.line(820, y, 820, y + 50, accent, 6)
    c.rect(130, 120, 300, 230, light, 2)  # furniture
    c.rect(150, 400, 260, 520, light, 2)
    c.rect(680, 380, 790, 500, light, 2)
    for i in range(1, 8):  # grid lines
        x = 80 + i * 105
        c.line(x, 20, x, 60, (120, 120, 120), 1)
        c.rect(x - 14, 8, x + 14, 36, (120, 120, 120), 1)
    return c.png()


# ---- fake model ----------------------------------------------------------------

LEVELS = [
    {"name": "Level 0 - Garage", "elevation": -10.0, "id": 30},
    {"name": "Level 1", "elevation": 0.0, "id": 31},
    {"name": "Level 2", "elevation": 12.0, "id": 32},
    {"name": "Roof", "elevation": 24.0, "id": 33},
]

VIEWS = {
    "floor_plans": ["Level 0 - Garage", "Level 1", "Level 1 - Furniture", "Level 2", "Roof", "Site"],
    "ceiling_plans": ["Level 1 RCP", "Level 2 RCP"],
    "elevations": ["North", "South", "East", "West"],
    "sections": ["Section A-A", "Section B-B", "Stair Section"],
    "3d_views": ["{3D}", "Exterior Perspective", "Structure Only"],
    "drafting_views": ["Typical Wall Detail"],
    "schedules": ["Door Schedule", "Room Schedule", "Wall Schedule"],
    "other": ["A101 - Ground Floor Plan", "A201 - Elevations"],
}


DEMO_ELEMENTS_ENV = "REVIT_REMOTE_DEMO_ELEMENTS"


def _default_extras(cat):
    """Typed extra parameters: (value, storage_type, read_only)."""
    return {
        "Area": ("132 SF", "Double", True),
        "Volume": ("88.0 CF", "Double", True),
        "Unconnected Height": ("10' 0\"", "Double", False),
        "Room Bounding": ("Yes" if cat == "Walls" else "No", "Integer", False),
    }


def _make_elements(total=None):
    """Build the demo model. ``total`` (or the REVIT_REMOTE_DEMO_ELEMENTS env
    var) pads the 62 hand-written elements out to a large model so the app
    can be exercised against views with tens of thousands of elements."""
    elements = []
    eid = 2000
    cats = [
        ("Walls", "Basic Wall", ["Generic - 8\"", "Exterior - Brick on CMU", "Interior - 4 7/8\" Partition"]),
        ("Doors", "Single-Flush", ["36\" x 84\"", "32\" x 84\""]),
        ("Windows", "Fixed", ["36\" x 48\"", "24\" x 72\""]),
        ("Furniture", "Desk", ["60\" x 30\"", "72\" x 36\""]),
        ("Floors", "Floor", ["Generic 12\"", "Wood Joist 10\" - Wood Finish"]),
        ("Rooms", "Room", ["Room"]),
        ("Columns", "Rectangular Column", ["24\" x 24\""]),
        ("Plumbing Fixtures", "Sink", ["Kitchen - Double", "Lavatory"]),
    ]
    marks = iter(range(1, 500))
    for cat, family, types in cats:
        count = {"Walls": 14, "Doors": 9, "Windows": 11, "Furniture": 7, "Floors": 3, "Rooms": 6, "Columns": 8, "Plumbing Fixtures": 4}[cat]
        for i in range(count):
            eid += 1
            level = LEVELS[1 + (i % 2)]
            type_name = types[i % len(types)]
            elements.append(
                {
                    "element_id": eid,
                    "name": type_name,
                    "category": cat,
                    "category_id": -2000000 - len(cat),
                    "type_name": type_name,
                    "family_name": family,
                    "level": level["name"],
                    "level_id": level["id"],
                    "parameters": {
                        "Comments": "",
                        "Mark": str(next(marks)),
                        "Phase Created": "New Construction",
                        "Level": level["name"],
                    },
                    # typed extras: (value, storage_type, read_only)
                    "extras": _default_extras(cat),
                }
            )
    if total is None:
        try:
            total = int(os.environ.get(DEMO_ELEMENTS_ENV, "0") or 0)
        except ValueError:
            total = 0
    n = len(elements)
    while len(elements) < total:
        i = len(elements)
        cat, family, types = cats[i % len(cats)]
        level = LEVELS[1 + (i % 2)]
        eid += 1
        elements.append(
            {
                "element_id": eid,
                "name": "{} {}".format(types[i % len(types)], i - n + 1),
                "category": cat,
                "category_id": -2000000 - len(cat),
                "type_name": types[i % len(types)],
                "family_name": family,
                "level": level["name"],
                "level_id": level["id"],
                "parameters": {"Comments": "", "Mark": str(i), "Phase Created": "New Construction", "Level": level["name"]},
                # extras are created on first use to keep a 100k model light
            }
        )
    return elements


READ_ONLY_PARAMS = ("Level", "Phase Created", "Area", "Volume")


class DemoState:
    def __init__(self):
        self.elements = _make_elements()
        self.selection = [self.elements[0]["element_id"], self.elements[1]["element_id"]]
        self.active_view = "Level 1"
        self.title = "Demo Tower.rvt"
        self.cloud = {"region": "US", "project_guid": "b1f2c3d4-0000-4000-8000-00000000c10d",
                      "model_guid": "9e8d7c6b-0000-4000-8000-00000000de10"}
        self.file_path = ""
        self.central_path = None
        # worksets: model-wide open state + per-view visibility setting
        self.worksets = [
            {"workset_id": 0, "name": "Architecture", "is_open": True, "is_editable": True, "owner": "bminick", "is_active": True, "visible_by_default": True},
            {"workset_id": 1, "name": "Shared Levels and Grids", "is_open": True, "is_editable": False, "owner": "jlee", "is_active": False, "visible_by_default": True},
            {"workset_id": 2, "name": "Structure", "is_open": True, "is_editable": False, "owner": None, "is_active": False, "visible_by_default": True},
            {"workset_id": 3, "name": "MEP - Mechanical", "is_open": False, "is_editable": False, "owner": None, "is_active": False, "visible_by_default": True},
            {"workset_id": 4, "name": "Site & Landscape", "is_open": True, "is_editable": False, "owner": "mkhan", "is_active": False, "visible_by_default": False},
            {"workset_id": 5, "name": "Furniture & Equipment", "is_open": True, "is_editable": True, "owner": None, "is_active": False, "visible_by_default": True},
        ]
        self.workset_view_visibility = {}  # (view_name, workset_id) -> visible|hidden|default
        self.filters = [
            {"filter_id": 9001, "name": "Fire Rated Walls", "kind": "rule", "line_color": "#D32F2F", "fill_color": "#FFCDD2"},
            {"filter_id": 9002, "name": "Existing Phase", "kind": "rule", "line_color": None, "fill_color": None, "halftone": True},
            {"filter_id": 9003, "name": "Mechanical Ducts", "kind": "rule", "line_color": "#1E88E5", "fill_color": None},
            {"filter_id": 9004, "name": "Plumbing Fixtures", "kind": "rule", "line_color": "#43A047", "fill_color": None},
            {"filter_id": 9005, "name": "Clash Set 2024-11", "kind": "selection", "line_color": "#FB8C00", "fill_color": "#FFE0B2"},
            {"filter_id": 9006, "name": "Demolished", "kind": "rule", "line_color": "#757575", "fill_color": None, "halftone": True},
        ]
        # view -> list of {filter_id, enabled, visible}
        self.view_filters = {
            "Level 1": [{"filter_id": 9001, "enabled": True, "visible": True}, {"filter_id": 9002, "enabled": True, "visible": False}, {"filter_id": 9005, "enabled": False, "visible": True}],
            "Level 2": [{"filter_id": 9001, "enabled": True, "visible": True}],
            "Level 1 RCP": [{"filter_id": 9003, "enabled": True, "visible": True}],
        }
        self.templated_views = {"Level 1 - Furniture"}
        self.links = [
            {"link_id": 8101, "type_id": 8001, "name": "CLT101-STR.rvt", "instance_name": "CLT101-STR.rvt : 1", "loaded": True, "status": "Loaded", "nested": False, "path": "BIM 360://CLT101/CLT101-STR.rvt"},
            {"link_id": 8102, "type_id": 8002, "name": "CLT101-MEP.rvt", "instance_name": "CLT101-MEP.rvt : 1", "loaded": True, "status": "Loaded", "nested": False, "path": "BIM 360://CLT101/CLT101-MEP.rvt"},
            {"link_id": 8103, "type_id": 8003, "name": "SITE-SURVEY.rvt", "instance_name": "SITE-SURVEY.rvt : 1", "loaded": False, "status": "Unloaded", "nested": False, "path": "C:\\Projects\\CLT101\\Links\\SITE-SURVEY.rvt"},
        ]
        self.hidden_links = {}  # view_name -> set(link_id)
        model_cats = ["Air Terminals", "Casework", "Ceilings", "Columns", "Curtain Panels", "Curtain Wall Mullions", "Doors", "Ducts",
                      "Duct Fittings", "Electrical Equipment", "Electrical Fixtures", "Entourage", "Floors", "Furniture", "Furniture Systems",
                      "Generic Models", "Lighting Fixtures", "Mass", "Mechanical Equipment", "Parking", "Pipes", "Pipe Fittings", "Planting",
                      "Plumbing Fixtures", "Railings", "Ramps", "Roofs", "Rooms", "RVT Links", "Site", "Specialty Equipment", "Stairs",
                      "Structural Beam Systems", "Structural Columns", "Structural Foundations", "Structural Framing", "Topography", "Walls", "Windows"]
        anno_cats = ["Area Tags", "Callouts", "Color Fill Legends", "Detail Items", "Dimensions", "Door Tags", "Elevations", "Generic Annotations",
                     "Grids", "Keynote Tags", "Levels", "Lines", "Matchline", "Reference Planes", "Revision Clouds", "Room Tags", "Scope Boxes",
                     "Section Boxes", "Sections", "Spot Elevations", "Text Notes", "Title Blocks", "View Titles", "Wall Tags", "Window Tags"]
        self.categories = (
            [{"category_id": -2000000 - i, "name": n, "kind": "model"} for i, n in enumerate(model_cats, 1)]
            + [{"category_id": -2000100 - i, "name": n, "kind": "annotation"} for i, n in enumerate(anno_cats, 1)]
        )
        self.hidden_categories = {"Level 1": {-2000000 - (model_cats.index("Topography") + 1), -2000100 - (anno_cats.index("Reference Planes") + 1)}}

    def find(self, element_id):
        try:
            key = int(element_id)
        except (TypeError, ValueError):
            return None
        index = getattr(self, "_index", None)
        if index is None or len(index) != len(self.elements):
            index = self._index = {e["element_id"]: e for e in self.elements}
        return index.get(key)

    @staticmethod
    def extras(e):
        if "extras" not in e:
            e["extras"] = _default_extras(e["category"])
        return e["extras"]

    def summary(self, e):
        return {k: e[k] for k in ("element_id", "name", "category", "type_name", "level")}

    # ---- visibility -------------------------------------------------------
    def view_for(self, data):
        """View named in a request, or the active view; None when unknown."""
        name = data.get("view_name")
        if data.get("view_id") is not None and not name:
            try:
                idx = int(data["view_id"]) - 7001
                names = [n for group in VIEWS.values() for n in group]
                name = names[idx] if 0 <= idx < len(names) else None
            except (TypeError, ValueError):
                name = None
            if not name:
                return None  # an id that names no view is an error, like Revit's 404
        if not name:
            name = self.active_view
        return name if name in [n for group in VIEWS.values() for n in group] else None

    def worksets_response(self, view_name):
        rows = []
        for ws in self.worksets:
            row = dict(ws)
            setting = self.workset_view_visibility.get((view_name, ws["workset_id"]), "default")
            row["view_visibility"] = setting
            row["visible_in_view"] = ws["is_open"] and (setting == "visible" or (setting == "default" and ws["visible_by_default"]))
            rows.append(row)
        return {"status": "success", "workshared": True, "worksets": rows, "count": len(rows), "view_name": view_name,
                "view_id": 7001, "locked_by_template": view_name in self.templated_views}

    def filters_response(self, view_name):
        applied = []
        by_id = {f["filter_id"]: f for f in self.filters}
        for entry in self.view_filters.get(view_name, []):
            row = dict(by_id[entry["filter_id"]])
            row.update(entry)
            applied.append(row)
        applied_ids = {a["filter_id"] for a in applied}
        available = [{"filter_id": f["filter_id"], "name": f["name"], "kind": f["kind"]} for f in self.filters if f["filter_id"] not in applied_ids]
        return {"status": "success", "view_name": view_name, "view_id": 7001, "filters": applied, "available_filters": available,
                "locked_by_template": view_name in self.templated_views, "overrides_allowed": "Schedule" not in view_name}

    def links_response(self, view_name):
        hidden = self.hidden_links.get(view_name, set())
        rows = []
        for link in self.links:
            row = dict(link)
            row["hidden_in_view"] = link["link_id"] in hidden
            row["visible_in_view"] = link["loaded"] and link["link_id"] not in hidden
            rows.append(row)
        return {"status": "success", "links": rows, "count": len(rows), "view_name": view_name, "view_id": 7001,
                "links_category_hidden": False, "locked_by_template": view_name in self.templated_views}

    def categories_response(self, view_name):
        hidden = self.hidden_categories.get(view_name, set())
        groups = {"model": [], "annotation": [], "analytical": []}
        for cat in self.categories:
            row = dict(cat)
            row["hidden"] = cat["category_id"] in hidden
            groups[cat["kind"]].append(row)
        locked = view_name in self.templated_views
        return {"status": "success", "view_name": view_name, "view_id": 7001, "model": groups["model"], "annotation": groups["annotation"],
                "analytical": [], "locked_by_template": {"model": locked, "annotation": locked, "analytical": locked}}

    def selection_response(self, data):
        limit = int(data.get("limit", 5000) or 5000)
        search = str(data.get("search") or "").strip().lower()
        category = data.get("category") or None
        selected = set(self.selection)
        els, counts, matched = [], {}, 0
        for e in self.elements:
            if e["element_id"] not in selected:
                continue
            counts[e["category"]] = counts.get(e["category"], 0) + 1
            if category and e["category"] != category:
                continue
            if search and search not in "{} {} {}".format(e["name"], e["category"], e["element_id"]).lower():
                continue
            matched += 1
            if len(els) < limit:
                els.append(self.summary(e))
        return {"status": "success", "count": len(selected), "matched_elements": matched,
                "returned_elements": len(els), "limit": limit, "truncated": len(els) < matched,
                "elements": els, "category_counts": counts}

    def info(self, e):
        params = [
            {"name": k, "value": v, "storage_type": "String", "is_read_only": k in READ_ONLY_PARAMS}
            for k, v in sorted(e["parameters"].items())
        ]
        params += [
            {"name": k, "value": v[0], "storage_type": v[1], "is_read_only": v[2]}
            for k, v in sorted(STATE.extras(e).items())
        ]
        out = self.summary(e)
        out.update(
            {
                "status": "success",
                "bounding_box": {"min": [0, 0, 0], "max": [12.5, 0.67, 10]},
                "parameters": params,
                "type_parameters": [
                    {"name": "Width", "value": "0' 8\"", "storage_type": "Double", "is_read_only": True},
                    {"name": "Function", "value": "Exterior", "storage_type": "Integer", "is_read_only": True},
                    {"name": "Type Mark", "value": "W1", "storage_type": "String", "is_read_only": False},
                ],
            }
        )
        return out


STATE = DemoState()


class DemoHandler(BaseHTTPRequestHandler):
    server_version = "DemoRevitRoutes/1.0"

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _send(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def _path(self):
        path = self.path.split("?")[0]
        prefix = "/revit_mcp"
        return path[len(prefix):] if path.startswith(prefix) else path

    def do_GET(self):
        path = self._path()
        if path == "/status/":
            return self._send({"status": "active", "health": "healthy", "revit_available": True,
                               "document_title": STATE.title, "revit_version": "Autodesk Revit 2025 (demo)",
                               "api_name": "revit_mcp"})
        if path == "/model_info/":
            counts = {}
            for e in STATE.elements:
                counts[e["category"].replace(" ", "_")] = counts.get(e["category"].replace(" ", "_"), 0) + 1
            rooms = [e for e in STATE.elements if e["category"] == "Rooms"]
            return self._send({
                "status": "success",
                "project_info": {"name": "Demo Tower", "number": "2025-014", "client": "Spatial BIM", "file_name": STATE.title},
                "element_summary": {"total_elements": len(STATE.elements), "by_category": counts},
                "model_health": {"total_warnings": 7, "critical_warnings": 1, "unplaced_rooms": 1},
                "spatial_organization": {
                    "levels": [{"name": l["name"], "elevation": l["elevation"]} for l in LEVELS],
                    "rooms": [{"name": n, "number": str(101 + i), "level": r["level"], "is_placed": i != 5, "area": 120 + 17 * i}
                              for i, (n, r) in enumerate(zip(["Lobby", "Office", "Meeting", "Kitchen", "Storage", "Unplaced"], rooms))],
                    "room_count": len(rooms),
                },
                "documentation": {"total_views": 24, "view_breakdown": {"floor_plans": 6, "elevations": 4, "sections": 3, "3d_views": 3, "schedules": 3}, "sheets_count": 2},
                "linked_models": {"count": 1, "models": [{"name": "Demo Tower - Structure.rvt", "status": "Loaded", "is_loaded": True, "is_pinned": True}]},
            })
        if path == "/document_info/":
            return self._send({
                "status": "success", "document_title": STATE.title, "file_path": STATE.file_path,
                "is_workshared": bool(STATE.cloud or STATE.central_path), "is_cloud": bool(STATE.cloud),
                "is_detached": False, "is_family": False, "cloud": STATE.cloud, "central_path": STATE.central_path,
                "username": "demo-user", "revit_version": "Autodesk Revit 2025 (demo)"})
        if path == "/list_levels/":
            return self._send({"status": "success", "levels": LEVELS, "total_levels": len(LEVELS)})
        if path == "/list_views/":
            total = sum(len(v) for v in VIEWS.values())
            return self._send({"status": "success", "views_by_type": VIEWS, "total_exportable_views": total})
        if path == "/current_view_info/":
            return self._send({"status": "success", "view_info": {
                "view_name": STATE.active_view, "view_type": "FloorPlan", "view_id": 7001, "is_template": False,
                "scale": 96, "crop_box_active": False, "view_family_type": "Floor Plan", "detail_level": "Medium", "discipline": "Architectural"}})
        if path.startswith("/get_view/"):
            name = unquote(path[len("/get_view/"):])
            all_names = [n for group in VIEWS.values() for n in group]
            if name not in all_names:
                return self._send({"error": "View '{}' not found".format(name), "available_views": all_names[:20]}, 404)
            kind = "3d" if name in VIEWS["3d_views"] else "section" if name in VIEWS["sections"] + VIEWS["elevations"] else "plan"
            png = draw_plan(name, kind)
            return self._send({"image_data": base64.b64encode(png).decode("ascii"), "content_type": "image/png",
                               "view_name": name, "file_size_bytes": len(png), "export_success": True})
        if path == "/selected_elements/":
            return self._send(STATE.selection_response({}))
        if path.startswith("/element_info/"):
            e = STATE.find(path[len("/element_info/"):])
            if not e:
                return self._send({"error": "Element not found"}, 404)
            return self._send(STATE.info(e))
        if path == "/worksets/":
            return self._send(STATE.worksets_response(STATE.active_view))
        if path == "/view_filters/":
            return self._send(STATE.filters_response(STATE.active_view))
        if path == "/links/":
            return self._send(STATE.links_response(STATE.active_view))
        if path == "/view_categories/":
            return self._send(STATE.categories_response(STATE.active_view))
        if path == "/list_family_categories/":
            cats = {}
            for e in STATE.elements:
                cats[e["category"]] = cats.get(e["category"], 0) + 1
            return self._send({"status": "success", "categories": cats, "total_categories": len(cats)})
        return self._send({"error": "Unknown route {}".format(path)}, 404)

    def do_POST(self):
        path = self._path()
        data = self._body()
        if path == "/current_view_elements/":
            limit = int(data.get("limit", 5000))
            search = str(data.get("search") or "").strip().lower()
            category = data.get("category") or None
            counts = {}
            els = []
            matched = 0
            for e in STATE.elements:
                counts[e["category"]] = counts.get(e["category"], 0) + 1
                if category and e["category"] != category:
                    continue
                if search and search not in "{} {} {}".format(e["name"], e["category"], e["element_id"]).lower():
                    continue
                matched += 1
                if len(els) >= limit:
                    continue
                row = {"element_id": e["element_id"], "name": e["name"], "category": e["category"], "category_id": e["category_id"]}
                if data.get("include_levels"):
                    row["level"], row["level_id"] = e["level"], e["level_id"]
                els.append(row)
            return self._send({"status": "success", "view_name": STATE.active_view, "view_id": 7001,
                               "total_elements": len(STATE.elements), "matched_elements": matched,
                               "returned_elements": len(els), "limit": limit, "search": search or None,
                               "category": category, "truncated": len(els) < matched, "elements": els,
                               "category_counts": counts})
        if path == "/selected_elements/":
            return self._send(STATE.selection_response(data))
        if path in ("/worksets/", "/view_filters/", "/links/", "/view_categories/"):
            view_name = STATE.view_for(data)
            if view_name is None:
                return self._send({"error": "View not found"}, 404)
            if path == "/worksets/":
                return self._send(STATE.worksets_response(view_name))
            if path == "/view_filters/":
                return self._send(STATE.filters_response(view_name))
            if path == "/view_categories/":
                return self._send(STATE.categories_response(view_name))
            return self._send(STATE.links_response(view_name))
        if path == "/view_categories/visibility/":
            view_name = STATE.view_for(data)
            if view_name is None:
                return self._send({"error": "View not found"}, 404)
            if view_name in STATE.templated_views:
                return self._send({"error": "Model categories in '{}' are controlled by its view template".format(view_name)}, 409)
            ids = {int(i) for i in data.get("category_ids", [])} & {c["category_id"] for c in STATE.categories}
            if not ids:
                return self._send({"error": "category_ids is required"}, 400)
            hidden = STATE.hidden_categories.setdefault(view_name, set())
            visible = bool(data.get("visible", True))
            if visible:
                hidden -= ids
            else:
                hidden |= ids
            result = STATE.categories_response(view_name)
            result["message"] = "{} {} categor{} in '{}'".format("Showed" if visible else "Hid", len(ids), "y" if len(ids) == 1 else "ies", view_name)
            result["errors"] = []
            return self._send(result)
        if path == "/worksets/open/":
            ids = {int(i) for i in data.get("workset_ids", [])}
            if not ids:
                return self._send({"error": "workset_ids is required"}, 400)
            open_them = bool(data.get("open", True))
            touched = 0
            for ws in STATE.worksets:
                if ws["workset_id"] in ids:
                    if not open_them and ws["is_active"]:
                        return self._send({"error": "The active workset '{}' cannot be closed. Make another workset active first.".format(ws["name"])}, 400)
                    ws["is_open"] = open_them
                    touched += 1
            return self._send({"status": "success", "message": "{} {} workset(s)".format("Opened" if open_them else "Closed", touched),
                               "open": open_them, "worksets": STATE.worksets_response(STATE.active_view)["worksets"]})
        if path == "/worksets/visibility/":
            view_name = STATE.view_for(data)
            if view_name is None:
                return self._send({"error": "View not found"}, 404)
            if view_name in STATE.templated_views:
                return self._send({"error": "Workset visibility in '{}' is controlled by its view template. Edit the template or detach it first.".format(view_name)}, 409)
            wanted = data.get("visibility")
            if wanted not in ("visible", "hidden", "default"):
                return self._send({"error": "visibility must be visible, hidden or default"}, 400)
            ids = {int(i) for i in data.get("workset_ids", [])}
            for wid in ids:
                STATE.workset_view_visibility[(view_name, wid)] = wanted
            return self._send({"status": "success", "message": "Set {} workset(s) to {} in '{}'".format(len(ids), wanted, view_name),
                               "visibility": wanted, "worksets": STATE.worksets_response(view_name)["worksets"]})
        if path == "/worksets/active/":
            try:
                wid = int(data.get("workset_id"))
            except (TypeError, ValueError):
                return self._send({"error": "workset_id is required"}, 400)
            target = next((w for w in STATE.worksets if w["workset_id"] == wid), None)
            if target is None or not target["is_open"]:
                return self._send({"error": "Only an open workset can be made active"}, 400)
            for ws in STATE.worksets:
                ws["is_active"] = ws is target
            return self._send({"status": "success", "message": "Active workset is now '{}'".format(target["name"]), "workset_id": wid})
        if path in ("/view_filters/set/", "/view_filters/add/", "/view_filters/remove/"):
            view_name = STATE.view_for(data)
            if view_name is None:
                return self._send({"error": "View not found"}, 404)
            try:
                fid = int(data.get("filter_id"))
            except (TypeError, ValueError):
                return self._send({"error": "filter_id is required"}, 400)
            flt = next((f for f in STATE.filters if f["filter_id"] == fid), None)
            if flt is None:
                return self._send({"error": "Filter not found"}, 404)
            if view_name in STATE.templated_views:
                return self._send({"error": "Filters in '{}' are controlled by its view template. Edit the template or detach it first.".format(view_name)}, 409)
            applied = STATE.view_filters.setdefault(view_name, [])
            entry = next((a for a in applied if a["filter_id"] == fid), None)
            if path == "/view_filters/remove/":
                if entry:
                    applied.remove(entry)
                message = "Removed filter '{}'".format(flt["name"])
            else:
                if entry is None:
                    entry = {"filter_id": fid, "enabled": True, "visible": True}
                    applied.append(entry)
                changes = []
                if path == "/view_filters/set/":
                    if data.get("enabled") is not None:
                        entry["enabled"] = bool(data["enabled"]); changes.append("enabled" if entry["enabled"] else "disabled")
                    if data.get("visible") is not None:
                        entry["visible"] = bool(data["visible"]); changes.append("visible" if entry["visible"] else "hidden")
                    message = "Filter '{}' {}".format(flt["name"], " and ".join(changes) or "unchanged")
                else:
                    message = "Added filter '{}'".format(flt["name"])
            result = STATE.filters_response(view_name)
            result["message"] = message
            return self._send(result)
        if path == "/links/load/":
            ids = {int(i) for i in data.get("link_ids", [])}
            load = bool(data.get("load", True))
            done = []
            for link in STATE.links:
                if link["link_id"] in ids or link["type_id"] in ids:
                    link["loaded"] = load
                    link["status"] = "Loaded" if load else "Unloaded"
                    done.append({"link_id": link["link_id"], "name": link["name"], "result": link["status"]})
            if not done:
                return self._send({"error": "Not a Revit link"}, 400)
            return self._send({"status": "success", "message": "{} {} link(s)".format("Loaded" if load else "Unloaded", len(done)),
                               "load": load, "results": done, "errors": [], "links": STATE.links_response(STATE.active_view)["links"]})
        if path == "/links/visibility/":
            view_name = STATE.view_for(data)
            if view_name is None:
                return self._send({"error": "View not found"}, 404)
            if view_name in STATE.templated_views:
                return self._send({"error": "Link visibility in '{}' is controlled by its view template. Edit the template or detach it first.".format(view_name)}, 409)
            ids = {int(i) for i in data.get("link_ids", [])}
            known = {l["link_id"] for l in STATE.links}
            ids &= known
            if not ids:
                return self._send({"error": "link_ids must name Revit link instances"}, 400)
            hidden = STATE.hidden_links.setdefault(view_name, set())
            visible = bool(data.get("visible", True))
            if visible:
                hidden -= ids
            else:
                hidden |= ids
            return self._send({"status": "success", "message": "{} {} link(s) in '{}'".format("Showed" if visible else "Hid", len(ids), view_name),
                               "visible": visible, "links": STATE.links_response(view_name)["links"]})
        if path == "/select_elements/":
            STATE.selection = [int(i) for i in data.get("element_ids", [])]
            return self._send({"status": "success", "message": "Selected {} element(s)".format(len(STATE.selection)), "selected_count": len(STATE.selection)})
        if path == "/set_parameter/":
            results = []
            for raw in data.get("element_ids", []):
                e = STATE.find(raw)
                if not e:
                    results.append({"element_id": raw, "success": False, "error": "Element not found"})
                    continue
                name = data.get("parameter_name")
                value = data.get("value")
                extras = STATE.extras(e)
                if name in READ_ONLY_PARAMS or (name in extras and extras[name][2]):
                    results.append({"element_id": raw, "success": False, "error": "Parameter '{}' is read-only".format(name)})
                    continue
                if name in extras:
                    kind = extras[name][1]
                    if kind == "Integer":
                        value = "Yes" if str(value) in ("1", "True", "true", "Yes") else "No"
                    elif kind == "Double" and not str(value).strip():
                        results.append({"element_id": raw, "success": False, "error": "A length is required"})
                        continue
                    extras[name] = (value, kind, False)
                elif name in e["parameters"]:
                    e["parameters"][name] = "" if value is None else str(value)
                else:
                    results.append({"element_id": raw, "success": False, "error": "Parameter '{}' not found on element".format(name)})
                    continue
                results.append({"element_id": raw, "success": True, "new_value": value})
            ok = sum(1 for r in results if r["success"])
            payload = {"status": "success" if ok else "error", "parameter_name": data.get("parameter_name"),
                       "message": "Updated '{}' on {} of {} element(s)".format(data.get("parameter_name"), ok, len(results)),
                       "succeeded": ok, "failed": len(results) - ok, "results": results}
            if len(results) > 500:
                payload["results"] = [r for r in results if not r["success"]][:500]
                payload["results_truncated"] = True
            return self._send(payload, 200 if ok else 400)
        if path == "/delete_elements/":
            ids = {int(i) for i in data.get("element_ids", [])}
            before = len(STATE.elements)
            STATE.elements = [e for e in STATE.elements if e["element_id"] not in ids]
            STATE.selection = [i for i in STATE.selection if i not in ids]
            return self._send({"status": "success", "deleted_count": before - len(STATE.elements),
                               "message": "Deleted {} element(s) (including dependents)".format(before - len(STATE.elements))})
        if path == "/activate_view/":
            name = data.get("view_name")
            all_names = [n for group in VIEWS.values() for n in group]
            if name not in all_names:
                return self._send({"error": "View not found"}, 404)
            STATE.active_view = name
            return self._send({"status": "success", "message": "Activated view '{}'".format(name), "view_name": name, "view_id": 7001})
        if path == "/open_document/":
            cloud = data.get("cloud") or {}
            if cloud and not all(re.match(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$", str(cloud.get(k) or "").strip("{}")) for k in ("project_guid", "model_guid")):
                return self._send({"error": "project_guid/model_guid is not a valid GUID (expected 8-4-4-4-12 hex digits)"}, 400)
            if cloud.get("model_guid"):
                STATE.title = "Cloud Model {}.rvt".format(cloud["model_guid"][:4].upper())
                STATE.cloud = dict(cloud)
                STATE.file_path = ""
                return self._send({"status": "success", "document_title": STATE.title, "is_workshared": True,
                                   "is_cloud": True, "cloud": cloud, "message": "Cloud model opened (demo)."})
            if data.get("file_path"):
                path = data["file_path"]
                name = path.replace("\\", "/").split("/")[-1]
                # A file named *_Central.rvt behaves like a workshared central model:
                # Revit opens a local copy and reports the central path.
                workshared = "central" in name.lower()
                detached = bool(data.get("detach"))
                STATE.cloud = None
                STATE.file_path = path
                STATE.central_path = path if workshared and not detached else None
                STATE.title = name[:-4] if name.lower().endswith(".rvt") else name
                if workshared and not detached:
                    STATE.title = STATE.title.replace("_Central", "") + "_demo-user.rvt"
                elif detached:
                    STATE.title = STATE.title + "_detached.rvt"
                else:
                    STATE.title = name
                return self._send({"status": "success", "document_title": STATE.title, "file_path": path,
                                   "is_workshared": workshared and not detached, "is_cloud": False,
                                   "central_path": STATE.central_path, "detached": detached,
                                   "message": "Workshared document opened. A local copy has been created."
                                   if workshared and not detached else "Document opened (demo)."})
            return self._send({"error": "Provide file_path or cloud GUIDs"}, 400)
        if path == "/save_document/":
            return self._send({"status": "success", "message": "Document saved (demo)", "file_path": "C:\\Projects\\Demo Tower.rvt"})
        if path == "/sync_with_central/":
            return self._send({"status": "success", "message": "Synchronized with central (demo): {}".format(data.get("comment", ""))})
        if path == "/execute_code/":
            # Run the snippet in a tiny sandbox with a fake `doc`, so the phone
            # console behaves like the real route (output, or error + traceback).
            import io
            import traceback as tb
            from contextlib import redirect_stdout
            from types import SimpleNamespace

            code = data.get("code", "")
            if not code.strip():
                return self._send({"error": "No code provided"}, 400)
            fake_doc = SimpleNamespace(Title=STATE.title, PathName=STATE.file_path, IsWorkshared=bool(STATE.cloud or STATE.central_path))
            buf = io.StringIO()
            try:
                with redirect_stdout(buf):
                    exec(compile(code, "<revit-remote-demo>", "exec"), {"__builtins__": {"print": print, "len": len, "str": str, "range": range, "sorted": sorted, "list": list, "dict": dict, "ValueError": ValueError, "Exception": Exception}, "doc": fake_doc, "__revit__": None})
            except Exception as exc:
                # Only the frames inside the user's snippet, as the real route reports them.
                frames = [f for f in tb.extract_tb(exc.__traceback__) if f.filename == "<revit-remote-demo>"]
                trace = "Traceback (most recent call last):\n" + "".join(tb.format_list(frames)) + "".join(tb.format_exception_only(type(exc), exc))
                payload = {"status": "error", "error": "Code execution failed: {}".format(exc), "error_type": type(exc).__name__,
                           "traceback": trace, "code_attempted": code,
                           "hints": ["This is the demo sandbox: only print() and plain Python run here."]}
                if buf.getvalue():
                    payload["partial_output"] = buf.getvalue()
                return self._send(payload, 500)
            return self._send({"status": "success", "description": data.get("description", ""),
                               "output": buf.getvalue() or "(no output)\nDemo sandbox: only print() and plain Python run here; in Revit the full API is available.",
                               "code_executed": code})
        if path == "/list_families/":
            needle = (data.get("contains") or "").lower()
            seen, fams = set(), []
            for e in STATE.elements:
                key = (e["family_name"], e["type_name"])
                if key in seen:
                    continue
                if needle and needle not in e["family_name"].lower() and needle not in e["type_name"].lower():
                    continue
                seen.add(key)
                fams.append({"family_name": e["family_name"], "type_name": e["type_name"], "category": e["category"], "is_active": True})
            return self._send({"status": "success", "families": fams[: int(data.get("limit", 50))], "count": len(fams), "filtered_by": data.get("contains")})
        if path == "/place_family/":
            return self._send({"status": "success", "message": "Placed {} (demo)".format(data.get("family_name")), "element_id": 9999})
        if path in ("/color_splash/", "/clear_colors/"):
            return self._send({"status": "success", "message": "Colors updated (demo)"})
        return self._send({"error": "Unknown route {}".format(path)}, 404)


def start_demo_revit(port=None):
    """Start the fake Routes server on a background thread; returns its port.

    Prefers pyRevit's default port (48884) so instance discovery sees it,
    falling back to a free port if that one is taken.
    """
    candidates = [port] if port is not None else [48884, 0]
    server = None
    for candidate in candidates:
        try:
            server = ThreadingHTTPServer(("127.0.0.1", candidate), DemoHandler)
            break
        except OSError:
            continue
    if server is None:
        raise RuntimeError("Could not bind the demo Revit server")
    thread = threading.Thread(target=server.serve_forever, name="demo-revit", daemon=True)
    thread.start()
    return server.server_address[1]


if __name__ == "__main__":
    chosen = start_demo_revit(48884)
    print("Demo Revit Routes listening on http://127.0.0.1:{}/revit_mcp/status/".format(chosen))
    threading.Event().wait()


# ---- scripted assistant for demo mode --------------------------------------------


class DemoAssistant:
    """Stands in for the Claude assistant in --demo mode.

    It runs the real MCP tools against the fake Revit so the phone shows
    genuine tool events and images, but the replies are canned: no API key
    is needed to try the app.
    """

    def __init__(self, mcp_server):
        self.mcp = mcp_server
        self.model = "demo (scripted, no Claude API)"
        self._ids = {}

    def info(self):
        return {"available": True, "model": self.model, "effort": "n/a", "reason": None,
                "demo": True}

    def conversation(self, conversation_id):
        return conversation_id or "demo-conversation"

    def reset(self, conversation_id):
        return None

    async def _tool(self, name, arguments):
        import asyncio
        import uuid

        from .assistant import _mcp_result_blocks, call_tool_offline

        tool_id = "demo_" + uuid.uuid4().hex[:8]
        yield {"type": "tool_use", "id": tool_id, "name": name, "input": arguments}
        await asyncio.sleep(0.4)
        try:
            blocks = _mcp_result_blocks(await call_tool_offline(self.mcp, name, arguments))
            is_error = False
        except Exception as exc:  # pragma: no cover - defensive
            blocks, is_error = [{"type": "text", "text": str(exc)}], True
        for part in blocks:
            if part["type"] == "image":
                yield {"type": "image", "tool_use_id": tool_id, "media_type": part["source"]["media_type"],
                       "data": part["source"]["data"]}
            else:
                yield {"type": "tool_result", "tool_use_id": tool_id, "name": name,
                       "text": part["text"][:4000], "is_error": is_error}

    async def run(self, conversation_id, user_text):
        import asyncio

        yield {"type": "conversation", "conversation_id": self.conversation(conversation_id)}
        text = user_text.lower()

        async def say(message):
            for word in message.split(" "):
                yield {"type": "text_delta", "text": word + " "}
                await asyncio.sleep(0.02)
            yield {"type": "text", "text": message}

        import re as _re
        cat_match = _re.search(r"\b(hide|show|turn (?:off|on))\s+(?:the\s+)?([a-z][a-z /&-]{2,40}?)(?:\s+(?:category|categories|in this view|in the view))?\s*[.!?]?$", text)
        cat_row = None
        if cat_match:
            wanted = cat_match.group(2).strip().rstrip("s")
            for c in STATE.categories:
                if c["name"].lower().rstrip("s") == wanted:
                    cat_row = c
                    break
        # "close the MEP workset" / "open workset structure" are commands; "which worksets are open?" is a question
        ws_cmd = _re.search(r"\b(close|open)\s+(?:the\s+)?(?:\S.*?\s+)?workset", text) if "workset" in text else None
        # "show me Level 2" / "open the south elevation": a view named in the message wins
        all_views = [n for group in VIEWS.values() for n in group]
        named_view = next((n for n in sorted(all_views, key=len, reverse=True) if n.lower() in text), None)
        if named_view and cat_row is None and not _re.search(r"select|delete|comment|set |workset|filter|link", text):
            async for ev in self._tool("activate_view", {"view_name": named_view}):
                yield ev
            async for ev in self._tool("get_revit_view", {"view_name": named_view}):
                yield ev
            async for ev in say("Here is {}. It is now the active view in Revit; tap the image to zoom.".format(named_view)):
                yield ev
        elif cat_row is not None:
            visible = cat_match.group(1) in ("show", "turn on")
            async for ev in self._tool("set_category_visibility", {"category_ids": [cat_row["category_id"]], "visible": visible, "view_name": STATE.active_view}):
                yield ev
            async for ev in self._tool("get_revit_view", {"view_name": STATE.active_view}):
                yield ev
            async for ev in say("{} {} in {}. Here is the view now; the Visibility button on the Home screen lists every category.".format(
                    "Showed" if visible else "Hid", cat_row["name"], STATE.active_view)):
                yield ev
        elif ws_cmd:
            closing = ws_cmd.group(1) == "close"
            target = None
            for w in STATE.worksets:
                if w["name"].lower() in text or w["name"].lower().split(" - ")[-1] in text:
                    target = w
                    break
            if target is None:
                async for ev in self._tool("get_worksets", {}):
                    yield ev
                async for ev in say("Which workset? The model has " + ", ".join(w["name"] for w in STATE.worksets) + "."):
                    yield ev
            else:
                failure = None
                async for ev in self._tool("set_worksets_open", {"workset_ids": [target["workset_id"]], "open": not closing}):
                    if ev.get("type") == "tool_result" and (ev.get("is_error") or '"error"' in ev.get("text", "")):
                        failure = ev["text"]
                    yield ev
                if failure:
                    try:
                        failure = json.loads(failure).get("error") or failure
                    except Exception:
                        pass
                    async for ev in say("Revit would not do that: {}".format(failure)):
                        yield ev
                else:
                    async for ev in say("{} the {} workset. Elements on it {} in every view now.".format(
                            "Closed" if closing else "Opened", target["name"], "are hidden" if closing else "show again")):
                        yield ev
        elif "workset" in text or "filter" in text or "link" in text:
            tool = "get_worksets" if "workset" in text else ("get_view_filters" if "filter" in text else "get_revit_links")
            async for ev in self._tool(tool, {"view_name": STATE.active_view}):
                yield ev
            if tool == "get_worksets":
                opened = [w["name"] for w in STATE.worksets if w["is_open"]]
                closed = [w["name"] for w in STATE.worksets if not w["is_open"]]
                msg = "Open worksets: {}. Closed: {}. Ask me to open or close one, or use Visibility on the Home screen.".format(
                    ", ".join(opened), ", ".join(closed) or "none")
            elif tool == "get_view_filters":
                names = [f["name"] for f in STATE.filters_response(STATE.active_view)["filters"]]
                msg = "{} has {} filter(s): {}. Use Visibility > Filters to enable, hide, add or remove them.".format(
                    STATE.active_view, len(names), ", ".join(names) or "none")
            else:
                msg = "Links: " + "; ".join("{} ({})".format(l["name"], "loaded" if l["loaded"] else "unloaded") for l in STATE.links) + "."
            async for ev in say(msg):
                yield ev
        elif "select" in text and "comment" not in text:
            async for ev in self._tool("get_selected_elements", {}):
                yield ev
            async for ev in say("Two walls are selected in Revit right now: #2001 (Generic - 8\", Level 1) "
                                "and #2002 (Exterior - Brick on CMU, Level 2). Want me to change anything on them?"):
                yield ev
        elif "comment" in text or "set " in text:
            async for ev in self._tool("get_selected_elements", {}):
                yield ev
            async for ev in self._tool("set_element_parameter",
                                       {"element_ids": [2001, 2002], "parameter_name": "Comments", "value": "Reviewed"}):
                yield ev
            async for ev in say("Done. Comments is now \"Reviewed\" on both selected walls (#2001 and #2002)."):
                yield ev
        elif "warning" in text or "health" in text:
            async for ev in self._tool("get_revit_model_info", {}):
                yield ev
            async for ev in say("The model has 7 warnings, 1 of them an error, and 1 unplaced room. "
                                "Ask me to list them if you want the details."):
                yield ev
        elif "door" in text:
            async for ev in self._tool("get_current_view_elements", {"limit": 500, "include_levels": True}):
                yield ev
            async for ev in say("There are 9 doors in the model; the Level 1 ones are marks 15, 17, 19, 21 and 23 "
                                "(all 36\" x 84\" and 32\" x 84\" Single-Flush)."):
                yield ev
        else:
            async for ev in self._tool("get_current_view_info", {}):
                yield ev
            async for ev in self._tool("get_revit_view", {"view_name": "Level 1"}):
                yield ev
            async for ev in say("Here is the active view, Level 1 (floor plan, 1:96). "
                                "Tap the image to zoom, or ask me to switch to another view."):
                yield ev
        yield {"type": "done"}
