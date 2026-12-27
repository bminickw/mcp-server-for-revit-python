from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, timezone
from typing import List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.database import Base


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- enums


class UserRole(str, enum.Enum):
    admin = "admin"          # full control, settings, users
    office = "office"        # BIM / PM: projects, packages, approvals
    shop = "shop"            # shop floor: start/complete stages, cuts, joints
    qc = "qc"                # inspectors: QC sign-off, rejections
    field = "field"          # receive shipments, mark installed
    viewer = "viewer"        # read-only (customer / GC visibility later)


class ProjectStatus(str, enum.Enum):
    active = "active"
    on_hold = "on_hold"
    complete = "complete"
    archived = "archived"


class Priority(str, enum.Enum):
    low = "low"
    normal = "normal"
    high = "high"
    rush = "rush"
    hold = "hold"


class PackageStatus(str, enum.Enum):
    pending_approval = "pending_approval"   # pushed from Revit, awaiting shop acceptance
    approved = "approved"                   # released to the shop
    in_progress = "in_progress"
    complete = "complete"                   # all spools through final stage
    shipped = "shipped"
    cancelled = "cancelled"


class SpoolStatus(str, enum.Enum):
    not_started = "not_started"
    in_progress = "in_progress"
    on_hold = "on_hold"
    rejected = "rejected"        # failed QC, sent back to a previous stage
    complete = "complete"        # finished all stages
    shipped = "shipped"
    received = "received"        # field has received it
    installed = "installed"


class StageKind(str, enum.Enum):
    """Generic category of a workflow stage.  Drives which UI the shop sees
    (cut list vs joint log vs QC checklist) and which metrics roll up."""

    approval = "approval"
    material = "material"     # material pull / staging
    cut = "cut"
    prep = "prep"             # bevel, groove, thread, deburr
    assemble = "assemble"     # fit-up, press, solder, solvent weld, no-hub
    weld = "weld"
    qc = "qc"
    finish = "finish"         # paint, coat, insulate, label
    ship = "ship"
    field = "field"           # received / installed


class StageEventAction(str, enum.Enum):
    start = "start"
    complete = "complete"
    reject = "reject"
    hold = "hold"
    release = "release"
    skip = "skip"
    note = "note"


class JointType(str, enum.Enum):
    butt_weld = "butt_weld"
    socket_weld = "socket_weld"
    fillet_weld = "fillet_weld"
    press = "press"
    solder = "solder"
    braze = "braze"
    groove = "groove"
    thread = "thread"
    flange = "flange"
    solvent = "solvent"
    no_hub = "no_hub"
    fusion = "fusion"
    other = "other"


class JointStatus(str, enum.Enum):
    pending = "pending"
    complete = "complete"
    inspected = "inspected"
    rejected = "rejected"


class QCResult(str, enum.Enum):
    pass_ = "pass"
    fail = "fail"
    conditional = "conditional"


class ShipmentStatus(str, enum.Enum):
    requested = "requested"
    loading = "loading"
    shipped = "shipped"
    received = "received"


# --------------------------------------------------------------------------- mixins


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


# --------------------------------------------------------------------------- users


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.shop)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    badge_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# --------------------------------------------------------------------------- reference data


class MaterialType(TimestampMixin, Base):
    """A fabrication material family (e.g. copper press, carbon steel weld).

    Revit data is matched to a material type through `match_keywords`
    (substring match against the mapped `material` / `service` fields),
    and the material type decides the default workflow."""

    __tablename__ = "material_types"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    default_joint_type: Mapped[JointType] = mapped_column(Enum(JointType), default=JointType.other)
    match_keywords: Mapped[list] = mapped_column(JSON, default=list)
    color: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=100)


class WorkflowTemplate(TimestampMixin, Base):
    __tablename__ = "workflow_templates"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    stages: Mapped[List["WorkflowStage"]] = relationship(
        back_populates="workflow", order_by="WorkflowStage.sequence",
        cascade="all, delete-orphan"
    )
    rules: Mapped[List["WorkflowRule"]] = relationship(back_populates="workflow")


class WorkflowStage(TimestampMixin, Base):
    __tablename__ = "workflow_stages"
    __table_args__ = (UniqueConstraint("workflow_id", "sequence"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflow_templates.id", ondelete="CASCADE"))
    sequence: Mapped[int] = mapped_column(Integer)
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(128))
    kind: Mapped[StageKind] = mapped_column(Enum(StageKind))
    station: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)  # physical work cell
    requires_qc_signoff: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_photo: Mapped[bool] = mapped_column(Boolean, default=False)
    allowed_roles: Mapped[list] = mapped_column(JSON, default=list)   # empty = any shop/office/admin
    estimated_minutes_per_unit: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)   # joint, cut, lf, spool
    checklist: Mapped[list] = mapped_column(JSON, default=list)  # QC checklist items

    workflow: Mapped["WorkflowTemplate"] = relationship(back_populates="stages")


class WorkflowRule(TimestampMixin, Base):
    """material type (+ optional project) -> workflow.  Project-specific rules
    win over global ones."""

    __tablename__ = "workflow_rules"
    __table_args__ = (UniqueConstraint("material_type_id", "project_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    material_type_id: Mapped[str] = mapped_column(ForeignKey("material_types.id", ondelete="CASCADE"))
    project_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    workflow_id: Mapped[str] = mapped_column(ForeignKey("workflow_templates.id", ondelete="CASCADE"))

    material_type: Mapped["MaterialType"] = relationship()
    workflow: Mapped["WorkflowTemplate"] = relationship(back_populates="rules")


class ParameterMapping(TimestampMixin, Base):
    """Maps a Revit parameter to a Spatial BIM Fabrication field.

    `target_field` is a dotted path: `spool.name`, `item.size`, `item.length_in`,
    `item.attrs.<anything>`.  `category_filter` narrows the mapping to a Revit
    category (e.g. "MEP Fabrication Pipework", "Pipes").  `source_params` is
    tried in order; the first parameter that exists and has a value wins."""

    __tablename__ = "parameter_mappings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    target_field: Mapped[str] = mapped_column(String(128), index=True)
    label: Mapped[str] = mapped_column(String(128))
    source_params: Mapped[list] = mapped_column(JSON, default=list)
    category_filter: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    transform: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)  # feet_to_inches, upper, trim
    is_required: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=100)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


# --------------------------------------------------------------------------- production


class Project(TimestampMixin, Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    job_code: Mapped[str] = mapped_column(String(64), unique=True, index=True)  # e.g. CLT103
    job_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)  # e.g. 25-1944D
    name: Mapped[str] = mapped_column(String(255))
    customer: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    location: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    status: Mapped[ProjectStatus] = mapped_column(Enum(ProjectStatus), default=ProjectStatus.active)
    revit_file: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    shop: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    packages: Mapped[List["Package"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Package(TimestampMixin, Base):
    """A release of spools to the shop.  Named after the Revit sheet number
    (e.g. L-01_DW-S-01-B-02), exactly like the MSuite package."""

    __tablename__ = "packages"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128), index=True)
    sheet_number: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    sheet_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    level: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    area: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)   # sector / zone
    system: Mapped[Optional[str]] = mapped_column(String(64), nullable=True) # DW, HHW, CHW, SAN ...
    status: Mapped[PackageStatus] = mapped_column(Enum(PackageStatus), default=PackageStatus.pending_approval)
    priority: Mapped[Priority] = mapped_column(Enum(Priority), default=Priority.normal)
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    need_by_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    workflow_id: Mapped[Optional[str]] = mapped_column(ForeignKey("workflow_templates.id"), nullable=True)
    package_map_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    source_revision: Mapped[int] = mapped_column(Integer, default=1)  # bumped on each Revit push
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship(back_populates="packages")
    workflow: Mapped[Optional["WorkflowTemplate"]] = relationship()
    spools: Mapped[List["Spool"]] = relationship(back_populates="package", cascade="all, delete-orphan")


class Spool(TimestampMixin, Base):
    __tablename__ = "spools"
    __table_args__ = (UniqueConstraint("package_id", "name"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    package_id: Mapped[str] = mapped_column(ForeignKey("packages.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128), index=True)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    service: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)      # DCW, DHW, DHWC
    system: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    level: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    material_type_id: Mapped[Optional[str]] = mapped_column(ForeignKey("material_types.id"), nullable=True)
    workflow_id: Mapped[Optional[str]] = mapped_column(ForeignKey("workflow_templates.id"), nullable=True)
    current_stage_id: Mapped[Optional[str]] = mapped_column(ForeignKey("workflow_stages.id"), nullable=True)
    status: Mapped[SpoolStatus] = mapped_column(Enum(SpoolStatus), default=SpoolStatus.not_started)
    priority: Mapped[Priority] = mapped_column(Enum(Priority), default=Priority.normal)
    due_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    assigned_to_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    revit_view_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    revit_sheet_number: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    drawing_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    drawing_revision: Mapped[int] = mapped_column(Integer, default=1)
    total_length_in: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    weight_lb: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    joint_count: Mapped[int] = mapped_column(Integer, default=0)
    item_count: Mapped[int] = mapped_column(Integer, default=0)
    estimated_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    actual_hours: Mapped[float] = mapped_column(Float, default=0.0)
    attrs: Mapped[dict] = mapped_column(JSON, default=dict)   # any extra mapped parameters
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    package: Mapped["Package"] = relationship(back_populates="spools")
    material_type: Mapped[Optional["MaterialType"]] = relationship()
    workflow: Mapped[Optional["WorkflowTemplate"]] = relationship()
    current_stage: Mapped[Optional["WorkflowStage"]] = relationship()
    assigned_to: Mapped[Optional["User"]] = relationship()
    items: Mapped[List["SpoolItem"]] = relationship(back_populates="spool", cascade="all, delete-orphan")
    events: Mapped[List["StageEvent"]] = relationship(
        back_populates="spool", cascade="all, delete-orphan", order_by="StageEvent.created_at"
    )
    cuts: Mapped[List["Cut"]] = relationship(back_populates="spool", cascade="all, delete-orphan")
    joints: Mapped[List["Joint"]] = relationship(back_populates="spool", cascade="all, delete-orphan")
    inspections: Mapped[List["QCInspection"]] = relationship(back_populates="spool", cascade="all, delete-orphan")


class SpoolItem(TimestampMixin, Base):
    """One Revit element on a spool (pipe, fitting, valve, hanger...)."""

    __tablename__ = "spool_items"
    __table_args__ = (UniqueConstraint("spool_id", "revit_unique_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    spool_id: Mapped[str] = mapped_column(ForeignKey("spools.id", ondelete="CASCADE"), index=True)
    revit_element_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    revit_unique_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    item_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)   # tag on drawing
    category: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    family: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    type_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)   # product entry
    size: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    length_in: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    cut_length_in: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    material: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    specification: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    service: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    insulation: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    weight_lb: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    quantity: Mapped[float] = mapped_column(Float, default=1.0)
    is_cut_item: Mapped[bool] = mapped_column(Boolean, default=False)   # straight pipe that needs cutting
    attrs: Mapped[dict] = mapped_column(JSON, default=dict)

    spool: Mapped["Spool"] = relationship(back_populates="items")
    cuts: Mapped[List["Cut"]] = relationship(back_populates="item", cascade="all, delete-orphan")


class StageEvent(TimestampMixin, Base):
    """Every action taken on a spool at a stage.  This is the traveler."""

    __tablename__ = "stage_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    spool_id: Mapped[str] = mapped_column(ForeignKey("spools.id", ondelete="CASCADE"), index=True)
    stage_id: Mapped[Optional[str]] = mapped_column(ForeignKey("workflow_stages.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[StageEventAction] = mapped_column(Enum(StageEventAction))
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    duration_minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)   # photos, checklist results, reject reason
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    spool: Mapped["Spool"] = relationship(back_populates="events")
    stage: Mapped[Optional["WorkflowStage"]] = relationship()
    user: Mapped[Optional["User"]] = relationship()


class Cut(TimestampMixin, Base):
    __tablename__ = "cuts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    spool_id: Mapped[str] = mapped_column(ForeignKey("spools.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[Optional[str]] = mapped_column(ForeignKey("spool_items.id", ondelete="SET NULL"), nullable=True)
    cut_number: Mapped[int] = mapped_column(Integer, default=1)
    size: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    cut_length_in: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    material: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    end_prep_1: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)   # BE, PE, GRV, THD
    end_prep_2: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    heat_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    machine: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    is_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    cut_by_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    cut_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    spool: Mapped["Spool"] = relationship(back_populates="cuts")
    item: Mapped[Optional["SpoolItem"]] = relationship(back_populates="cuts")
    cut_by: Mapped[Optional["User"]] = relationship()

    @property
    def spool_name(self) -> str:
        return self.spool.name

    @property
    def package_name(self) -> str:
        return self.spool.package.name


class Joint(TimestampMixin, Base):
    """A connection on the spool: weld, press, solder, groove... The joint
    log is what QC signs and what the weld/welder continuity report reads."""

    __tablename__ = "joints"
    __table_args__ = (UniqueConstraint("spool_id", "joint_number"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    spool_id: Mapped[str] = mapped_column(ForeignKey("spools.id", ondelete="CASCADE"), index=True)
    joint_number: Mapped[str] = mapped_column(String(32))
    joint_type: Mapped[JointType] = mapped_column(Enum(JointType), default=JointType.other)
    size: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[JointStatus] = mapped_column(Enum(JointStatus), default=JointStatus.pending)
    fitter_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    welder_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    weld_procedure: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)   # WPS
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    inspected_by_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    inspected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    revit_element_ids: Mapped[list] = mapped_column(JSON, default=list)

    spool: Mapped["Spool"] = relationship(back_populates="joints")
    fitter: Mapped[Optional["User"]] = relationship(foreign_keys=[fitter_id])
    welder: Mapped[Optional["User"]] = relationship(foreign_keys=[welder_id])
    inspected_by: Mapped[Optional["User"]] = relationship(foreign_keys=[inspected_by_id])


class QCInspection(TimestampMixin, Base):
    __tablename__ = "qc_inspections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    spool_id: Mapped[str] = mapped_column(ForeignKey("spools.id", ondelete="CASCADE"), index=True)
    stage_id: Mapped[Optional[str]] = mapped_column(ForeignKey("workflow_stages.id", ondelete="SET NULL"), nullable=True)
    inspector_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    result: Mapped[QCResult] = mapped_column(Enum(QCResult))
    checklist: Mapped[list] = mapped_column(JSON, default=list)   # [{item, ok, note}]
    defects: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    rework_stage_id: Mapped[Optional[str]] = mapped_column(ForeignKey("workflow_stages.id", ondelete="SET NULL"), nullable=True)
    photos: Mapped[list] = mapped_column(JSON, default=list)
    inspected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    spool: Mapped["Spool"] = relationship(back_populates="inspections")
    stage: Mapped[Optional["WorkflowStage"]] = relationship(foreign_keys=[stage_id])
    rework_stage: Mapped[Optional["WorkflowStage"]] = relationship(foreign_keys=[rework_stage_id])
    inspector: Mapped[Optional["User"]] = relationship()


class TimeEntry(TimestampMixin, Base):
    """Labor against a spool/stage.  Started by 'start', closed by 'complete'
    (or by an admin).  Rolls up to Spool.actual_hours."""

    __tablename__ = "time_entries"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    spool_id: Mapped[str] = mapped_column(ForeignKey("spools.id", ondelete="CASCADE"), index=True)
    stage_id: Mapped[Optional[str]] = mapped_column(ForeignKey("workflow_stages.id", ondelete="SET NULL"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    minutes: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    cost_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    user: Mapped["User"] = relationship()
    spool: Mapped["Spool"] = relationship()
    stage: Mapped[Optional["WorkflowStage"]] = relationship()


class Shipment(TimestampMixin, Base):
    __tablename__ = "shipments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    shipment_number: Mapped[str] = mapped_column(String(64))
    status: Mapped[ShipmentStatus] = mapped_column(Enum(ShipmentStatus), default=ShipmentStatus.requested)
    requested_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    ship_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    carrier: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    truck: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    destination: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    bol_number: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    received_by: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship()
    spools: Mapped[List["ShipmentSpool"]] = relationship(back_populates="shipment", cascade="all, delete-orphan")


class ShipmentSpool(Base):
    __tablename__ = "shipment_spools"
    __table_args__ = (UniqueConstraint("shipment_id", "spool_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    shipment_id: Mapped[str] = mapped_column(ForeignKey("shipments.id", ondelete="CASCADE"))
    spool_id: Mapped[str] = mapped_column(ForeignKey("spools.id", ondelete="CASCADE"))
    loaded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    shipment: Mapped["Shipment"] = relationship(back_populates="spools")
    spool: Mapped["Spool"] = relationship()


class ActivityLog(Base):
    """Lightweight audit trail for anything that is not a stage event."""

    __tablename__ = "activity_log"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"), nullable=True)
    entity_type: Mapped[str] = mapped_column(String(32), index=True)
    entity_id: Mapped[str] = mapped_column(String(32), index=True)
    action: Mapped[str] = mapped_column(String(64))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
