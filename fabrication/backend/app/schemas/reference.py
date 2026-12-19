from typing import List, Optional

from pydantic import BaseModel

from ..models import JointType, StageKind
from .common import ORMModel


# ---- material types
class MaterialTypeBase(BaseModel):
    code: str
    name: str
    description: Optional[str] = None
    default_joint_type: JointType = JointType.other
    match_keywords: List[str] = []
    color: Optional[str] = None
    is_active: bool = True
    sort_order: int = 100


class MaterialTypeCreate(MaterialTypeBase):
    pass


class MaterialTypeUpdate(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    default_joint_type: Optional[JointType] = None
    match_keywords: Optional[List[str]] = None
    color: Optional[str] = None
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None


class MaterialTypeOut(MaterialTypeBase, ORMModel):
    id: str


# ---- workflows
class StageBase(BaseModel):
    sequence: int
    code: str
    name: str
    kind: StageKind
    station: Optional[str] = None
    requires_qc_signoff: bool = False
    requires_photo: bool = False
    allowed_roles: List[str] = []
    estimated_minutes_per_unit: Optional[float] = None
    unit: Optional[str] = None
    checklist: List[str] = []


class StageOut(StageBase, ORMModel):
    id: str
    workflow_id: str


class WorkflowBase(BaseModel):
    name: str
    description: Optional[str] = None
    is_default: bool = False
    is_active: bool = True


class WorkflowCreate(WorkflowBase):
    stages: List[StageBase]


class WorkflowUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    is_default: Optional[bool] = None
    is_active: Optional[bool] = None
    stages: Optional[List[StageBase]] = None   # full replacement when provided


class WorkflowOut(WorkflowBase, ORMModel):
    id: str
    stages: List[StageOut] = []


class WorkflowRuleBase(BaseModel):
    material_type_id: str
    project_id: Optional[str] = None
    workflow_id: str


class WorkflowRuleOut(WorkflowRuleBase, ORMModel):
    id: str
    material_type_code: Optional[str] = None
    workflow_name: Optional[str] = None


# ---- parameter mappings
class ParameterMappingBase(BaseModel):
    target_field: str
    label: str
    source_params: List[str] = []
    category_filter: Optional[str] = None
    transform: Optional[str] = None
    is_required: bool = False
    is_active: bool = True
    sort_order: int = 100
    notes: Optional[str] = None


class ParameterMappingCreate(ParameterMappingBase):
    pass


class ParameterMappingUpdate(BaseModel):
    target_field: Optional[str] = None
    label: Optional[str] = None
    source_params: Optional[List[str]] = None
    category_filter: Optional[str] = None
    transform: Optional[str] = None
    is_required: Optional[bool] = None
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None
    notes: Optional[str] = None


class ParameterMappingOut(ParameterMappingBase, ORMModel):
    id: str
