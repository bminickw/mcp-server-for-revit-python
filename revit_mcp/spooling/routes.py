# -*- coding: UTF-8 -*-
"""
pyRevit Routes endpoints for auto-spooling (run inside Revit).

POST /spooling/analyze   dry run: spools, BOM, joints, views, warnings
POST /spooling/generate  analyze + build/refresh sheets (+ optional PDF)
POST /spooling/export    export existing spool sheets to PDF
GET  /spooling/status    model readiness: parameters, families, counts
GET  /spooling/config    effective configuration
POST /spooling/config    overlay configuration for this Revit session
"""
from pyrevit import routes
import json
import logging
import traceback

from .config import SpoolConfig, load_config

logger = logging.getLogger(__name__)

_state = {"config": None, "overrides": {}}


def current_config():
    if _state["config"] is None:
        base = load_config()
        if _state["overrides"]:
            base = SpoolConfig(_deep_merge(base.as_dict(), _state["overrides"]))
        _state["config"] = base
    return _state["config"]


def _deep_merge(base, overlay):
    for k, v in overlay.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def _payload(request):
    if request is None or not request.data:
        return {}
    return json.loads(request.data) if isinstance(request.data, str) else request.data


def _error(exc, status=500):
    return routes.make_response(
        data={"status": "error", "error": "{}: {}".format(type(exc).__name__, exc),
              "traceback": traceback.format_exc()},
        status=status)


def _common_args(data):
    return {
        "scope": data.get("scope", "selection"),
        "element_ids": data.get("element_ids") or None,
        "level": data.get("level") or None,
        "sector": str(data.get("sector", "01")),
        "bundle": str(data.get("bundle", "01")),
        "renumber": bool(data.get("renumber", False)),
    }


def register_spooling_routes(api):

    @api.route("/spooling/analyze/", methods=["POST"])
    def spooling_analyze(doc, uidoc, request):
        try:
            if not doc:
                return routes.make_response(data={"error": "No active Revit document"}, status=503)
            from . import revit_adapter
            data = _payload(request)
            result = revit_adapter.run_analyze(doc, uidoc, current_config(), **_common_args(data))
            body = result.to_dict()
            body["status"] = "success"
            body["summary"] = result.summary()
            body["loaded_parts"] = getattr(result, "part_count", None)
            if not data.get("verbose", False):
                for spool in body["spools"]:
                    spool.pop("views", None)
            return routes.make_response(data=body)
        except Exception as exc:
            logger.error("spooling analyze failed: %s", exc)
            return _error(exc)

    @api.route("/spooling/generate/", methods=["POST"])
    def spooling_generate(doc, uidoc, request):
        try:
            if not doc:
                return routes.make_response(data={"error": "No active Revit document"}, status=503)
            from . import revit_adapter
            data = _payload(request)
            args = _common_args(data)
            result, outcomes, setup_warnings = revit_adapter.run_generate(
                doc, uidoc, current_config(),
                export_pdf=bool(data.get("export_pdf", False)),
                output_folder=data.get("output_folder") or None,
                spool_names=data.get("spool_names") or None,
                **args)
            return routes.make_response(data={
                "status": "success",
                "package_name": result.package_name,
                "summary": result.summary(),
                "outcomes": outcomes,
                "setup_warnings": setup_warnings,
                "excluded": dict((str(k), v) for k, v in result.excluded.items()),
                "warnings": result.warnings,
            })
        except Exception as exc:
            logger.error("spooling generate failed: %s", exc)
            return _error(exc)

    @api.route("/spooling/export/", methods=["POST"])
    def spooling_export(doc, request):
        try:
            if not doc:
                return routes.make_response(data={"error": "No active Revit document"}, status=503)
            from . import revit_adapter
            data = _payload(request)
            names = data.get("spool_names") or []
            if not names:
                return routes.make_response(data={"error": "spool_names is required"}, status=400)
            outcomes = revit_adapter.run_export(doc, current_config(), names, data.get("output_folder") or None)
            return routes.make_response(data={"status": "success", "outcomes": outcomes})
        except Exception as exc:
            return _error(exc)

    @api.route("/spooling/status/", methods=["GET"])
    def spooling_status(doc):
        try:
            if not doc:
                return routes.make_response(data={"error": "No active Revit document"}, status=503)
            from . import revit_adapter
            info = revit_adapter.model_status(doc, current_config())
            info["status"] = "success"
            return routes.make_response(data=info)
        except Exception as exc:
            return _error(exc)

    @api.route("/spooling/config/", methods=["GET"])
    def spooling_config_get():
        try:
            return routes.make_response(data={"status": "success", "config": current_config().as_dict(),
                                              "overrides": _state["overrides"]})
        except Exception as exc:
            return _error(exc)

    @api.route("/spooling/config/", methods=["POST"])
    def spooling_config_set(request):
        try:
            data = _payload(request)
            overrides = data.get("overrides") or {}
            if data.get("reset"):
                _state["overrides"] = {}
            else:
                _deep_merge(_state["overrides"], overrides)
            _state["config"] = None
            return routes.make_response(data={"status": "success", "config": current_config().as_dict(),
                                              "overrides": _state["overrides"]})
        except Exception as exc:
            return _error(exc)
