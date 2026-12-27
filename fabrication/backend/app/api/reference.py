"""Settings endpoints: material types, workflows, rules, parameter mappings."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..models import MaterialType, ParameterMapping, Project, Spool, StageEvent, User, WorkflowRule, WorkflowStage, WorkflowTemplate
from ..schemas.reference import (
    MaterialTypeCreate, MaterialTypeOut, MaterialTypeUpdate,
    ParameterMappingCreate, ParameterMappingOut, ParameterMappingUpdate,
    WorkflowCreate, WorkflowOut, WorkflowRuleBase, WorkflowRuleOut, WorkflowUpdate,
)
from .deps import get_current_user, require_office

router = APIRouter()


# ---------------------------------------------------------------- material types
@router.get("/material-types", response_model=List[MaterialTypeOut])
def list_material_types(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.scalars(select(MaterialType).order_by(MaterialType.sort_order, MaterialType.name)).all()


@router.post("/material-types", response_model=MaterialTypeOut, status_code=201)
def create_material_type(body: MaterialTypeCreate, db: Session = Depends(get_db), _: User = Depends(require_office)):
    if db.scalars(select(MaterialType).where(MaterialType.code == body.code)).first():
        raise HTTPException(status_code=409, detail="Material type code already exists")
    mt = MaterialType(**body.model_dump())
    db.add(mt)
    db.commit()
    db.refresh(mt)
    return mt


@router.patch("/material-types/{mt_id}", response_model=MaterialTypeOut)
def update_material_type(mt_id: str, body: MaterialTypeUpdate, db: Session = Depends(get_db),
                         _: User = Depends(require_office)):
    mt = db.get(MaterialType, mt_id)
    if mt is None:
        raise HTTPException(status_code=404, detail="Material type not found")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(mt, k, v)
    db.commit()
    db.refresh(mt)
    return mt


# ---------------------------------------------------------------- workflows
@router.get("/workflows", response_model=List[WorkflowOut])
def list_workflows(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.scalars(select(WorkflowTemplate).order_by(WorkflowTemplate.name)).all()


@router.get("/workflows/{wf_id}", response_model=WorkflowOut)
def get_workflow(wf_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    wf = db.get(WorkflowTemplate, wf_id)
    if wf is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return wf


def _clear_default(db: Session, keep: WorkflowTemplate) -> None:
    for other in db.scalars(select(WorkflowTemplate).where(WorkflowTemplate.is_default.is_(True))).all():
        if other.id != keep.id:
            other.is_default = False


def _validate_stages(stages: list) -> None:
    """A workflow needs at least one stage and unique, non-blank stage codes."""
    if not stages:
        raise HTTPException(status_code=422, detail="A workflow needs at least one stage")
    codes = [(s["code"] if isinstance(s, dict) else s.code).strip().upper() for s in stages]
    if any(not c for c in codes):
        raise HTTPException(status_code=422, detail="Every stage needs a code")
    dupes = sorted({c for c in codes if codes.count(c) > 1})
    if dupes:
        raise HTTPException(status_code=422, detail=f"Duplicate stage code(s): {', '.join(dupes)}")


@router.post("/workflows", response_model=WorkflowOut, status_code=201)
def create_workflow(body: WorkflowCreate, db: Session = Depends(get_db), _: User = Depends(require_office)):
    if db.scalars(select(WorkflowTemplate).where(WorkflowTemplate.name == body.name)).first():
        raise HTTPException(status_code=409, detail="Workflow name already exists")
    _validate_stages(body.stages)
    wf = WorkflowTemplate(name=body.name, description=body.description, is_default=body.is_default,
                          is_active=body.is_active)
    for st in body.stages:
        wf.stages.append(WorkflowStage(**st.model_dump()))
    db.add(wf)
    db.flush()
    if wf.is_default:
        _clear_default(db, wf)
    db.commit()
    db.refresh(wf)
    return wf


@router.patch("/workflows/{wf_id}", response_model=WorkflowOut)
def update_workflow(wf_id: str, body: WorkflowUpdate, db: Session = Depends(get_db), _: User = Depends(require_office)):
    wf = db.get(WorkflowTemplate, wf_id)
    if wf is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    data = body.model_dump(exclude_unset=True)
    stages = data.pop("stages", None)
    if "name" in data and data["name"] != wf.name and db.scalars(
            select(WorkflowTemplate).where(WorkflowTemplate.name == data["name"])).first():
        raise HTTPException(status_code=409, detail="Workflow name already exists")
    for k, v in data.items():
        setattr(wf, k, v)
    if stages is not None:
        _validate_stages(stages)
        for st in stages:
            st["code"] = st["code"].strip().upper()
            if st.get("station") is not None:
                st["station"] = st["station"].strip() or None
        new_codes = {st["code"] for st in stages}
        for s in wf.stages:
            if s.code not in new_codes:
                n = db.scalar(select(func.count()).select_from(Spool).where(Spool.current_stage_id == s.id)) or 0
                if n:
                    raise HTTPException(status_code=409, detail=f"Cannot remove stage '{s.name}': {n} spool(s) are currently at it. Move or finish them first, or keep the stage code.")
                # keep the stage name readable in travelers after the stage row is gone
                for ev in db.scalars(select(StageEvent).where(StageEvent.stage_id == s.id)).all():
                    ev.data = {**(ev.data or {}), "stage_name": s.name}
                db.flush()
        # Replace stage list.  Existing stages with the same code keep their id so
        # spools currently sitting on them are not orphaned.
        # sequences must be unique: park existing ones first to avoid transient collisions
        for n, s in enumerate(wf.stages):
            s.sequence = -1000 - n
        db.flush()
        by_code = {s.code: s for s in wf.stages}
        new_list = []
        for st in stages:
            existing = by_code.pop(st["code"], None)
            if existing is not None:
                for k, v in st.items():
                    setattr(existing, k, v)
                new_list.append(existing)
            else:
                new_list.append(WorkflowStage(**st))
        wf.stages = new_list
    if wf.is_default:
        _clear_default(db, wf)
    db.commit()
    db.refresh(wf)
    return wf


# ---------------------------------------------------------------- rules
def _rule_out(r: WorkflowRule) -> WorkflowRuleOut:
    return WorkflowRuleOut(id=r.id, material_type_id=r.material_type_id, project_id=r.project_id,
                           workflow_id=r.workflow_id, material_type_code=r.material_type.code if r.material_type else None,
                           workflow_name=r.workflow.name if r.workflow else None)


@router.get("/workflow-rules", response_model=List[WorkflowRuleOut])
def list_rules(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return [_rule_out(r) for r in db.scalars(select(WorkflowRule)).all()]


@router.put("/workflow-rules", response_model=WorkflowRuleOut)
def upsert_rule(body: WorkflowRuleBase, db: Session = Depends(get_db), _: User = Depends(require_office)):
    if db.get(MaterialType, body.material_type_id) is None:
        raise HTTPException(status_code=404, detail="Material type not found")
    if db.get(WorkflowTemplate, body.workflow_id) is None:
        raise HTTPException(status_code=404, detail="Workflow not found")
    if body.project_id and db.get(Project, body.project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    q = select(WorkflowRule).where(WorkflowRule.material_type_id == body.material_type_id)
    q = q.where(WorkflowRule.project_id == body.project_id) if body.project_id else q.where(WorkflowRule.project_id.is_(None))
    rule = db.scalars(q).first()
    if rule is None:
        rule = WorkflowRule(**body.model_dump())
        db.add(rule)
    else:
        rule.workflow_id = body.workflow_id
    db.commit()
    db.refresh(rule)
    return _rule_out(rule)


@router.delete("/workflow-rules/{rule_id}", status_code=204)
def delete_rule(rule_id: str, db: Session = Depends(get_db), _: User = Depends(require_office)):
    rule = db.get(WorkflowRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Rule not found")
    db.delete(rule)
    db.commit()


# ---------------------------------------------------------------- parameter mappings
@router.get("/parameter-mappings", response_model=List[ParameterMappingOut])
def list_mappings(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.scalars(select(ParameterMapping).order_by(ParameterMapping.sort_order, ParameterMapping.target_field)).all()


@router.get("/parameter-mappings/export")
def export_mappings(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    """Compact form consumed by the Revit side (pyRevit route / MCP tool)."""
    rows = db.scalars(select(ParameterMapping).where(ParameterMapping.is_active.is_(True))
                      .order_by(ParameterMapping.sort_order)).all()
    return {"mappings": [
        {"target": m.target_field, "sources": m.source_params, "category": m.category_filter,
         "transform": m.transform, "required": m.is_required} for m in rows
    ]}


def _check_target(db: Session, target: str, exclude_id: Optional[str] = None) -> str:
    target = target.strip()
    if not any(target.startswith(p) for p in ("package.", "spool.", "item.")) or target.endswith("."):
        raise HTTPException(status_code=422, detail="Target must start with package., spool. or item. (e.g. item.attrs.heat_number)")
    q = select(ParameterMapping).where(ParameterMapping.target_field == target)
    if exclude_id:
        q = q.where(ParameterMapping.id != exclude_id)
    if db.scalars(q).first():
        raise HTTPException(status_code=409, detail=f"A mapping for {target} already exists")
    return target


@router.post("/parameter-mappings", response_model=ParameterMappingOut, status_code=201)
def create_mapping(body: ParameterMappingCreate, db: Session = Depends(get_db), _: User = Depends(require_office)):
    body.target_field = _check_target(db, body.target_field)
    m = ParameterMapping(**body.model_dump())
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


@router.patch("/parameter-mappings/{m_id}", response_model=ParameterMappingOut)
def update_mapping(m_id: str, body: ParameterMappingUpdate, db: Session = Depends(get_db),
                   _: User = Depends(require_office)):
    m = db.get(ParameterMapping, m_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Mapping not found")
    if body.target_field is not None:
        body.target_field = _check_target(db, body.target_field, exclude_id=m.id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    db.commit()
    db.refresh(m)
    return m


@router.delete("/parameter-mappings/{m_id}", status_code=204)
def delete_mapping(m_id: str, db: Session = Depends(get_db), _: User = Depends(require_office)):
    m = db.get(ParameterMapping, m_id)
    if m is None:
        raise HTTPException(status_code=404, detail="Mapping not found")
    db.delete(m)
    db.commit()
