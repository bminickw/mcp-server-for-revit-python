"""Payload the Revit side (pyRevit route / MCP tool / BIMPro-style add-in)
POSTs to /api/v1/ingest/revit.

Everything is keyed by *names* so it is idempotent: pushing the same
sheet twice updates in place and bumps the package revision."""

from datetime import date
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class IngestSource(BaseModel):
    app: str = "revit"
    app_version: Optional[str] = None
    file_name: Optional[str] = None
    pushed_by: Optional[str] = None
    pushed_at: Optional[str] = None


class IngestProject(BaseModel):
    job_code: str
    job_number: Optional[str] = None
    name: Optional[str] = None
    customer: Optional[str] = None


class IngestItem(BaseModel):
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
    quantity: float = 1.0
    is_cut_item: Optional[bool] = None
    joint_count: Optional[int] = None
    attrs: Dict[str, Any] = Field(default_factory=dict)


class IngestSpool(BaseModel):
    name: str
    description: Optional[str] = None
    service: Optional[str] = None
    system: Optional[str] = None
    level: Optional[str] = None
    material_type_code: Optional[str] = None   # explicit; else resolved from keywords
    material_hint: Optional[str] = None        # free text used for keyword matching
    revit_view_name: Optional[str] = None
    revit_sheet_number: Optional[str] = None
    drawing_url: Optional[str] = None
    priority: Optional[str] = None
    due_date: Optional[date] = None
    estimated_hours: Optional[float] = None
    joint_count: Optional[int] = None          # explicit count from Revit connectors
    attrs: Dict[str, Any] = Field(default_factory=dict)
    items: List[IngestItem] = Field(default_factory=list)


class IngestPackage(BaseModel):
    name: str
    sheet_number: Optional[str] = None
    sheet_name: Optional[str] = None
    level: Optional[str] = None
    area: Optional[str] = None
    system: Optional[str] = None
    due_date: Optional[date] = None
    workflow_name: Optional[str] = None
    package_map_url: Optional[str] = None
    spools: List[IngestSpool] = Field(default_factory=list)


class RevitIngestPayload(BaseModel):
    source: IngestSource = Field(default_factory=IngestSource)
    project: IngestProject
    packages: List[IngestPackage]
    replace_items: bool = True   # drop items no longer present in the push


class IngestSpoolResult(BaseModel):
    name: str
    spool_id: str
    created: bool
    material_type: Optional[str] = None
    workflow: Optional[str] = None
    item_count: int


class IngestPackageResult(BaseModel):
    name: str
    package_id: str
    created: bool
    revision: int
    spools: List[IngestSpoolResult]


class IngestResult(BaseModel):
    project_id: str
    project_created: bool
    packages: List[IngestPackageResult]
    warnings: List[str] = []
