from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..models import User
from ..schemas.ingest import IngestResult, RevitIngestPayload
from ..services.ingest import ingest_revit
from .deps import get_ingest_user

router = APIRouter()


@router.post("/ingest/revit", response_model=IngestResult)
def push_from_revit(payload: RevitIngestPayload, db: Session = Depends(get_db),
                    user: Optional[User] = Depends(get_ingest_user)):
    """Receive spool data pushed from Revit (pyRevit route, MCP tool, or a
    future add-in).  Idempotent on job code / package name / spool name."""
    return ingest_revit(db, payload, user)


@router.post("/ingest/revit/validate")
def validate_payload(payload: RevitIngestPayload, _: Optional[User] = Depends(get_ingest_user)):
    """Dry run: returns counts and the material/workflow each spool would get."""
    return {
        "project": payload.project.job_code,
        "packages": [{"name": p.name, "spools": len(p.spools),
                      "items": sum(len(s.items) for s in p.spools)} for p in payload.packages],
    }
