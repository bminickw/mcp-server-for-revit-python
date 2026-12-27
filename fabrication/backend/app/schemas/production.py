from datetime import date, datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from ..models import (
    JointStatus,
    JointType,
    PackageStatus,
    Priority,
    ProjectStatus,
    QCResult,
    ShipmentStatus,
    SpoolStatus,
    StageEventAction,
)
from .common import ORMModel
from .reference import StageOut


# ---- projects
class ProjectBase(BaseModel):
    job_code: str
    job_number: Optional[str] = None
    name: str
    customer: Optional[str] = None
    location: Optional[str] = None
    status: ProjectStatus = ProjectStatus.active
    revit_file: Optional[str] = None
    shop: Optional[str] = None
    notes: Optional[str] = None


class ProjectCreate(ProjectBase):
    pass


class ProjectUpdate(BaseModel):
    job_code: Optional[str] = None
    job_number: Optional[str] = None
    name: Optional[str] = None
    customer: Optional[str] = None
    location: Optional[str] = None
    status: Optional[ProjectStatus] = None
    revit_file: Optional[str] = None
    shop: Optional[str] = None
    notes: Optional[str] = None


class ProjectOut(ProjectBase, ORMModel):
    id: str
    created_at: datetime
    package_count: int = 0
    spool_count: int = 0
    spools_complete: int = 0
    percent_complete: float = 0.0


# ---- packages
class PackageBase(BaseModel):
    name: str
    sheet_number: Optional[str] = None
    sheet_name: Optional[str] = None
    level: Optional[str] = None
    area: Optional[str] = None
    system: Optional[str] = None
    priority: Priority = Priority.normal
    due_date: Optional[date] = None
    need_by_date: Optional[date] = None
    workflow_id: Optional[str] = None
    package_map_url: Optional[str] = None
    notes: Optional[str] = None


class PackageCreate(PackageBase):
    project_id: str


class PackageUpdate(BaseModel):
    name: Optional[str] = None
    sheet_number: Optional[str] = None
    sheet_name: Optional[str] = None
    level: Optional[str] = None
    area: Optional[str] = None
    system: Optional[str] = None
    status: Optional[PackageStatus] = None
    priority: Optional[Priority] = None
    due_date: Optional[date] = None
    need_by_date: Optional[date] = None
    workflow_id: Optional[str] = None
    package_map_url: Optional[str] = None
    notes: Optional[str] = None


class PackageOut(PackageBase, ORMModel):
    id: str
    project_id: str
    project_job_code: Optional[str] = None
    project_name: Optional[str] = None
    status: PackageStatus
    approved_at: Optional[datetime] = None
    source_revision: int
    created_at: datetime
    updated_at: datetime
    spool_count: int = 0
    spools_complete: int = 0
    spools_in_progress: int = 0
    spools_rejected: int = 0
    percent_complete: float = 0.0


# ---- spools
class SpoolItemOut(ORMModel):
    id: str
    spool_id: str
    revit_element_id: Optional[str] = None
    revit_unique_id: Optional[str] = None
    item_number: Optional[str] = None
    category: Optional[str] = None
    family: Optional[str] = None
    type_name: Optional[str] = None
    description: Optional[str] = None
    size: Optional[str] = None
    length_in: Optional[float] = None
    cut_length_in: Optional[float] = None
    material: Optional[str] = None
    specification: Optional[str] = None
    service: Optional[str] = None
    insulation: Optional[str] = None
    weight_lb: Optional[float] = None
    quantity: float = 1
    is_cut_item: bool = False
    attrs: Dict[str, Any] = {}


class StageEventOut(ORMModel):
    id: str
    spool_id: str
    stage_id: Optional[str] = None
    stage_name: Optional[str] = None
    action: StageEventAction
    user_id: Optional[str] = None
    user_name: Optional[str] = None
    notes: Optional[str] = None
    duration_minutes: Optional[float] = None
    data: Dict[str, Any] = {}
    occurred_at: datetime


class CutOut(ORMModel):
    id: str
    spool_id: str
    spool_name: Optional[str] = None
    package_name: Optional[str] = None
    item_id: Optional[str] = None
    cut_number: int
    size: Optional[str] = None
    cut_length_in: Optional[float] = None
    material: Optional[str] = None
    end_prep_1: Optional[str] = None
    end_prep_2: Optional[str] = None
    heat_number: Optional[str] = None
    machine: Optional[str] = None
    is_complete: bool
    cut_by_id: Optional[str] = None
    cut_at: Optional[datetime] = None


class CutUpdate(BaseModel):
    is_complete: Optional[bool] = None
    heat_number: Optional[str] = None
    machine: Optional[str] = None
    cut_length_in: Optional[float] = None
    end_prep_1: Optional[str] = None
    end_prep_2: Optional[str] = None


class JointBase(BaseModel):
    joint_number: str
    joint_type: JointType = JointType.other
    size: Optional[str] = None
    weld_procedure: Optional[str] = None
    notes: Optional[str] = None
    revit_element_ids: List[str] = []


class JointCreate(JointBase):
    pass


class JointUpdate(BaseModel):
    joint_type: Optional[JointType] = None
    size: Optional[str] = None
    status: Optional[JointStatus] = None
    fitter_id: Optional[str] = None
    welder_id: Optional[str] = None
    weld_procedure: Optional[str] = None
    notes: Optional[str] = None


class JointOut(JointBase, ORMModel):
    id: str
    spool_id: str
    status: JointStatus
    fitter_id: Optional[str] = None
    welder_id: Optional[str] = None
    welder_name: Optional[str] = None
    completed_at: Optional[datetime] = None
    inspected_by_id: Optional[str] = None
    inspected_at: Optional[datetime] = None


class QCInspectionCreate(BaseModel):
    result: QCResult
    checklist: List[Dict[str, Any]] = []
    defects: Optional[str] = None
    rework_stage_id: Optional[str] = None
    photos: List[str] = []


class QCInspectionOut(ORMModel):
    id: str
    spool_id: str
    stage_id: Optional[str] = None
    inspector_id: Optional[str] = None
    inspector_name: Optional[str] = None
    result: QCResult
    checklist: List[Dict[str, Any]] = []
    defects: Optional[str] = None
    rework_stage_id: Optional[str] = None
    photos: List[str] = []
    inspected_at: datetime


class SpoolSummary(ORMModel):
    id: str
    package_id: str
    package_name: Optional[str] = None
    project_id: Optional[str] = None
    project_job_code: Optional[str] = None
    name: str
    description: Optional[str] = None
    service: Optional[str] = None
    system: Optional[str] = None
    level: Optional[str] = None
    material_type_id: Optional[str] = None
    material_type_code: Optional[str] = None
    workflow_id: Optional[str] = None
    workflow_name: Optional[str] = None
    current_stage_id: Optional[str] = None
    current_stage_name: Optional[str] = None
    current_stage_kind: Optional[str] = None
    status: SpoolStatus
    priority: Priority
    due_date: Optional[date] = None
    assigned_to_id: Optional[str] = None
    assigned_to_name: Optional[str] = None
    drawing_url: Optional[str] = None
    drawing_revision: int
    total_length_in: Optional[float] = None
    weight_lb: Optional[float] = None
    joint_count: int
    item_count: int
    estimated_hours: Optional[float] = None
    actual_hours: float
    percent_complete: float = 0.0
    updated_at: datetime


class SpoolDetail(SpoolSummary):
    revit_view_name: Optional[str] = None
    revit_sheet_number: Optional[str] = None
    attrs: Dict[str, Any] = {}
    stages: List[StageOut] = []
    items: List[SpoolItemOut] = []
    events: List[StageEventOut] = []
    cuts: List[CutOut] = []
    joints: List[JointOut] = []
    inspections: List[QCInspectionOut] = []


class SpoolUpdate(BaseModel):
    description: Optional[str] = None
    priority: Optional[Priority] = None
    due_date: Optional[date] = None
    assigned_to_id: Optional[str] = None
    material_type_id: Optional[str] = None
    workflow_id: Optional[str] = None
    estimated_hours: Optional[float] = None
    drawing_url: Optional[str] = None


class StageActionRequest(BaseModel):
    """Body for POST /spools/{id}/action."""

    action: StageEventAction
    notes: Optional[str] = None
    stage_id: Optional[str] = None       # for reject: stage to send the spool back to
    data: Dict[str, Any] = {}
    duration_minutes: Optional[float] = None


class BulkStageActionRequest(StageActionRequest):
    spool_ids: List[str]


# ---- shipments
class ShipmentBase(BaseModel):
    shipment_number: str
    requested_date: Optional[date] = None
    ship_date: Optional[date] = None
    carrier: Optional[str] = None
    truck: Optional[str] = None
    destination: Optional[str] = None
    bol_number: Optional[str] = None
    notes: Optional[str] = None


class ShipmentCreate(ShipmentBase):
    project_id: str
    spool_ids: List[str] = []


class ShipmentUpdate(BaseModel):
    status: Optional[ShipmentStatus] = None
    requested_date: Optional[date] = None
    ship_date: Optional[date] = None
    carrier: Optional[str] = None
    truck: Optional[str] = None
    destination: Optional[str] = None
    bol_number: Optional[str] = None
    received_by: Optional[str] = None
    notes: Optional[str] = None
    add_spool_ids: List[str] = []
    remove_spool_ids: List[str] = []


class ShipmentOut(ShipmentBase, ORMModel):
    id: str
    project_id: str
    status: ShipmentStatus
    received_at: Optional[datetime] = None
    spool_count: int = 0
    spools: List[SpoolSummary] = []


# ---- dashboard
class StageCount(BaseModel):
    stage_name: str
    kind: str
    count: int


class DashboardSummary(BaseModel):
    projects_active: int
    packages_pending_approval: int
    packages_in_progress: int
    spools_total: int
    spools_not_started: int
    spools_in_progress: int
    spools_complete: int
    spools_rejected: int
    spools_on_hold: int
    spools_shipped: int
    spools_due_this_week: int
    spools_overdue: int
    hours_estimated: float
    hours_actual: float
    by_stage: List[StageCount]
    by_material: List[Dict[str, Any]]
    recent_events: List[StageEventOut]
