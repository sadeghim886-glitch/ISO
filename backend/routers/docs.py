"""Clause 7: documented information and competence."""
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

import logic
from common import APPROVE, READ, WRITE, audit, to_dict
from deps import Ctx, ctx
from models import Competence, Document, DocumentVersion, TrainingRecord

router = APIRouter(tags=["documents"])


class DocIn(BaseModel):
    code: str = Field(min_length=1)
    title: str = Field(min_length=1)
    doc_type: Optional[str] = None            # policy | procedure | record | form
    iso_clause: Optional[str] = None
    owner_id: Optional[UUID] = None
    review_cycle_months: int = Field(default=12, ge=1, le=120)


@router.post("/documents", status_code=201)
def create_document(body: DocIn, c: Ctx = Depends(ctx(*WRITE))):
    if c.db.scalar(select(Document.id).where(Document.code == body.code)):
        raise HTTPException(409, f"document code '{body.code}' already exists")
    d = Document(organization_id=c.org, **body.model_dump())
    c.db.add(d)
    c.db.flush()
    audit(c, "document.create", "document", d.id, after={"code": d.code})
    c.db.commit()
    return {"id": d.id}


class VersionIn(BaseModel):
    storage_key: str = Field(min_length=1)       # object key in MinIO/S3 (the file is uploaded by the client)
    checksum: Optional[str] = None                # sha256 of the file
    change_note: Optional[str] = None


@router.post("/documents/{did}/versions", status_code=201)
def add_version(did: UUID, body: VersionIn, c: Ctx = Depends(ctx(*WRITE))):
    if c.db.get(Document, did) is None:
        raise HTTPException(404, "document not found")
    n = (c.db.scalar(select(func.max(DocumentVersion.version)).where(DocumentVersion.document_id == did)) or 0) + 1
    v = DocumentVersion(document_id=did, version=n, state="draft", **body.model_dump())
    c.db.add(v)
    c.db.flush()
    audit(c, "document.version", "document_version", v.id, after={"version": n})
    c.db.commit()
    return {"id": v.id, "version": n}


@router.post("/document-versions/{vid}/approve")
def approve_version(vid: UUID, c: Ctx = Depends(ctx(*APPROVE))):
    v = c.db.get(DocumentVersion, vid)
    if v is None:
        raise HTTPException(404, "version not found")
    if v.state not in ("draft", "in_review"):
        raise HTTPException(409, f"version is '{v.state}'")
    c.db.execute(update(DocumentVersion).where(DocumentVersion.document_id == v.document_id,
                                               DocumentVersion.state == "approved").values(state="superseded"))
    v.state, v.approved_by, v.approved_at = "approved", c.uid, datetime.now(timezone.utc)
    audit(c, "document.approve", "document_version", v.id)
    c.db.commit()
    return {"id": v.id, "state": v.state}


def _doc_rows(c: Ctx) -> list:
    out = []
    for d in c.db.scalars(select(Document).order_by(Document.code)):
        cur = c.db.scalar(select(DocumentVersion).where(DocumentVersion.document_id == d.id, DocumentVersion.state == "approved"))
        nxt = logic.next_review(cur.approved_at, d.review_cycle_months) if cur else None
        pending = c.db.scalar(select(DocumentVersion.id).where(DocumentVersion.document_id == d.id,
                                                               DocumentVersion.state.in_(("draft", "in_review")))
                              .order_by(DocumentVersion.version.desc()).limit(1))
        out.append({**to_dict(d, "id", "code", "title", "doc_type", "iso_clause", "review_cycle_months"),
                    "current_version": cur.version if cur else None, "pending_version_id": pending, "approved_at": cur.approved_at if cur else None,
                    "next_review": nxt, "overdue": bool(nxt and nxt < date.today())})
    return out


@router.get("/documents")
def list_documents(c: Ctx = Depends(ctx(*READ))):
    return _doc_rows(c)


@router.get("/documents/review-due")
def review_due(days: int = Query(30, ge=0, le=365), c: Ctx = Depends(ctx(*READ))):
    limit = date.today() + timedelta(days=days)
    return [d for d in _doc_rows(c) if d["next_review"] and d["next_review"] <= limit]


# ---------- Competence & training ----------
class CompIn(BaseModel):
    role_title: str = Field(min_length=1)
    required_skills: dict = {}


@router.post("/competences", status_code=201)
def create_competence(body: CompIn, c: Ctx = Depends(ctx(*APPROVE))):
    x = Competence(organization_id=c.org, **body.model_dump())
    c.db.add(x)
    c.db.flush()
    c.db.commit()
    return {"id": x.id}


class TrainIn(BaseModel):
    user_id: UUID
    competence_id: Optional[UUID] = None
    title: str = Field(min_length=1)
    provider: Optional[str] = None
    held_on: Optional[date] = None
    valid_until: Optional[date] = None
    effective: Optional[bool] = None            # outcome of the effectiveness evaluation (7.2)


@router.post("/training-records", status_code=201)
def add_training(body: TrainIn, c: Ctx = Depends(ctx(*WRITE))):
    x = TrainingRecord(organization_id=c.org, **body.model_dump())
    c.db.add(x)
    c.db.flush()
    audit(c, "training.create", "training_record", x.id)
    c.db.commit()
    return {"id": x.id}


@router.get("/training-records/expiring")
def expiring(days: int = Query(60, ge=0, le=730), c: Ctx = Depends(ctx(*READ))):
    limit = date.today() + timedelta(days=days)
    rows = c.db.scalars(select(TrainingRecord).where(TrainingRecord.valid_until.is_not(None), TrainingRecord.valid_until <= limit)
                        .order_by(TrainingRecord.valid_until))
    return [to_dict(r, "id", "user_id", "title", "valid_until", "effective") for r in rows]
