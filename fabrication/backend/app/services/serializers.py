"""Build response schemas with the computed / denormalised fields the UI wants."""

from __future__ import annotations

from typing import Iterable, List

from ..models import Package, Project, Shipment, Spool, SpoolStatus, StageEvent
from ..schemas.production import (
    DashboardSummary,
    JointOut,
    PackageOut,
    ProjectOut,
    QCInspectionOut,
    ShipmentOut,
    SpoolDetail,
    SpoolSummary,
    StageEventOut,
)
from ..schemas.reference import StageOut
from .workflow import ordered_stages, spool_percent_complete

DONE = {SpoolStatus.complete, SpoolStatus.shipped, SpoolStatus.received, SpoolStatus.installed}


def spool_summary(sp: Spool) -> SpoolSummary:
    return SpoolSummary(
        id=sp.id, package_id=sp.package_id, package_name=sp.package.name if sp.package else None,
        project_id=sp.package.project_id if sp.package else None,
        project_job_code=sp.package.project.job_code if sp.package and sp.package.project else None,
        name=sp.name, description=sp.description, service=sp.service, system=sp.system, level=sp.level,
        material_type_id=sp.material_type_id,
        material_type_code=sp.material_type.code if sp.material_type else None,
        workflow_id=sp.workflow_id, workflow_name=sp.workflow.name if sp.workflow else None,
        current_stage_id=sp.current_stage_id,
        current_stage_name=sp.current_stage.name if sp.current_stage else None,
        current_stage_kind=sp.current_stage.kind.value if sp.current_stage else None,
        status=sp.status, priority=sp.priority, due_date=sp.due_date,
        assigned_to_id=sp.assigned_to_id,
        assigned_to_name=sp.assigned_to.full_name if sp.assigned_to else None,
        drawing_url=sp.drawing_url, drawing_revision=sp.drawing_revision,
        total_length_in=sp.total_length_in, weight_lb=sp.weight_lb, joint_count=sp.joint_count,
        item_count=sp.item_count, estimated_hours=sp.estimated_hours, actual_hours=sp.actual_hours,
        percent_complete=spool_percent_complete(sp), updated_at=sp.updated_at,
    )


def stage_event_out(ev: StageEvent) -> StageEventOut:
    return StageEventOut(
        id=ev.id, spool_id=ev.spool_id, stage_id=ev.stage_id,
        stage_name=ev.stage.name if ev.stage else (ev.data or {}).get("stage_name"), action=ev.action, user_id=ev.user_id,
        user_name=ev.user.full_name if ev.user else None, notes=ev.notes,
        duration_minutes=ev.duration_minutes, data=ev.data or {}, occurred_at=ev.occurred_at,
    )


def spool_detail(sp: Spool) -> SpoolDetail:
    base = spool_summary(sp).model_dump()
    return SpoolDetail(
        **base,
        revit_view_name=sp.revit_view_name, revit_sheet_number=sp.revit_sheet_number, attrs=sp.attrs or {},
        stages=[StageOut.model_validate(s) for s in ordered_stages(sp.workflow)],
        items=sp.items,
        events=[stage_event_out(e) for e in sp.events],
        cuts=sp.cuts,
        joints=[JointOut.model_validate({**j.__dict__, "welder_name": j.welder.full_name if j.welder else None})
                for j in sp.joints],
        inspections=[QCInspectionOut.model_validate(
            {**i.__dict__, "inspector_name": i.inspector.full_name if i.inspector else None}) for i in sp.inspections],
    )


def package_out(p: Package) -> PackageOut:
    spools = p.spools
    n = len(spools)
    done = sum(1 for s in spools if s.status in DONE)
    pct = round(sum(spool_percent_complete(s) for s in spools) / n, 1) if n else 0.0
    return PackageOut(
        id=p.id, project_id=p.project_id, project_job_code=p.project.job_code if p.project else None,
        project_name=p.project.name if p.project else None,
        name=p.name, sheet_number=p.sheet_number, sheet_name=p.sheet_name, level=p.level, area=p.area,
        system=p.system, status=p.status, priority=p.priority, due_date=p.due_date, need_by_date=p.need_by_date,
        workflow_id=p.workflow_id, package_map_url=p.package_map_url, notes=p.notes, approved_at=p.approved_at,
        source_revision=p.source_revision, created_at=p.created_at, updated_at=p.updated_at,
        spool_count=n, spools_complete=done,
        spools_in_progress=sum(1 for s in spools if s.status == SpoolStatus.in_progress),
        spools_rejected=sum(1 for s in spools if s.status == SpoolStatus.rejected),
        percent_complete=pct,
    )


def project_out(p: Project) -> ProjectOut:
    spools = [s for pk in p.packages for s in pk.spools]
    n = len(spools)
    done = sum(1 for s in spools if s.status in DONE)
    pct = round(sum(spool_percent_complete(s) for s in spools) / n, 1) if n else 0.0
    return ProjectOut(
        id=p.id, job_code=p.job_code, job_number=p.job_number, name=p.name, customer=p.customer,
        location=p.location, status=p.status, revit_file=p.revit_file, shop=p.shop, notes=p.notes,
        created_at=p.created_at, package_count=len(p.packages), spool_count=n, spools_complete=done,
        percent_complete=pct,
    )


def shipment_out(s: Shipment) -> ShipmentOut:
    return ShipmentOut(
        id=s.id, project_id=s.project_id, shipment_number=s.shipment_number, status=s.status,
        requested_date=s.requested_date, ship_date=s.ship_date, carrier=s.carrier, truck=s.truck,
        destination=s.destination, bol_number=s.bol_number, notes=s.notes, received_at=s.received_at,
        spool_count=len(s.spools), spools=[spool_summary(link.spool) for link in s.spools],
    )
