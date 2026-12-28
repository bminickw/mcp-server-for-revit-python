"""Revit -> Spatial BIM Fabrication ingest.

Upserts project / packages / spools / items from a RevitIngestPayload.
Re-pushing a sheet updates the existing records (name-keyed) and bumps the
package's source revision, so the shop always sees the latest model data
without losing production history."""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    ActivityLog,
    Cut,
    JointType,
    MaterialType,
    Package,
    PackageStatus,
    Priority,
    Project,
    Spool,
    SpoolItem,
    SpoolStatus,
    User,
    WorkflowTemplate,
)
from ..schemas.ingest import (
    IngestPackageResult,
    IngestResult,
    IngestSpoolResult,
    RevitIngestPayload,
)
from . import workflow as wf

CUT_CATEGORIES = ("pipe", "pipework", "conduit", "duct", "straight")
CUT_DESCRIPTION_HINTS = ("pipe", "tube", "straight", "stick")


def _is_cut_item(item) -> bool:
    if item.is_cut_item is not None:
        return item.is_cut_item
    cat = (item.category or "").lower()
    desc = (item.description or item.family or "").lower()
    if any(h in desc for h in CUT_DESCRIPTION_HINTS) and (item.length_in or 0) > 0:
        return True
    if cat in ("pipes", "conduits", "ducts") and (item.length_in or 0) > 0:
        return True
    return False


def _priority(value: Optional[str]) -> Priority:
    if not value:
        return Priority.normal
    try:
        return Priority(value.lower())
    except ValueError:
        return Priority.normal


def _sync_cuts(db: Session, spool: Spool) -> None:
    """Make sure every cut item has a Cut record; keep completed cuts."""
    existing: Dict[str, Cut] = {c.item_id: c for c in spool.cuts if c.item_id}
    n = max([c.cut_number for c in spool.cuts] + [0])
    for item in spool.items:
        if not item.is_cut_item:
            continue
        cut = existing.get(item.id)
        if cut is None:
            n += 1
            cut = Cut(spool_id=spool.id, item_id=item.id, cut_number=n)
            db.add(cut)
            spool.cuts.append(cut)
        if not cut.is_complete:
            cut.size = item.size
            cut.cut_length_in = item.cut_length_in or item.length_in
            cut.material = item.material
            cut.end_prep_1 = item.attrs.get("end_prep_1") or cut.end_prep_1
            cut.end_prep_2 = item.attrs.get("end_prep_2") or cut.end_prep_2


def ingest_revit(db: Session, payload: RevitIngestPayload, user: Optional[User] = None) -> IngestResult:
    warnings: List[str] = []

    # ---- project
    project = db.scalars(select(Project).where(Project.job_code == payload.project.job_code)).first()
    project_created = project is None
    if project is None:
        project = Project(
            job_code=payload.project.job_code,
            job_number=payload.project.job_number,
            name=payload.project.name or payload.project.job_code,
            customer=payload.project.customer,
            revit_file=payload.source.file_name,
        )
        db.add(project)
        db.flush()
    else:
        if payload.project.name and project.name == project.job_code:
            project.name = payload.project.name
        if payload.project.job_number and not project.job_number:
            project.job_number = payload.project.job_number
        if payload.source.file_name:
            project.revit_file = payload.source.file_name

    pkg_results: List[IngestPackageResult] = []
    for ip in payload.packages:
        package = db.scalars(
            select(Package).where(Package.project_id == project.id, Package.name == ip.name)
        ).first()
        pkg_created = package is None
        if package is None:
            package = Package(project_id=project.id, name=ip.name, status=PackageStatus.pending_approval)
            db.add(package)
            db.flush()
        else:
            package.source_revision += 1

        package.sheet_number = ip.sheet_number or package.sheet_number or ip.name
        package.sheet_name = ip.sheet_name or package.sheet_name
        package.level = ip.level or package.level
        package.area = ip.area or package.area
        package.system = ip.system or package.system
        package.due_date = ip.due_date or package.due_date
        package.package_map_url = ip.package_map_url or package.package_map_url
        if ip.workflow_name:
            wft = db.scalars(select(WorkflowTemplate).where(WorkflowTemplate.name == ip.workflow_name)).first()
            if wft is None:
                warnings.append(f"Package {ip.name}: workflow '{ip.workflow_name}' not found, using rules")
            else:
                package.workflow = wft
                package.workflow_id = wft.id

        spool_results: List[IngestSpoolResult] = []
        seen_names = set()
        for isp in ip.spools:
            isp.name = isp.name.strip()
            if isp.name in seen_names:
                warnings.append(f"Spool {isp.name}: listed twice in package {ip.name}; second copy ignored")
                continue
            seen_names.add(isp.name)
            spool = db.scalars(
                select(Spool).where(Spool.package_id == package.id, Spool.name == isp.name)
            ).first()
            if spool is None:
                elsewhere = db.scalars(
                    select(Spool).join(Package).where(Package.project_id == project.id, Spool.name == isp.name,
                                                      Package.id != package.id)).all()
                for other in elsewhere:
                    warnings.append(f"Spool {isp.name}: also exists in package {other.package.name} on this job "
                                    f"(status {other.status.value}); it was created again here, not moved")
            sp_created = spool is None
            if spool is None:
                spool = Spool(package_id=package.id, name=isp.name)
                db.add(spool)
                db.flush()
            else:
                spool.drawing_revision += 1

            spool.description = isp.description or spool.description
            spool.service = isp.service or spool.service
            spool.system = isp.system or spool.system
            spool.level = isp.level or package.level or spool.level
            spool.revit_view_name = isp.revit_view_name or spool.revit_view_name
            spool.revit_sheet_number = isp.revit_sheet_number or package.sheet_number
            spool.drawing_url = isp.drawing_url or spool.drawing_url
            spool.due_date = isp.due_date or package.due_date or spool.due_date
            if isp.priority:
                spool.priority = _priority(isp.priority)
                if spool.priority.value != isp.priority.lower():
                    warnings.append(f"Spool {isp.name}: unknown priority '{isp.priority}', using {spool.priority.value}")
            if isp.attrs:
                merged = dict(spool.attrs or {})
                merged.update(isp.attrs)
                spool.attrs = merged

            # ---- items (name-keyed by revit unique id, falling back to element id / index)
            existing_items = {(i.revit_unique_id or i.revit_element_id or f"idx{n}"): i
                              for n, i in enumerate(spool.items)}
            seen = set()
            total_len = 0.0
            weight = 0.0
            joints_from_items = 0
            materials: List[str] = []
            for n, ii in enumerate(isp.items):
                key = ii.revit_unique_id or ii.revit_element_id or f"idx{n}"
                seen.add(key)
                item = existing_items.get(key)
                if item is None:
                    item = SpoolItem(spool_id=spool.id)
                    db.add(item)
                    spool.items.append(item)
                item.revit_element_id = ii.revit_element_id
                item.revit_unique_id = ii.revit_unique_id or ii.revit_element_id or None
                item.item_number = ii.item_number
                item.category = ii.category
                item.family = ii.family
                item.type_name = ii.type_name
                item.description = ii.description
                item.size = ii.size
                item.length_in = ii.length_in
                item.cut_length_in = ii.cut_length_in
                item.material = ii.material
                item.specification = ii.specification
                item.service = ii.service
                item.insulation = ii.insulation
                item.weight_lb = ii.weight_lb
                item.quantity = ii.quantity or 1.0
                item.attrs = ii.attrs or {}
                item.is_cut_item = _is_cut_item(ii)
                if item.is_cut_item and item.length_in:
                    total_len += item.length_in * (item.quantity or 1)
                if item.weight_lb:
                    weight += item.weight_lb * (item.quantity or 1)
                if ii.joint_count:
                    joints_from_items += ii.joint_count
                if item.material:
                    materials.append(item.material)
                if item.specification:
                    materials.append(item.specification)
            if payload.replace_items:
                for key, item in existing_items.items():
                    if key not in seen:
                        spool.items.remove(item)
                        db.delete(item)
            db.flush()

            spool.item_count = len(spool.items)
            spool.total_length_in = round(total_len, 2) if total_len else spool.total_length_in
            spool.weight_lb = round(weight, 1) if weight else spool.weight_lb
            if isp.joint_count is not None:
                spool.joint_count = isp.joint_count
            elif joints_from_items:
                spool.joint_count = joints_from_items
            elif spool.joint_count == 0:
                # rough default: fittings have 2 ends, pipes none; good enough until joints are mapped
                spool.joint_count = sum(1 for i in spool.items if not i.is_cut_item)
            _sync_cuts(db, spool)

            # ---- material type + workflow
            mt: Optional[MaterialType] = spool.material_type
            if isp.material_type_code:
                mt = db.scalars(select(MaterialType).where(MaterialType.code == isp.material_type_code)).first()
                if mt is None:
                    warnings.append(f"Spool {isp.name}: material type code '{isp.material_type_code}' unknown")
            if mt is None:
                hint_text = " ".join([isp.material_hint or "", isp.service or "", isp.system or ""] + materials)
                mt = wf.match_material_type(db, hint_text)
            if mt is None:
                warnings.append(f"Spool {isp.name}: could not determine material type; default workflow used")
            spool.material_type = mt
            spool.material_type_id = mt.id if mt else None

            if spool.status == SpoolStatus.not_started and (sp_created or spool.workflow is None):
                workflow = wf.resolve_workflow(db, mt, project.id, package)
                wf.assign_workflow(db, spool, workflow)
            if isp.estimated_hours is not None:
                spool.estimated_hours = isp.estimated_hours
            elif spool.estimated_hours is None:
                spool.estimated_hours = wf.estimate_hours(spool)

            spool_results.append(IngestSpoolResult(
                name=spool.name, spool_id=spool.id, created=sp_created,
                material_type=mt.code if mt else None,
                workflow=spool.workflow.name if spool.workflow else None,
                item_count=spool.item_count,
            ))

        pkg_results.append(IngestPackageResult(
            name=package.name, package_id=package.id, created=pkg_created,
            revision=package.source_revision, spools=spool_results,
        ))
        db.add(ActivityLog(
            user_id=user.id if user else None, entity_type="package", entity_id=package.id,
            action="revit_push",
            detail={"revision": package.source_revision, "spools": len(spool_results),
                    "file": payload.source.file_name, "pushed_by": payload.source.pushed_by},
        ))

    db.commit()
    return IngestResult(project_id=project.id, project_created=project_created,
                        packages=pkg_results, warnings=warnings)
