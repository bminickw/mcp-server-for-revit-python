# -*- coding: UTF-8 -*-
"""
Document Management Module for Revit MCP
Handles opening, closing, saving documents and syncing with central.
"""

from pyrevit import routes, revit, DB
from Autodesk.Revit.UI import RevitCommandId, PostableCommand
import json
import logging
import traceback

logger = logging.getLogger(__name__)


def _cloud_spec(data):
    """Normalise cloud model identifiers from a request payload, or None."""
    cloud = data.get("cloud") if isinstance(data.get("cloud"), dict) else {}
    project_guid = cloud.get("project_guid") or data.get("project_guid")
    model_guid = cloud.get("model_guid") or data.get("model_guid")
    if not project_guid or not model_guid:
        return None
    region = cloud.get("region") or data.get("region") or "US"
    return {
        "region": str(region).strip(),
        "project_guid": str(project_guid).strip().strip("{}"),
        "model_guid": str(model_guid).strip().strip("{}"),
    }


def _cloud_region_value(region):
    """Map 'US'/'EMEA'/... to the ModelPathUtils constants when they exist."""
    name = (region or "US").upper()
    constants = {
        "US": "CloudRegionUS",
        "EMEA": "CloudRegionEMEA",
        "EU": "CloudRegionEMEA",
        "AUS": "CloudRegionAUS",
        "APAC": "CloudRegionAPAC",
    }
    attr = constants.get(name)
    if attr and hasattr(DB.ModelPathUtils, attr):
        return getattr(DB.ModelPathUtils, attr)
    return region


def _cloud_model_path(cloud):
    """Build a cloud ModelPath across Revit API versions."""
    from System import Guid

    project_guid = Guid(cloud["project_guid"])
    model_guid = Guid(cloud["model_guid"])
    try:
        # Revit 2021+: region-aware overload
        return DB.ModelPathUtils.ConvertCloudGUIDsToCloudPath(
            _cloud_region_value(cloud["region"]), project_guid, model_guid
        )
    except TypeError:
        # Revit 2019/2020: US-only overload
        return DB.ModelPathUtils.ConvertCloudGUIDsToCloudPath(project_guid, model_guid)


def _document_identity(doc):
    """Describe how a document is stored: local file, central file or cloud model."""
    info = {
        "file_path": doc.PathName or "",
        "is_workshared": bool(doc.IsWorkshared),
        "is_cloud": False,
        "cloud": None,
        "central_path": None,
        "is_detached": False,
        "is_family": bool(getattr(doc, "IsFamilyDocument", False)),
    }
    try:
        info["is_detached"] = bool(doc.IsDetached)
    except Exception:
        pass
    try:
        info["is_cloud"] = bool(doc.IsModelInCloud)
    except Exception:
        info["is_cloud"] = False
    if info["is_cloud"]:
        try:
            cloud_path = doc.GetCloudModelPath()
            region = None
            try:
                region = cloud_path.Region
            except Exception:
                region = None
            info["cloud"] = {
                "region": str(region) if region else "US",
                "project_guid": str(cloud_path.GetProjectGUID()),
                "model_guid": str(cloud_path.GetModelGUID()),
            }
        except Exception as e:
            logger.warning("Could not read cloud model path: {}".format(e))
    elif info["is_workshared"]:
        try:
            central = doc.GetWorksharingCentralModelPath()
            if central:
                info["central_path"] = DB.ModelPathUtils.ConvertModelPathToUserVisiblePath(central)
        except Exception as e:
            logger.warning("Could not read central model path: {}".format(e))
    return info


def register_document_routes(api):
    """Register all document management routes with the API."""

    @api.route("/document_info/", methods=["GET"])
    def document_info(doc):
        """Describe the active document: title, storage type and cloud identifiers."""
        try:
            if not doc:
                return routes.make_response(
                    data={"error": "No active Revit document"}, status=503
                )
            result = {"status": "success", "document_title": doc.Title if doc.Title else "Untitled"}
            result.update(_document_identity(doc))
            try:
                result["username"] = doc.Application.Username
            except Exception:
                result["username"] = None
            try:
                result["revit_version"] = revit.HOST_APP.pretty_name
            except Exception:
                result["revit_version"] = None
            return routes.make_response(data=result)
        except Exception as e:
            logger.error("Document info failed: {}".format(str(e)))
            return routes.make_response(data={"error": str(e)}, status=500)


    @api.route("/open_document/", methods=["POST"])
    def open_document(uidoc, request):
        """
        Open a Revit document file.

        Expected payload:
        {
            "file_path": "C:\\path\\to\\file.rvt",
            "detach": false,
            "audit": false
        }
        """
        try:
            data = (
                json.loads(request.data)
                if isinstance(request.data, str)
                else request.data
            )
            file_path = data.get("file_path", "")
            detach = data.get("detach", False)
            audit = data.get("audit", False)
            close_worksets = data.get("close_worksets", False)
            cloud = _cloud_spec(data)

            if not file_path and not cloud:
                return routes.make_response(
                    data={
                        "error": "Provide file_path, or cloud model GUIDs "
                        "(region, project_guid, model_guid)"
                    },
                    status=400,
                )

            # Get the Application object via pyRevit HOST_APP
            # (uidoc may be None when no document is open)
            uiapp = revit.HOST_APP.uiapp
            app = uiapp.Application

            if cloud:
                # BIM 360 / Autodesk Construction Cloud worksharing model.
                # Revit must be signed in to the Autodesk account that has
                # access to the project; the model's Revit version must match.
                model_path = _cloud_model_path(cloud)
                file_path = "cloud://{}/{}/{}".format(
                    cloud["region"], cloud["project_guid"], cloud["model_guid"]
                )
            else:
                # Convert string path to ModelPath (local, network or Revit Server)
                model_path = DB.ModelPathUtils.ConvertUserVisiblePathToModelPath(
                    file_path
                )

            # Build open options
            open_options = DB.OpenOptions()

            if close_worksets:
                # Much faster first open over a slow link: nothing is loaded
                # until worksets are opened in Revit.
                try:
                    open_options.SetOpenWorksetsConfiguration(
                        DB.WorksetConfiguration(
                            DB.WorksetConfigurationOption.CloseAllWorksets
                        )
                    )
                except Exception as ws_error:
                    logger.warning("Could not set workset configuration: {}".format(ws_error))

            if detach:
                open_options.DetachFromCentralOption = (
                    DB.DetachFromCentralOption.DetachAndPreserveWorksets
                )

            if audit:
                open_options.Audit = True

            logger.info(
                "Opening document: {} (detach={}, audit={})".format(
                    file_path, detach, audit
                )
            )

            # Use OpenAndActivateDocument on UIApplication
            # This handles UI-thread marshalling and worksharing dialogs
            # Third param: False = don't close the existing active document
            uiapp.OpenAndActivateDocument(
                model_path, open_options, False
            )

            # After opening, get the now-active document
            new_doc = revit.doc
            if new_doc:
                result = {
                    "status": "success",
                    "document_title": new_doc.Title if new_doc.Title else "Untitled",
                    "file_path": file_path,
                    "is_workshared": new_doc.IsWorkshared,
                }
                result.update(_document_identity(new_doc))

                if detach:
                    result["detached"] = True
                    result["message"] = (
                        "Document opened detached from central model."
                    )
                elif new_doc.IsWorkshared:
                    result["message"] = (
                        "Workshared document opened. "
                        "A local copy has been created."
                    )
                else:
                    result["message"] = "Document opened successfully."
            else:
                result = {
                    "status": "success",
                    "message": "Open command sent. Document may still be loading.",
                    "file_path": file_path,
                }

            return routes.make_response(data=result)

        except Exception as e:
            error_tb = traceback.format_exc()
            inner = getattr(e, 'InnerException', None)
            inner_msg = str(inner) if inner else "None"
            logger.error(
                "Failed to open document: {}\n"
                "Inner exception: {}\n{}".format(
                    str(e), inner_msg, error_tb
                )
            )
            return routes.make_response(
                data={
                    "error": "Failed to open document: {}".format(str(e)),
                    "inner_exception": inner_msg,
                    "traceback": error_tb,
                    "file_path": data.get("file_path", "") if data else "",
                },
                status=500,
            )

    @api.route("/close_document/", methods=["POST"])
    def close_document(doc, request):
        """
        Close the active Revit document.

        Expected payload:
        {
            "save": false
        }
        """
        try:
            data = (
                json.loads(request.data)
                if isinstance(request.data, str)
                else request.data
            )
            save = data.get("save", False)

            if not doc:
                return routes.make_response(
                    data={"error": "No active document to close"}, status=400
                )

            doc_title = doc.Title if doc.Title else "Untitled"

            logger.info(
                "Closing document: {} (save={})".format(doc_title, save)
            )

            if save:
                try:
                    doc.Save()
                except Exception as save_err:
                    logger.warning(
                        "Save before close failed: {}".format(str(save_err))
                    )

            # Use PostCommand to close the active document since
            # doc.Close() is not allowed on the active document from the API
            uiapp = revit.HOST_APP.uiapp
            close_cmd = RevitCommandId.LookupPostableCommandId(
                PostableCommand.Close
            )
            uiapp.PostCommand(close_cmd)

            return routes.make_response(
                data={
                    "status": "success",
                    "message": "Document '{}' close command sent{}.".format(
                        doc_title,
                        " (saved first)" if save else "",
                    ),
                    "document_title": doc_title,
                    "saved": save,
                    "note": "Revit may show a confirmation dialog if there "
                    "are unsaved changes.",
                }
            )

        except Exception as e:
            logger.error("Failed to close document: {}".format(str(e)))
            return routes.make_response(
                data={"error": "Failed to close document: {}".format(str(e))},
                status=500,
            )

    @api.route("/save_document/", methods=["POST"])
    def save_document(doc, request):
        """
        Save the active Revit document, optionally to a new path (Save As).

        Expected payload:
        {
            "file_path": null
        }

        If file_path is null/omitted, saves in place.
        If file_path is provided, performs Save As to that location.
        """
        try:
            data = (
                json.loads(request.data)
                if isinstance(request.data, str)
                else request.data
            )
            file_path = data.get("file_path", None)

            if not doc:
                return routes.make_response(
                    data={"error": "No active document to save"}, status=400
                )

            doc_title = doc.Title if doc.Title else "Untitled"

            if file_path:
                # Save As
                logger.info(
                    "Saving document '{}' as: {}".format(doc_title, file_path)
                )
                save_as_options = DB.SaveAsOptions()
                save_as_options.OverwriteExistingFile = True

                # Workshared/detached docs require SaveAsCentral
                if doc.IsWorkshared:
                    ws_options = DB.WorksharingSaveAsOptions()
                    ws_options.SaveAsCentral = True
                    save_as_options.SetWorksharingOptions(ws_options)

                doc.SaveAs(file_path, save_as_options)

                return routes.make_response(
                    data={
                        "status": "success",
                        "message": "Document saved as '{}'.".format(file_path),
                        "document_title": doc_title,
                        "saved_path": file_path,
                        "save_type": "save_as",
                    }
                )
            else:
                # Save in place
                logger.info("Saving document: {}".format(doc_title))
                doc.Save()

                return routes.make_response(
                    data={
                        "status": "success",
                        "message": "Document '{}' saved.".format(doc_title),
                        "document_title": doc_title,
                        "save_type": "save",
                    }
                )

        except Exception as e:
            logger.error("Failed to save document: {}".format(str(e)))
            return routes.make_response(
                data={"error": "Failed to save document: {}".format(str(e))},
                status=500,
            )

    @api.route("/sync_with_central/", methods=["POST"])
    def sync_with_central(doc, request):
        """
        Synchronize the active workshared document with central.

        Expected payload:
        {
            "comment": "",
            "compact": false,
            "relinquish_all": true
        }
        """
        try:
            data = (
                json.loads(request.data)
                if isinstance(request.data, str)
                else request.data
            )
            comment = data.get("comment", "")
            compact = data.get("compact", False)
            relinquish_all = data.get("relinquish_all", True)

            if not doc:
                return routes.make_response(
                    data={"error": "No active document"}, status=400
                )

            if not doc.IsWorkshared:
                return routes.make_response(
                    data={
                        "error": "Document is not workshared. "
                        "Use save_document instead."
                    },
                    status=400,
                )

            doc_title = doc.Title if doc.Title else "Untitled"

            logger.info(
                "Syncing '{}' with central (comment='{}', compact={})".format(
                    doc_title, comment, compact
                )
            )

            # Build transact options
            transact_options = DB.TransactWithCentralOptions()

            # Build sync options
            sync_options = DB.SynchronizeWithCentralOptions()
            sync_options.Comment = comment
            sync_options.Compact = compact

            if relinquish_all:
                relinquish_options = DB.RelinquishOptions(True)
                sync_options.SetRelinquishOptions(relinquish_options)

            # Perform sync
            doc.SynchronizeWithCentral(transact_options, sync_options)

            return routes.make_response(
                data={
                    "status": "success",
                    "message": "Document '{}' synchronized with central.".format(
                        doc_title
                    ),
                    "document_title": doc_title,
                    "comment": comment,
                    "compacted": compact,
                    "relinquished_all": relinquish_all,
                }
            )

        except Exception as e:
            logger.error(
                "Failed to sync with central: {}".format(str(e))
            )
            return routes.make_response(
                data={
                    "error": "Failed to sync with central: {}".format(str(e))
                },
                status=500,
            )

    logger.info("Document management routes registered successfully")
