"""Workflow engine: resolves which workflow a spool follows and moves spools
through stages, recording StageEvents, TimeEntries and rollups."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    MaterialType,
    Package,
    PackageStatus,
    Spool,
    SpoolStatus,
    StageEvent,
    StageEventAction,
    StageKind,
    TimeEntry,
    User,
    UserRole,
    WorkflowRule,
    WorkflowStage,
    WorkflowTemplate,
)


FINISHED = {SpoolStatus.complete, SpoolStatus.shipped, SpoolStatus.received, SpoolStatus.installed}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ resolution


def match_material_type(db: Session, *hints: Optional[str]) -> Optional[MaterialType]:
    """Find a material type whose keywords appear in any of the hint strings."""
    text = " ".join(h for h in hints if h).lower()
    if not text:
        return None
    best: Optional[MaterialType] = None
    best_len = 0
    for mt in db.scalars(select(MaterialType).where(MaterialType.is_active.is_(True))).all():
        for kw in mt.match_keywords or []:
            k = str(kw).lower()
            if k and k in text and len(k) > best_len:
                best, best_len = mt, len(k)
    return best


def resolve_workflow(db: Session, material_type: Optional[MaterialType],
                     project_id: Optional[str], package: Optional[Package] = None
                     ) -> Optional[WorkflowTemplate]:
    """Project-specific rule > global rule > package workflow > default workflow."""
    if material_type is not None:
        rules = db.scalars(
            select(WorkflowRule).where(WorkflowRule.material_type_id == material_type.id)
        ).all()
        for r in rules:
            if r.project_id and r.project_id == project_id and r.workflow.is_active:
                return r.workflow
        for r in rules:
            if r.project_id is None and r.workflow.is_active:
                return r.workflow
    if package is not None and package.workflow is not None and package.workflow.is_active:
        return package.workflow
    return db.scalars(
        select(WorkflowTemplate).where(WorkflowTemplate.is_default.is_(True),
                                       WorkflowTemplate.is_active.is_(True))
    ).first()


def ordered_stages(workflow: Optional[WorkflowTemplate]) -> List[WorkflowStage]:
    if workflow is None:
        return []
    return sorted(workflow.stages, key=lambda s: s.sequence)


def first_shop_stage(workflow: Optional[WorkflowTemplate]) -> Optional[WorkflowStage]:
    stages = ordered_stages(workflow)
    return stages[0] if stages else None


def next_stage(workflow: Optional[WorkflowTemplate], stage: Optional[WorkflowStage]) -> Optional[WorkflowStage]:
    stages = ordered_stages(workflow)
    if stage is None:
        return stages[0] if stages else None
    for i, s in enumerate(stages):
        if s.id == stage.id:
            return stages[i + 1] if i + 1 < len(stages) else None
    return None


def previous_stage(workflow: Optional[WorkflowTemplate], stage: Optional[WorkflowStage]) -> Optional[WorkflowStage]:
    stages = ordered_stages(workflow)
    for i, s in enumerate(stages):
        if stage is not None and s.id == stage.id:
            return stages[i - 1] if i > 0 else None
    return None


def assign_workflow(db: Session, spool: Spool, workflow: Optional[WorkflowTemplate]) -> None:
    """Attach a workflow to a spool that has not started yet."""
    spool.workflow = workflow
    spool.workflow_id = workflow.id if workflow else None
    if spool.status == SpoolStatus.not_started:
        stage = first_shop_stage(workflow)
        spool.current_stage = stage
        spool.current_stage_id = stage.id if stage else None


def spool_percent_complete(spool: Spool) -> float:
    if spool.status in (SpoolStatus.complete, SpoolStatus.shipped, SpoolStatus.received, SpoolStatus.installed):
        return 100.0
    stages = ordered_stages(spool.workflow)
    if not stages or spool.current_stage_id is None:
        return 0.0
    idx = next((i for i, s in enumerate(stages) if s.id == spool.current_stage_id), 0)
    # stage in progress counts half
    done = idx + (0.5 if spool.status == SpoolStatus.in_progress else 0.0)
    return round(100.0 * done / len(stages), 1)


def estimate_hours(spool: Spool) -> Optional[float]:
    """Sum stage estimates using their unit (joint / cut / lf / spool)."""
    stages = ordered_stages(spool.workflow)
    if not stages:
        return None
    total = 0.0
    any_est = False
    cut_items = sum(1 for i in spool.items if i.is_cut_item)
    for s in stages:
        if not s.estimated_minutes_per_unit:
            continue
        any_est = True
        unit = (s.unit or "spool").lower()
        if unit == "joint":
            qty = spool.joint_count or 0
        elif unit == "cut":
            qty = cut_items
        elif unit in ("lf", "ft"):
            qty = (spool.total_length_in or 0) / 12.0
        elif unit == "item":
            qty = spool.item_count or 0
        else:
            qty = 1
        total += s.estimated_minutes_per_unit * qty
    return round(total / 60.0, 2) if any_est else None


# ------------------------------------------------------------------ permissions


def _check_role(user: User, stage: Optional[WorkflowStage], action: StageEventAction) -> None:
    if user.role == UserRole.admin:
        return
    if user.role == UserRole.viewer:
        raise HTTPException(status_code=403, detail="Viewers cannot change production status")
    if stage is not None and stage.allowed_roles and user.role.value not in stage.allowed_roles:
        raise HTTPException(
            status_code=403,
            detail=f"Stage '{stage.name}' can only be worked by: {', '.join(stage.allowed_roles)}",
        )
    if stage is not None and stage.kind == StageKind.qc and action == StageEventAction.complete:
        if user.role not in (UserRole.qc, UserRole.office):
            raise HTTPException(status_code=403, detail="Only QC or office users can sign off a QC stage")


# ------------------------------------------------------------------ actions


def _log(db: Session, spool: Spool, stage: Optional[WorkflowStage], action: StageEventAction,
         user: Optional[User], notes: Optional[str] = None, data: Optional[dict] = None,
         duration_minutes: Optional[float] = None) -> StageEvent:
    ev = StageEvent(
        spool_id=spool.id,
        stage_id=stage.id if stage else None,
        action=action,
        user_id=user.id if user else None,
        notes=notes,
        data=data or {},
        duration_minutes=duration_minutes,
        occurred_at=utcnow(),
    )
    db.add(ev)
    return ev


def _open_timer(db: Session, spool: Spool, stage: Optional[WorkflowStage], user: User) -> None:
    db.add(TimeEntry(user_id=user.id, spool_id=spool.id, stage_id=stage.id if stage else None,
                     started_at=utcnow()))


def _close_timers(db: Session, spool: Spool, user: Optional[User] = None) -> Optional[float]:
    """Close open timers on the spool (for this user, or all).  Returns minutes closed."""
    q = select(TimeEntry).where(TimeEntry.spool_id == spool.id, TimeEntry.ended_at.is_(None))
    if user is not None:
        q = q.where(TimeEntry.user_id == user.id)
    minutes = 0.0
    now = utcnow()
    closed = 0
    for te in db.scalars(q).all():
        closed += 1
        te.ended_at = now
        started = te.started_at if te.started_at.tzinfo else te.started_at.replace(tzinfo=timezone.utc)
        te.minutes = round((now - started).total_seconds() / 60.0, 2)
        minutes += te.minutes
    spool.actual_hours = round((spool.actual_hours or 0.0) + minutes / 60.0, 3)
    return minutes if closed else None


def _refresh_package_status(db: Session, package: Package) -> None:
    if package.status in (PackageStatus.cancelled, PackageStatus.pending_approval):
        return
    statuses = [s.status for s in package.spools]
    if not statuses:
        return
    terminal = {SpoolStatus.complete, SpoolStatus.shipped, SpoolStatus.received, SpoolStatus.installed}
    if all(s in terminal for s in statuses):
        package.status = (PackageStatus.shipped
                          if all(s in (SpoolStatus.shipped, SpoolStatus.received, SpoolStatus.installed) for s in statuses)
                          else PackageStatus.complete)
    elif any(s != SpoolStatus.not_started for s in statuses):
        package.status = PackageStatus.in_progress
    else:
        package.status = PackageStatus.approved


def apply_action(db: Session, spool: Spool, user: User, action: StageEventAction,
                 notes: Optional[str] = None, target_stage_id: Optional[str] = None,
                 data: Optional[dict] = None, duration_minutes: Optional[float] = None) -> StageEvent:
    """Apply a shop-floor action to a spool and return the recorded event."""
    package = spool.package
    if package.status == PackageStatus.pending_approval and action not in (StageEventAction.note,):
        raise HTTPException(status_code=409, detail="Package has not been approved for fabrication")
    if package.status == PackageStatus.cancelled:
        raise HTTPException(status_code=409, detail="Package is cancelled")

    stage = spool.current_stage
    if spool.workflow is None:
        raise HTTPException(status_code=409, detail="Spool has no workflow assigned")
    if spool.status in FINISHED and action != StageEventAction.note:
        # the only way back in is an explicit reject-to-stage on a complete (not yet shipped) spool
        reopen = (action == StageEventAction.reject and spool.status == SpoolStatus.complete and target_stage_id)
        if not reopen:
            raise HTTPException(status_code=409, detail=f"Spool is already {spool.status.value}"
                                + ("; reject it to a stage to reopen it for rework" if spool.status == SpoolStatus.complete else ""))
    if stage is None and action in (StageEventAction.start, StageEventAction.complete):
        stage = first_shop_stage(spool.workflow)
        spool.current_stage = stage
        spool.current_stage_id = stage.id if stage else None

    _check_role(user, stage, action)
    data = dict(data or {})

    if action == StageEventAction.note:
        return _log(db, spool, stage, action, user, notes, data)

    if action == StageEventAction.hold:
        if spool.status in FINISHED:
            raise HTTPException(status_code=409, detail="Spool is already finished")
        if spool.status == SpoolStatus.on_hold:
            raise HTTPException(status_code=409, detail="Spool is already on hold")
        _close_timers(db, spool)
        data.setdefault("previous_status", spool.status.value)
        spool.status = SpoolStatus.on_hold
        ev = _log(db, spool, stage, action, user, notes, data)

    elif action == StageEventAction.release:
        if spool.status not in (SpoolStatus.on_hold, SpoolStatus.rejected):
            raise HTTPException(status_code=409, detail="Spool is not on hold")
        # go back to where the spool was before the hold (rejected stays rejected)
        last_hold = next((e for e in reversed(spool.events) if e.action == StageEventAction.hold), None)
        prev = (last_hold.data or {}).get("previous_status") if last_hold else None
        if spool.status == SpoolStatus.rejected or prev == SpoolStatus.rejected.value:
            spool.status = SpoolStatus.rejected if spool.status == SpoolStatus.on_hold and prev == SpoolStatus.rejected.value else SpoolStatus.not_started
        else:
            spool.status = SpoolStatus.not_started
        ev = _log(db, spool, stage, action, user, notes, data)

    elif action == StageEventAction.start:
        if spool.status == SpoolStatus.on_hold:
            raise HTTPException(status_code=409, detail="Release the hold before starting work")
        if spool.status in FINISHED:
            raise HTTPException(status_code=409, detail="Spool is already finished")
        if stage is None:
            raise HTTPException(status_code=409, detail="No stage to start")
        spool.status = SpoolStatus.in_progress
        if spool.assigned_to_id is None:
            spool.assigned_to_id = user.id
        _open_timer(db, spool, stage, user)
        ev = _log(db, spool, stage, action, user, notes, data)

    elif action in (StageEventAction.complete, StageEventAction.skip):
        if spool.status == SpoolStatus.on_hold:
            raise HTTPException(status_code=409, detail="Release the hold before completing work")
        if stage is None:
            raise HTTPException(status_code=409, detail="Spool has no current stage")
        if action == StageEventAction.complete and stage.requires_photo and not data.get("photos"):
            raise HTTPException(status_code=422, detail=f"Stage '{stage.name}' requires a photo")
        if action == StageEventAction.complete and stage.kind == StageKind.cut:
            open_cuts = [c for c in spool.cuts if not c.is_complete]
            if open_cuts and not data.get("force"):
                raise HTTPException(status_code=422,
                                    detail=f"{len(open_cuts)} cut(s) still open on this spool")
        minutes = _close_timers(db, spool, user)
        if duration_minutes is None and minutes is not None:
            duration_minutes = round(minutes, 2)
        ev = _log(db, spool, stage, action, user, notes, data, duration_minutes)
        nxt = next_stage(spool.workflow, stage)
        if nxt is None:
            spool.status = SpoolStatus.complete
            spool.completed_at = utcnow()
            spool.current_stage = None
            spool.current_stage_id = None
        else:
            spool.current_stage = nxt
            spool.current_stage_id = nxt.id
            spool.status = SpoolStatus.not_started

    elif action == StageEventAction.reject:
        if stage is None and not target_stage_id:
            raise HTTPException(status_code=409, detail="Spool has no current stage to reject from")
        stages = ordered_stages(spool.workflow)
        if target_stage_id:
            target = next((s for s in stages if s.id == target_stage_id), None)
            if target is None:
                raise HTTPException(status_code=422, detail="Rework stage is not part of this workflow")
            if stage is not None and stages.index(target) > stages.index(stage):
                raise HTTPException(status_code=422, detail="Rework stage must be at or before the current stage")
        else:
            target = previous_stage(spool.workflow, stage) or stage
        _close_timers(db, spool)
        if spool.status == SpoolStatus.complete:
            data.setdefault("reopened", True)
            spool.completed_at = None
        data.setdefault("rejected_from_stage_id", stage.id if stage else None)
        data.setdefault("rework_stage_id", target.id)
        ev = _log(db, spool, stage, action, user, notes, data)
        spool.current_stage = target
        spool.current_stage_id = target.id
        spool.status = SpoolStatus.rejected
    else:  # pragma: no cover
        raise HTTPException(status_code=422, detail=f"Unsupported action {action}")

    _refresh_package_status(db, package)
    return ev


def approve_package(db: Session, package: Package, user: User) -> None:
    if package.status != PackageStatus.pending_approval:
        raise HTTPException(status_code=409, detail="Package is not pending approval")
    package.status = PackageStatus.approved
    package.approved_at = utcnow()
    package.approved_by_id = user.id
    for spool in package.spools:
        if spool.workflow is None:
            wf = resolve_workflow(db, spool.material_type, package.project_id, package)
            assign_workflow(db, spool, wf)
        elif spool.current_stage_id is None and spool.status == SpoolStatus.not_started:
            assign_workflow(db, spool, spool.workflow)
        _log(db, spool, spool.current_stage, StageEventAction.release, user, "Package approved for fabrication")
