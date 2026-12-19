"""SQLAlchemy models for Spatial BIM Fabrication.

Object model (mirrors the MSuite FAB vocabulary the team already uses):

    Project (job)  ->  Package (sheet / release)  ->  Spool (drawing)  ->  SpoolItem (part / BOM line)

A Spool moves through the Stages of a WorkflowTemplate.  Which template a
spool gets is resolved from its material type (and optionally the project)
via WorkflowRule.  Every move is recorded as a StageEvent; cuts, joints
(welds / press / solder), QC inspections, time entries and shipments hang
off the spool so the whole fabrication history is traceable.
"""

from .entities import (  # noqa: F401
    ActivityLog,
    Cut,
    Joint,
    JointStatus,
    JointType,
    MaterialType,
    Package,
    PackageStatus,
    ParameterMapping,
    Priority,
    Project,
    ProjectStatus,
    QCInspection,
    QCResult,
    Shipment,
    ShipmentSpool,
    ShipmentStatus,
    Spool,
    SpoolItem,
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
