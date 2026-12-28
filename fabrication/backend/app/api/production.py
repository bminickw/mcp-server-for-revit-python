"""Projects, packages, spools, shop-floor actions, cuts, joints, QC, shipments, dashboard."""

from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..core.database import get_db
from ..models import (
    ActivityLog, Cut, Joint, JointStatus, Package, PackageStatus, Project, ProjectStatus,
    QCInspection, QCResult, Shipment, ShipmentSpool, ShipmentStatus, Spool, SpoolStatus,
    StageEvent, StageEventAction, StageKind, User, UserRole, WorkflowStage, WorkflowTemplate, MaterialType,
)
from ..schemas.common import Page
from ..schemas.production import (
    BulkStageActionRequest, CutOut, CutUpdate, DashboardSummary, JointCreate, JointOut, JointUpdate,
    PackageCreate, PackageOut, PackageUpdate, ProjectCreate, ProjectOut, ProjectUpdate,
    QCInspectionCreate, QCInspectionOut, ShipmentCreate, ShipmentOut, ShipmentUpdate,
    SpoolDetail, SpoolSummary, SpoolUpdate, StageActionRequest, StageCount, StageEventOut,
)
from ..services import workflow as wf
from ..services.serializers import (
    package_out, project_out, shipment_out, spool_detail, spool_summary, stage_event_out, DONE,
)
from .deps import get_current_user, require_office, require_production

router = APIRouter()


def _get_or_404(db: Session, model, obj_id: str, name: str):
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{name} not found")
    return obj


# ================================================================== projects
@router.get("/projects", response_model=List[ProjectOut])
def list_projects(status: Optional[ProjectStatus] = None, db: Session = Depends(get_db),
                  _: User = Depends(get_current_user)):
    q = select(Project).options(selectinload(Project.packages).selectinload(Package.spools))
    if status:
        q = q.where(Project.status == status)
    return [project_out(p) for p in db.scalars(q.order_by(Project.job_code)).all()]


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectCreate, db: Session = Depends(get_db), _: User = Depends(require_office)):
    if db.scalars(select(Project).where(Project.job_code == body.job_code)).first():
        raise HTTPException(status_code=409, detail="Job code already exists")
    p = Project(**body.model_dump())
    db.add(p)
    db.commit()
    db.refresh(p)
    return project_out(p)


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return project_out(_get_or_404(db, Project, project_id, "Project"))


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def update_project(project_id: str, body: ProjectUpdate, db: Session = Depends(get_db),
                   _: User = Depends(require_office)):
    p = _get_or_404(db, Project, project_id, "Project")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(p, k, v)
    db.commit()
    db.refresh(p)
    return project_out(p)


# ================================================================== packages
@router.get("/packages", response_model=List[PackageOut])
def list_packages(project_id: Optional[str] = None, status: Optional[PackageStatus] = None,
                  db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    q = select(Package).options(selectinload(Package.spools), selectinload(Package.project))
    if project_id:
        q = q.where(Package.project_id == project_id)
    if status:
        q = q.where(Package.status == status)
    return [package_out(p) for p in db.scalars(q.order_by(Package.due_date.is_(None), Package.due_date, Package.name)).all()]


@router.post("/packages", response_model=PackageOut, status_code=201)
def create_package(body: PackageCreate, db: Session = Depends(get_db), _: User = Depends(require_office)):
    _get_or_404(db, Project, body.project_id, "Project")
    if db.scalars(select(Package).where(Package.project_id == body.project_id, Package.name == body.name)).first():
        raise HTTPException(status_code=409, detail="Package name already exists on this project")
    p = Package(**body.model_dump())
    db.add(p)
    db.commit()
    db.refresh(p)
    return package_out(p)


@router.get("/packages/{package_id}", response_model=PackageOut)
def get_package(package_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return package_out(_get_or_404(db, Package, package_id, "Package"))


@router.patch("/packages/{package_id}", response_model=PackageOut)
def update_package(package_id: str, body: PackageUpdate, db: Session = Depends(get_db),
                   _: User = Depends(require_office)):
    p = _get_or_404(db, Package, package_id, "Package")
    data = body.model_dump(exclude_unset=True)
    if "workflow_id" in data and data["workflow_id"]:
        _get_or_404(db, WorkflowTemplate, data["workflow_id"], "Workflow")
    new_status = data.pop("status", None)
    if new_status is not None:
        # package status is derived from its spools; the office can only cancel or un-cancel
        if new_status == PackageStatus.cancelled:
            if any(s.status in (SpoolStatus.shipped, SpoolStatus.received, SpoolStatus.installed) for s in p.spools):
                raise HTTPException(status_code=409, detail="Package has shipped spools and cannot be cancelled")
            for s in p.spools:
                wf._close_timers(db, s)
            p.status = PackageStatus.cancelled
        elif p.status == PackageStatus.cancelled and new_status in (PackageStatus.approved, PackageStatus.pending_approval):
            p.status = PackageStatus.pending_approval if new_status == PackageStatus.pending_approval else PackageStatus.approved
            if p.status == PackageStatus.approved:
                wf._refresh_package_status(db, p)
        elif new_status != p.status:
            raise HTTPException(status_code=422, detail="Package status follows its spools; approve it with /approve or set it to cancelled")
    for k, v in data.items():
        setattr(p, k, v)
    # pushing a priority / due date down to spools that have none of their own
    if "priority" in data:
        for s in p.spools:
            s.priority = p.priority
    if "due_date" in data:
        for s in p.spools:
            s.due_date = s.due_date or p.due_date
    db.commit()
    db.refresh(p)
    return package_out(p)


@router.post("/packages/{package_id}/approve", response_model=PackageOut)
def approve_package(package_id: str, db: Session = Depends(get_db), user: User = Depends(require_office)):
    p = _get_or_404(db, Package, package_id, "Package")
    wf.approve_package(db, p, user)
    db.add(ActivityLog(user_id=user.id, entity_type="package", entity_id=p.id, action="approved"))
    db.commit()
    db.refresh(p)
    return package_out(p)


@router.get("/packages/{package_id}/spools", response_model=List[SpoolSummary])
def package_spools(package_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    p = _get_or_404(db, Package, package_id, "Package")
    return [spool_summary(s) for s in sorted(p.spools, key=lambda s: s.name)]


@router.get("/packages/{package_id}/bom")
def package_bom(package_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Combined bill of materials grouped by description / size / material."""
    p = _get_or_404(db, Package, package_id, "Package")
    groups = {}
    for s in p.spools:
        for i in s.items:
            key = (i.description or i.family or "?", i.size or "", i.material or i.specification or "")
            g = groups.setdefault(key, {"description": key[0], "size": key[1], "material": key[2],
                                        "quantity": 0.0, "length_in": 0.0, "spools": set()})
            g["quantity"] += i.quantity or 1
            g["length_in"] += (i.length_in or 0) * (i.quantity or 1)
            g["spools"].add(s.name)
    rows = []
    for g in groups.values():
        g["spools"] = sorted(g["spools"])
        g["length_ft"] = round(g["length_in"] / 12.0, 2)
        g["length_in"] = round(g["length_in"], 2)
        rows.append(g)
    rows.sort(key=lambda r: (r["material"], r["description"], r["size"]))
    return {"package": p.name, "rows": rows}


# ================================================================== spools
@router.get("/spools", response_model=Page[SpoolSummary])
def list_spools(
    project_id: Optional[str] = None, package_id: Optional[str] = None,
    status: Optional[SpoolStatus] = None, stage_kind: Optional[StageKind] = None,
    stage_id: Optional[str] = None, station: Optional[str] = None,
    material_type_id: Optional[str] = None, assigned_to_id: Optional[str] = None,
    q: Optional[str] = None, due_before: Optional[date] = None,
    limit: int = Query(200, le=1000), offset: int = 0,
    db: Session = Depends(get_db), _: User = Depends(get_current_user),
):
    stmt = select(Spool).join(Package).options(
        selectinload(Spool.package).selectinload(Package.project),
        selectinload(Spool.workflow).selectinload(WorkflowTemplate.stages),
        selectinload(Spool.current_stage), selectinload(Spool.material_type), selectinload(Spool.assigned_to))
    if project_id:
        stmt = stmt.where(Package.project_id == project_id)
    if package_id:
        stmt = stmt.where(Spool.package_id == package_id)
    if status:
        stmt = stmt.where(Spool.status == status)
    if stage_id:
        stmt = stmt.where(Spool.current_stage_id == stage_id)
    if stage_kind or station:
        # shop-floor views: only released work
        stmt = stmt.join(WorkflowStage, Spool.current_stage_id == WorkflowStage.id)
        stmt = stmt.where(Package.status.in_([PackageStatus.approved, PackageStatus.in_progress]))
        if stage_kind:
            stmt = stmt.where(WorkflowStage.kind == stage_kind)
        if station:
            stmt = stmt.where(WorkflowStage.station == station)
    if material_type_id:
        stmt = stmt.where(Spool.material_type_id == material_type_id)
    if assigned_to_id:
        stmt = stmt.where(Spool.assigned_to_id == assigned_to_id)
    if due_before:
        stmt = stmt.where(Spool.due_date <= due_before)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Spool.name.ilike(like) | Package.name.ilike(like) | Spool.service.ilike(like))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Spool.priority.desc(), Spool.due_date.is_(None), Spool.due_date, Spool.name)
                      .offset(offset).limit(limit)).all()
    return Page(items=[spool_summary(s) for s in rows], total=total or 0)


@router.get("/spools/{spool_id}", response_model=SpoolDetail)
def get_spool(spool_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return spool_detail(_get_or_404(db, Spool, spool_id, "Spool"))


@router.patch("/spools/{spool_id}", response_model=SpoolDetail)
def update_spool(spool_id: str, body: SpoolUpdate, db: Session = Depends(get_db), user: User = Depends(require_office)):
    s = _get_or_404(db, Spool, spool_id, "Spool")
    data = body.model_dump(exclude_unset=True)
    new_wf = data.pop("workflow_id", None) or None
    clear_mt = "material_type_id" in data and not data["material_type_id"]
    new_mt = data.pop("material_type_id", None) or None
    for k, v in data.items():
        setattr(s, k, v)
    if clear_mt:
        s.material_type = None
        s.material_type_id = None
    if new_mt is not None:
        s.material_type = _get_or_404(db, MaterialType, new_mt, "Material type")
        if new_wf is None and s.status == SpoolStatus.not_started and not s.events:
            wf.assign_workflow(db, s, wf.resolve_workflow(db, s.material_type, s.package.project_id, s.package))
    if new_wf is not None:
        if s.status not in (SpoolStatus.not_started,) or any(e.action in (StageEventAction.start, StageEventAction.complete) for e in s.events):
            raise HTTPException(status_code=409, detail="Cannot change workflow once work has started")
        wf.assign_workflow(db, s, _get_or_404(db, WorkflowTemplate, new_wf, "Workflow"))
    if s.estimated_hours is None:
        s.estimated_hours = wf.estimate_hours(s)
    db.commit()
    db.refresh(s)
    return spool_detail(s)


@router.post("/spools/{spool_id}/action", response_model=SpoolDetail)
def spool_action(spool_id: str, body: StageActionRequest, db: Session = Depends(get_db),
                 user: User = Depends(require_production)):
    s = _get_or_404(db, Spool, spool_id, "Spool")
    wf.apply_action(db, s, user, body.action, body.notes, body.stage_id, body.data, body.duration_minutes)
    db.commit()
    db.refresh(s)
    return spool_detail(s)


@router.post("/spools/bulk-action", response_model=List[SpoolSummary])
def bulk_action(body: BulkStageActionRequest, db: Session = Depends(get_db), user: User = Depends(require_production)):
    out = []
    for sid in body.spool_ids:
        s = _get_or_404(db, Spool, sid, "Spool")
        wf.apply_action(db, s, user, body.action, body.notes, body.stage_id, body.data, body.duration_minutes)
        out.append(s)
    db.commit()
    return [spool_summary(s) for s in out]


# ---- cuts
@router.get("/spools/{spool_id}/cuts", response_model=List[CutOut])
def list_cuts(spool_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return _get_or_404(db, Spool, spool_id, "Spool").cuts


@router.patch("/cuts/{cut_id}", response_model=CutOut)
def update_cut(cut_id: str, body: CutUpdate, db: Session = Depends(get_db), user: User = Depends(require_production)):
    c = _get_or_404(db, Cut, cut_id, "Cut")
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(c, k, v)
    if data.get("is_complete"):
        c.cut_by_id = user.id
        c.cut_at = datetime.now(timezone.utc)
    elif "is_complete" in data:
        c.cut_by_id = None
        c.cut_at = None
    db.commit()
    db.refresh(c)
    return c


@router.get("/cut-list", response_model=List[CutOut])
def cut_list(project_id: Optional[str] = None, package_id: Optional[str] = None, open_only: bool = True,
             db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Shop cut list across packages (feeds a saw station / TigerStop export later)."""
    stmt = select(Cut).join(Spool).join(Package).join(WorkflowStage, Spool.current_stage_id == WorkflowStage.id)
    stmt = stmt.where(Package.status.in_([PackageStatus.approved, PackageStatus.in_progress]))
    stmt = stmt.where(WorkflowStage.kind.in_([StageKind.cut, StageKind.material]))
    if project_id:
        stmt = stmt.where(Package.project_id == project_id)
    if package_id:
        stmt = stmt.where(Spool.package_id == package_id)
    if open_only:
        stmt = stmt.where(Cut.is_complete.is_(False))
    stmt = stmt.options(selectinload(Cut.spool).selectinload(Spool.package))
    return db.scalars(stmt.order_by(Cut.material, Cut.size, Cut.cut_length_in.desc())).all()


# ---- joints
@router.get("/spools/{spool_id}/joints", response_model=List[JointOut])
def list_joints(spool_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return spool_detail(_get_or_404(db, Spool, spool_id, "Spool")).joints


@router.post("/spools/{spool_id}/joints", response_model=JointOut, status_code=201)
def create_joint(spool_id: str, body: JointCreate, db: Session = Depends(get_db), user: User = Depends(require_production)):
    s = _get_or_404(db, Spool, spool_id, "Spool")
    if any(j.joint_number == body.joint_number for j in s.joints):
        raise HTTPException(status_code=409, detail="Joint number already exists on this spool")
    j = Joint(spool_id=s.id, **body.model_dump())
    if body.joint_type == JointStatus.pending and s.material_type:  # pragma: no cover
        j.joint_type = s.material_type.default_joint_type
    db.add(j)
    s.joint_count = max(s.joint_count, len(s.joints) + 1)
    db.commit()
    db.refresh(j)
    return spool_detail(s).joints[-1] if False else JointOut.model_validate({**j.__dict__, "welder_name": None})


@router.post("/spools/{spool_id}/joints/generate", response_model=List[JointOut])
def generate_joints(spool_id: str, db: Session = Depends(get_db), user: User = Depends(require_production)):
    """Create numbered joints up to spool.joint_count using the material's default joint type."""
    s = _get_or_404(db, Spool, spool_id, "Spool")
    jt = s.material_type.default_joint_type if s.material_type else None
    existing = {j.joint_number for j in s.joints}
    sizes = sorted({i.size for i in s.items if i.size}, key=lambda x: x or "")
    for n in range(1, max(s.joint_count, len(existing)) + 1):
        num = f"J{n:02d}"
        if num not in existing:
            db.add(Joint(spool_id=s.id, joint_number=num, joint_type=jt or "other",
                         size=sizes[0] if len(sizes) == 1 else None))
    db.commit()
    db.refresh(s)
    return spool_detail(s).joints


@router.patch("/joints/{joint_id}", response_model=JointOut)
def update_joint(joint_id: str, body: JointUpdate, db: Session = Depends(get_db), user: User = Depends(require_production)):
    j = _get_or_404(db, Joint, joint_id, "Joint")
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(j, k, v)
    if data.get("status") == JointStatus.complete.value or data.get("status") == JointStatus.complete:
        j.completed_at = datetime.now(timezone.utc)
        if j.welder_id is None and j.joint_type in ("butt_weld", "socket_weld", "fillet_weld"):
            j.welder_id = user.id
        if j.fitter_id is None:
            j.fitter_id = user.id
    if data.get("status") in (JointStatus.inspected, JointStatus.inspected.value):
        if user.role not in (UserRole.qc, UserRole.office, UserRole.admin):
            raise HTTPException(status_code=403, detail="Only QC can mark a joint inspected")
        j.inspected_by_id = user.id
        j.inspected_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(j)
    return JointOut.model_validate({**j.__dict__, "welder_name": j.welder.full_name if j.welder else None})


@router.get("/joint-log")
def joint_log(project_id: Optional[str] = None, package_id: Optional[str] = None, welder_id: Optional[str] = None,
              db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Weld / joint log, the basis of welder continuity reporting."""
    stmt = select(Joint).join(Spool).join(Package)
    if project_id:
        stmt = stmt.where(Package.project_id == project_id)
    if package_id:
        stmt = stmt.where(Spool.package_id == package_id)
    if welder_id:
        stmt = stmt.where(Joint.welder_id == welder_id)
    rows = db.scalars(stmt.order_by(Package.name, Spool.name, Joint.joint_number)).all()
    return [{
        "package": j.spool.package.name, "spool": j.spool.name, "joint_number": j.joint_number,
        "joint_type": j.joint_type.value, "size": j.size, "status": j.status.value,
        "fitter": j.fitter.full_name if j.fitter else None, "welder": j.welder.full_name if j.welder else None,
        "weld_procedure": j.weld_procedure, "completed_at": j.completed_at,
        "inspected_by": j.inspected_by.full_name if j.inspected_by else None, "inspected_at": j.inspected_at,
    } for j in rows]


# ---- QC
@router.post("/spools/{spool_id}/inspections", response_model=SpoolDetail, status_code=201)
def record_inspection(spool_id: str, body: QCInspectionCreate, db: Session = Depends(get_db),
                      user: User = Depends(require_production)):
    """Record a QC result.  Pass completes the QC stage; fail rejects to the rework stage."""
    if user.role not in (UserRole.qc, UserRole.office, UserRole.admin):
        raise HTTPException(status_code=403, detail="Only QC or office users can record inspections")
    s = _get_or_404(db, Spool, spool_id, "Spool")
    stage = s.current_stage
    insp = QCInspection(spool_id=s.id, stage_id=stage.id if stage else None, inspector_id=user.id,
                        result=body.result, checklist=body.checklist, defects=body.defects,
                        rework_stage_id=body.rework_stage_id, photos=body.photos)
    db.add(insp)
    data = {"inspection": True, "checklist": body.checklist, "photos": body.photos}
    if stage is not None and stage.kind == StageKind.qc:
        if body.result == QCResult.fail:
            wf.apply_action(db, s, user, StageEventAction.reject, body.defects, body.rework_stage_id, data)
        else:
            if s.status != SpoolStatus.in_progress:
                wf.apply_action(db, s, user, StageEventAction.start, None, None, {})
            for j in s.joints:
                if j.status == JointStatus.complete:
                    j.status = JointStatus.inspected
                    j.inspected_by_id = user.id
                    j.inspected_at = datetime.now(timezone.utc)
            wf.apply_action(db, s, user, StageEventAction.complete, body.defects, None, data)
    elif stage is None and s.status == SpoolStatus.complete and body.result == QCResult.fail and body.rework_stage_id:
        wf.apply_action(db, s, user, StageEventAction.reject, body.defects, body.rework_stage_id, data)
    else:
        wf.apply_action(db, s, user, StageEventAction.note, f"QC {body.result.value}: {body.defects or ''}".strip(), None, data)
    db.commit()
    db.refresh(s)
    return spool_detail(s)


# ================================================================== shipments
@router.get("/shipments", response_model=List[ShipmentOut])
def list_shipments(project_id: Optional[str] = None, status: Optional[ShipmentStatus] = None,
                   db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    q = select(Shipment)
    if project_id:
        q = q.where(Shipment.project_id == project_id)
    if status:
        q = q.where(Shipment.status == status)
    return [shipment_out(s) for s in db.scalars(q.order_by(Shipment.created_at.desc())).all()]


def _add_spools(db: Session, sh: Shipment, spool_ids: List[str]) -> None:
    have = {l.spool_id for l in sh.spools}
    for sid in spool_ids:
        if sid in have:
            continue
        sp = _get_or_404(db, Spool, sid, "Spool")
        if sp.package.project_id != sh.project_id:
            raise HTTPException(status_code=422, detail=f"Spool {sp.name} is on a different project")
        if sp.status not in (SpoolStatus.complete, SpoolStatus.shipped):
            raise HTTPException(status_code=422, detail=f"Spool {sp.name} is not complete ({sp.status.value}) and cannot ship")
        if sh.status in (ShipmentStatus.shipped, ShipmentStatus.received):
            raise HTTPException(status_code=409, detail="Shipment has already left; create a new shipment")
        sh.spools.append(ShipmentSpool(spool_id=sp.id))


@router.post("/shipments", response_model=ShipmentOut, status_code=201)
def create_shipment(body: ShipmentCreate, db: Session = Depends(get_db), user: User = Depends(require_production)):
    _get_or_404(db, Project, body.project_id, "Project")
    if db.scalars(select(Shipment).where(Shipment.project_id == body.project_id,
                                         Shipment.shipment_number == body.shipment_number)).first():
        raise HTTPException(status_code=409, detail="Shipment number already exists on this project")
    data = body.model_dump()
    spool_ids = data.pop("spool_ids")
    sh = Shipment(**data)
    db.add(sh)
    db.flush()
    _add_spools(db, sh, spool_ids)
    db.commit()
    db.refresh(sh)
    return shipment_out(sh)


@router.patch("/shipments/{shipment_id}", response_model=ShipmentOut)
def update_shipment(shipment_id: str, body: ShipmentUpdate, db: Session = Depends(get_db),
                    user: User = Depends(require_production)):
    sh = _get_or_404(db, Shipment, shipment_id, "Shipment")
    data = body.model_dump(exclude_unset=True)
    add = data.pop("add_spool_ids", [])
    remove = data.pop("remove_spool_ids", [])
    new_status = data.pop("status", None)
    for k, v in data.items():
        setattr(sh, k, v)
    _add_spools(db, sh, add)
    for link in list(sh.spools):
        if link.spool_id in remove:
            sh.spools.remove(link)
    if new_status:
        order = [ShipmentStatus.requested, ShipmentStatus.loading, ShipmentStatus.shipped, ShipmentStatus.received]
        new_status = ShipmentStatus(new_status)
        if order.index(new_status) < order.index(sh.status):
            raise HTTPException(status_code=409, detail=f"Shipment is already {sh.status.value}")
        if new_status == ShipmentStatus.received and sh.status != ShipmentStatus.shipped:
            raise HTTPException(status_code=409, detail="Mark the shipment shipped before receiving it")
        if new_status in (ShipmentStatus.shipped, ShipmentStatus.received) and not sh.spools:
            raise HTTPException(status_code=422, detail="Add spools before shipping")
        sh.status = new_status
        now = datetime.now(timezone.utc)
        if sh.status == ShipmentStatus.loading:
            for link in sh.spools:
                link.loaded_at = link.loaded_at or now
        if sh.status == ShipmentStatus.shipped:
            sh.ship_date = sh.ship_date or now.date()
            for link in sh.spools:
                sp = link.spool
                if sp.status in (SpoolStatus.complete, SpoolStatus.shipped):
                    sp.status = SpoolStatus.shipped
                    db.add(StageEvent(spool_id=sp.id, stage_id=None, action=StageEventAction.complete,
                                      user_id=user.id, notes=f"Shipped on {sh.shipment_number}",
                                      data={"shipment_id": sh.id}))
                wf._refresh_package_status(db, sp.package)
        if sh.status == ShipmentStatus.received:
            sh.received_at = now
            for link in sh.spools:
                link.spool.status = SpoolStatus.received
                db.add(StageEvent(spool_id=link.spool_id, action=StageEventAction.complete, user_id=user.id,
                                  notes=f"Received in field ({sh.shipment_number})", data={"shipment_id": sh.id}))
    db.commit()
    db.refresh(sh)
    return shipment_out(sh)


@router.get("/shipments/{shipment_id}/bol")
def bill_of_lading(shipment_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    sh = _get_or_404(db, Shipment, shipment_id, "Shipment")
    return {
        "shipment_number": sh.shipment_number, "bol_number": sh.bol_number, "project": sh.project.name,
        "job_code": sh.project.job_code, "ship_date": sh.ship_date, "carrier": sh.carrier, "truck": sh.truck,
        "destination": sh.destination, "status": sh.status.value,
        "lines": [{
            "package": l.spool.package.name, "spool": l.spool.name, "service": l.spool.service,
            "level": l.spool.level, "weight_lb": l.spool.weight_lb, "length_ft": round((l.spool.total_length_in or 0) / 12, 1),
            "loaded_at": l.loaded_at,
        } for l in sh.spools],
        "total_weight_lb": round(sum(l.spool.weight_lb or 0 for l in sh.spools), 1),
        "spool_count": len(sh.spools),
    }


# ================================================================== dashboard
@router.get("/dashboard/summary", response_model=DashboardSummary)
def dashboard(project_id: Optional[str] = None, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    sq = select(Spool).join(Package)
    pq = select(Package)
    if project_id:
        sq = sq.where(Package.project_id == project_id)
        pq = pq.where(Package.project_id == project_id)
    spools = db.scalars(sq.options(selectinload(Spool.current_stage), selectinload(Spool.material_type))).all()
    packages = db.scalars(pq).all()
    today = date.today()
    week = today + timedelta(days=7)
    by_status = {}
    for s in spools:
        by_status[s.status] = by_status.get(s.status, 0) + 1
    stage_counts = {}
    mat = {}
    for s in spools:
        if s.current_stage and s.status not in DONE:
            k = (s.current_stage.name, s.current_stage.kind.value)
            stage_counts[k] = stage_counts.get(k, 0) + 1
        code = s.material_type.code if s.material_type else "Unassigned"
        m = mat.setdefault(code, {"code": code, "name": s.material_type.name if s.material_type else "Unassigned",
                                  "color": s.material_type.color if s.material_type else None, "total": 0, "complete": 0})
        m["total"] += 1
        if s.status in DONE:
            m["complete"] += 1
    eq = select(StageEvent).join(Spool).join(Package)
    if project_id:
        eq = eq.where(Package.project_id == project_id)
    events = db.scalars(eq.order_by(StageEvent.occurred_at.desc()).limit(15)).all()
    active_projects = db.scalar(select(func.count()).select_from(Project).where(Project.status == ProjectStatus.active)) or 0
    return DashboardSummary(
        projects_active=active_projects,
        packages_pending_approval=sum(1 for p in packages if p.status == PackageStatus.pending_approval),
        packages_in_progress=sum(1 for p in packages if p.status in (PackageStatus.approved, PackageStatus.in_progress)),
        spools_total=len(spools),
        spools_not_started=by_status.get(SpoolStatus.not_started, 0),
        spools_in_progress=by_status.get(SpoolStatus.in_progress, 0),
        spools_complete=by_status.get(SpoolStatus.complete, 0),
        spools_rejected=by_status.get(SpoolStatus.rejected, 0),
        spools_on_hold=by_status.get(SpoolStatus.on_hold, 0),
        spools_shipped=sum(by_status.get(k, 0) for k in (SpoolStatus.shipped, SpoolStatus.received, SpoolStatus.installed)),
        spools_due_this_week=sum(1 for s in spools if s.due_date and today <= s.due_date <= week and s.status not in DONE),
        spools_overdue=sum(1 for s in spools if s.due_date and s.due_date < today and s.status not in DONE),
        hours_estimated=round(sum(s.estimated_hours or 0 for s in spools), 1),
        hours_actual=round(sum(s.actual_hours or 0 for s in spools), 1),
        by_stage=[StageCount(stage_name=k[0], kind=k[1], count=v) for k, v in sorted(stage_counts.items())],
        by_material=sorted(mat.values(), key=lambda m: -m["total"]),
        recent_events=[stage_event_out(e) for e in events],
    )


@router.get("/stations")
def stations(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Distinct physical stations across active workflows, with queue counts."""
    rows = db.execute(
        select(WorkflowStage.station, WorkflowStage.kind, func.count(Package.id))
        .join(WorkflowTemplate, WorkflowStage.workflow_id == WorkflowTemplate.id)
        .outerjoin(Spool, (Spool.current_stage_id == WorkflowStage.id) & (Spool.status.notin_(list(DONE))))
        .outerjoin(Package, (Package.id == Spool.package_id) & Package.status.in_([PackageStatus.approved, PackageStatus.in_progress]))
        .where(WorkflowTemplate.is_active.is_(True), WorkflowStage.station.isnot(None))
        .group_by(WorkflowStage.station, WorkflowStage.kind)
    ).all()
    out = {}
    for station, kind, n in rows:
        o = out.setdefault(station, {"station": station, "kinds": set(), "queue": 0})
        o["kinds"].add(kind.value)
        o["queue"] += n
    return [{"station": o["station"], "kinds": sorted(o["kinds"]), "queue": o["queue"]}
            for o in sorted(out.values(), key=lambda o: o["station"])]
