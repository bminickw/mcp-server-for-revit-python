# -*- coding: UTF-8 -*-
"""
Auto-spooling package for Revit MEP Fabrication Parts.

Layout
------
Pure logic (runs on CPython for tests AND on IronPython inside Revit):
    config.py      tunable names, tolerances, scales, sheet layout
    model.py       plain data classes exchanged between layers
    geometry.py    small vector helpers
    graph.py       connectivity graph, field-joint cuts, spool segmentation
    naming.py      spool / sheet / view naming and stable numbering
    bom.py         bill of materials, cut list, joint schedule
    layout.py      which views a spool needs, scale, viewport slots
    dimensions.py  dimension-string planning (end/center/face rules)
    engine.py      orchestrates the above into a SpoolPlan

Revit-only (IronPython inside Revit via pyRevit):
    revit_adapter.py  reads the model into model.py objects and writes
                      spools, views, sheets, tags, dimensions, schedules
    routes.py         pyRevit Routes endpoints under /spooling/...

Nothing in this __init__ imports Revit so the pure modules can be unit
tested outside Revit.
"""

__version__ = "0.1.0"
