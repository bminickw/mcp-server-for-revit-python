# -*- coding: UTF-8 -*-
"""
Spooling configuration.

Every value here is a default. Inside Revit the adapter looks for a
``spooling_config.json`` next to the extension (see ``load_config``) and
overlays whatever keys it finds, so parameter names, the field-joint
family, the title block and the layout can be changed without touching
code. Keys are documented inline; the JSON uses the same key names.

Decisions captured from the project owner (Dec 2026):
  * Tool replaces BIMPro spool generation but writes the same M_ shared
    parameters so an MSuite customer can still upload through BIMPro.
  * Output consumed by the Spatial BIM Fabrication app is PDF.
  * Elements are MEP Fabrication Parts from an ITM database.
  * First material: copper press and solder, domestic water.
  * Field joints are marked by placing a field-joint / field-weld symbol
    family in the model.
  * Hangers, flanged valves and equipment are excluded entirely.
  * Views: SW isometric + plan always; elevations only as needed, in a
    fixed priority order; consistent slot layout; fit viewports.
  * Tags are numbered per spool; cut lengths come from the model Length.
  * Detailers break straights at 20 ft; tool never splits.
  * Sheet size 11x17. Workshared model; updates happen in place and keep
    spool numbers.
"""
from __future__ import division

import copy
import json
import os

from .compat import iteritems

DEFAULTS = {
    # ------------------------------------------------------------------
    # MSuite / BIMPro shared parameters (names are PLACEHOLDERS until the
    # owner supplies the real M_ list). Any parameter that does not exist
    # on an element is skipped and reported, never created.
    # Values: Revit parameter names as they appear in the model.
    # ------------------------------------------------------------------
    "msuite_params": {
        "spool": "M_Spool",            # spool name on every member part
        "package": "M_Package",        # sheet / package name on parts
        "item": "M_Item",              # per-spool piece mark (tag number)
        "joint": "M_Joint",            # joint id on parts (first joint)
        "sheet_spool": "M_Spool",      # spool name on the sheet
        "sheet_package": "M_Package",  # package name on the sheet
    },
    # Parameters this tool owns. Created as project shared parameters if
    # missing (adapter), used for identity on re-runs.
    "sb_params": {
        "spool_id": "SB_SpoolId",       # stable spool identity on parts
        "item": "SB_ItemNumber",        # per-spool tag number on parts
        "joint_a": "SB_JointA",         # joint id at connector 0
        "joint_b": "SB_JointB",         # joint id at connector 1
        "field_joint": "SB_FieldJoint", # yes/no on the field-joint symbol
        "sheet_spool_id": "SB_SpoolId", # on sheets and views
        "sheet_revision": "SB_SpoolRevision",
    },
    "shared_parameter_group": "Spatial BIM Spooling",

    # ------------------------------------------------------------------
    # Field joint symbol family. Any family whose name contains one of
    # these strings (case-insensitive) marks a field joint. Snap radius
    # is the max distance from the symbol to a connector pair midpoint.
    # ------------------------------------------------------------------
    "field_joint_family_keywords": ["Field Joint", "Field Weld", "FieldJoint", "FieldWeld"],
    "field_joint_snap_tolerance_ft": 1.0 / 12.0,   # 1 inch
    "field_joint_strict": False,                     # True: reject, not warn

    # ------------------------------------------------------------------
    # Scope: which fabrication parts are spooled. Empty lists mean "any".
    # ------------------------------------------------------------------
    "material_keywords": ["copper"],
    "service_abbreviations": [],   # e.g. ["DCW", "DHW", "DHWC"]
    "exclude_product_keywords": ["valve"],   # combined with flange test below
    "flange_connector_keywords": ["flange", "flanged"],
    "excluded_categories": [
        "OST_FabricationHangers",
        "OST_MechanicalEquipment",
        "OST_PlumbingEquipment",
        "OST_PipeAccessory",   # native accessories are not fabricated here
    ],
    "max_straight_length_ft": 20.0,

    # ------------------------------------------------------------------
    # Naming. Tokens: {level} {service} {sector} {bundle} {seq} {sheet}
    # Sheet example from existing jobs: L-01_DW-S-01-B-01
    # Spool example: L-01_DCW-S-01-B-01-01   (ASSUMED rule, to confirm)
    # ------------------------------------------------------------------
    "sheet_name_template": "{level}_{system}-S-{sector}-B-{bundle}",
    "spool_name_template": "{level}_{service}-S-{sector}-B-{bundle}-{seq:02d}",
    "view_name_templates": {
        "ISO": "{spool}-ISO",
        "PLAN": "{spool}-PLAN",
        "ELEV": "{spool}-ELEV-{side}",
    },
    "sheet_number_template": "{spool}",
    "sheet_title_template": "{spool}",

    # ------------------------------------------------------------------
    # Views and layout (paper units are inches on an 11x17 landscape sheet)
    # ------------------------------------------------------------------
    "iso_direction": "SW",
    "elevation_priority": ["FRONT", "RIGHT", "BACK", "LEFT", "BOTTOM"],
    "occlusion_threshold": 0.70,      # fraction of a part hidden before a new view is needed
    "view_margin_ft": 1.0,            # crop margin around spool
    "dimension_band_in": 0.75,        # paper inches reserved per dimension row
    "ortho_scales": [4, 8, 12, 16, 24, 32, 48, 64, 96],   # 1:N (3"=1' ... 1/8"=1')
    "iso_scales": [4, 8, 12, 16, 24, 32, 48, 64, 96],
    "min_ortho_scale": 48,            # do not go smaller than 1/4"=1' before warning
    "sheet": {
        "width_in": 17.0,
        "height_in": 11.0,
        "title_block_family": "",     # blank = first 11x17 title block found
        "slots": {
            # x, y of lower-left corner, width, height; origin = sheet lower-left
            "ISO":   [0.50, 5.00, 5.75, 5.50],
            "PLAN":  [6.50, 5.00, 5.50, 5.50],
            "ELEV":  [0.50, 1.25, 11.50, 3.50],   # split evenly across elevations
            "BOM":   [12.25, 6.75, 4.25, 3.75],
            "CUT":   [12.25, 3.75, 4.25, 2.75],
            "JOINTS": [12.25, 1.25, 4.25, 2.25],
        },
    },
    "view_templates": {"ISO": "", "PLAN": "", "ELEV": ""},
    "tag_family": "",            # Fabrication Pipework tag showing the item parameter
    "dimension_type": "",        # blank = default dimension type
    "schedule_names": {"BOM": "{spool} BOM", "CUT": "{spool} CUT LIST", "JOINTS": "{spool} JOINTS"},

    # ------------------------------------------------------------------
    # BOM / cut list
    # ------------------------------------------------------------------
    "bom_columns": ["ITEM", "QTY", "SIZE", "DESCRIPTION", "MATERIAL", "LENGTH", "END PREP", "PART NO"],
    "cut_columns": ["ITEM", "QTY", "SIZE", "CUT LENGTH", "END A", "END B", "JOINT A", "JOINT B"],
    "joint_columns": ["JOINT", "TYPE", "SHOP/FIELD", "SIZE", "ITEM A", "ITEM B", "PARTNER SPOOL", "WELDER", "DATE"],
    "length_rounding_in": 1.0 / 16.0,
    "group_identical_items": True,
    "include_boundary_joints": True,   # flange / equipment boundaries listed in joint schedule
    "include_insulation": False,

    # ------------------------------------------------------------------
    # Output
    # ------------------------------------------------------------------
    "pdf_output_folder": "",      # blank = ask / use document folder
    "write_json_sidecar": True,
    "workset_name": "",           # blank = active workset
}


class SpoolConfig(object):
    """Dict-backed config with attribute access and deep overlay."""

    def __init__(self, overrides=None):
        self._data = copy.deepcopy(DEFAULTS)
        if overrides:
            _deep_update(self._data, overrides)

    def __getitem__(self, key):
        return self._data[key]

    def __getattr__(self, key):
        data = self.__dict__.get("_data")
        if data is not None and key in data:
            return data[key]
        raise AttributeError(key)

    def get(self, key, default=None):
        return self._data.get(key, default)

    def as_dict(self):
        return copy.deepcopy(self._data)

    def slot(self, name):
        """Return (x, y, w, h) for a sheet slot in paper inches."""
        return tuple(self._data["sheet"]["slots"][name])


def _deep_update(base, overlay):
    for key, value in iteritems(overlay):
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_update(base[key], value)
        else:
            base[key] = value
    return base


def load_config(path=None):
    """Load config from JSON if present, else defaults.

    Search order when ``path`` is None:
      1. ``SPOOLING_CONFIG`` environment variable
      2. ``spooling_config.json`` beside the extension root
         (two directories above this file)
    """
    candidates = []
    if path:
        candidates.append(path)
    env_path = os.environ.get("SPOOLING_CONFIG")
    if env_path:
        candidates.append(env_path)
    here = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(os.path.dirname(os.path.dirname(here)), "spooling_config.json"))
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            with open(candidate, "r") as handle:
                return SpoolConfig(json.load(handle))
    return SpoolConfig()
