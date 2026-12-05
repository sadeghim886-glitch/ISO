"""Clauses 9-10: internal audits, nonconformities, CAPA, management review."""
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

import logic
from common import APPROVE, AUDITORS, READ, WRITE, audit, to_dict
from deps import Ctx, ctx
from models import Audit, AuditFinding, Capa, ManagementReview, Nonconformity, Target

router = APIRouter(tags=["quality"])
Severity = Literal["observation", "minor", "major"]


# ---------- Audits ----------
class AuditIn(BaseModel):
    title: str = Field(min_length=1)
    audit_type: Literal["internal", "external", "surveillance"] = "internal"
    scope: Optional[str] = None
    lead_auditor_id: Optional[UUID] = None
    planned_on: Optional[date] = None


@router.post("/audits", status_code=201)
def plan_audit(body: AuditIn, c: Ctx = Depends(ctx(*AUDITORS))):
    a = Audit(organization_id=c.org, state="planned", **body.model_dump())
    c.db.add(a)
    c.db.flush()
    audit(c, "audit.plan", "audit", a.id)
    c.db.commit()
    return {"id": a.id}


@router.get("/audits")
def list_audits(c: Ctx = Depends(ctx(*READ))):
    out = []
    for a in c.db.scalars(select(Audit).order_by(Audit.planned_on.desc().nulls_last())):
        counts = dict(c.db.execute(select(AuditFinding.severity, func.count()).where(AuditFinding.audit_id == a.id)
                                   .group_by(AuditFinding.severity)).all())
        out.append({**to_dict(a, "id", "title", "audit_type", "scope", "state", "planned_on", "held_on"),
                    "findings": {k: counts.get(k, 0) for k in ("observation", "minor", "major")}})
    return out


class FindingIn(BaseModel):
    iso_clause: Optional[str] = None
    description: str = Field(min_length=1)
    severity: Severity
    evidence: Optional[str] = None


@router.post("/audits/{aid}/findings", status_code=201)
def add_finding(aid: UUID, body: FindingIn, c: Ctx = Depends(ctx(*AUDITORS))):
    a = c.db.get(Audit, aid)
    if a is None:
        raise HTTPException(404, "audit not found")
    if a.state == "completed":
        raise HTTPException(409, "audit is completed")
    nc_id = None
    if body.severity in ("minor", "major"):                       # nonconformities are raised automatically
        nc = Nonconformity(organization_id=c.org, source=f"audit:{a.title}", severity=body.severity, state="open",
                           description=f"[{body.iso_clause or 'ISO 50001'}] {body.description}", owner_id=None)
        c.db.add(nc)
        c.db.flush()
        nc_id = nc.id
    f = AuditFinding(audit_id=aid, nonconformity_id=nc_id, **body.model_dump())
    c.db.add(f)
    c.db.flush()
    audit(c, "audit.finding", "audit_finding", f.id, after={"severity": body.severity, "nc": str(nc_id)})
    c.db.commit()
    return {"id": f.id, "nonconformity_id": nc_id}


@router.post("/audits/{aid}/complete")
def complete_audit(aid: UUID, held_on: Optional[date] = None, c: Ctx = Depends(ctx(*AUDITORS))):
    a = c.db.get(Audit, aid)
    if a is None:
        raise HTTPException(404, "audit not found")
    a.state, a.held_on = "completed", held_on or date.today()
    audit(c, "audit.complete", "audit", a.id)
    c.db.commit()
    return {"id": a.id, "state": a.state}


# ---------- Nonconformities ----------
class NcIn(BaseModel):
    description: str = Field(min_length=1)
    source: Optional[str] = None
    severity: Optional[Severity] = None
    owner_id: Optional[UUID] = None


@router.post("/nonconformities", status_code=201)
def create_nc(body: NcIn, c: Ctx = Depends(ctx(*WRITE, *AUDITORS))):
    nc = Nonconformity(organization_id=c.org, state="open", **body.model_dump())
    c.db.add(nc)
    c.db.flush()
    audit(c, "nc.create", "nonconformity", nc.id)
    c.db.commit()
    return {"id": nc.id}


def _capas(c: Ctx, nid) -> list:
    return list(c.db.scalars(select(Capa).where(Capa.nonconformity_id == nid)))


@router.get("/nonconformities")
def list_ncs(state: Optional[str] = None, c: Ctx = Depends(ctx(*READ))):
    q = select(Nonconformity).order_by(Nonconformity.detected_on.desc())
    if state:
        q = q.where(Nonconformity.state == state)
    out = []
    for n in c.db.scalars(q):
        cs = _capas(c, n.id)
        out.append({**to_dict(n, "id", "description", "source", "severity", "state", "detected_on", "root_cause", "owner_id"),
                    "capa": [to_dict(x, "id", "kind", "description", "due_date", "done_at", "effectiveness_checked", "effectiveness_note") for x in cs]})
    return out


class NcAdvance(BaseModel):
    to: Literal["analysis", "action", "verification", "closed"]
    root_cause: Optional[str] = None


@router.post("/nonconformities/{nid}/advance")
def advance_nc(nid: UUID, body: NcAdvance, c: Ctx = Depends(ctx(*WRITE, *APPROVE))):
    n = c.db.get(Nonconformity, nid)
    if n is None:
        raise HTTPException(404, "nonconformity not found")
    if body.root_cause:
        n.root_cause = body.root_cause
    caps = [{"kind": x.kind, "done": x.done_at is not None, "effective": x.effectiveness_checked} for x in _capas(c, nid)]
    err = logic.nc_transition_error(n.state, body.to, n.root_cause, caps)
    if err:
        raise HTTPException(409, err)
    if body.to == "closed" and not (set(APPROVE) & c.user.roles):
        raise HTTPException(403, "closing requires energy_manager or top_management")
    before, n.state = n.state, body.to
    audit(c, "nc.advance", "nonconformity", n.id, before={"state": before}, after={"state": n.state})
    c.db.commit()
    return {"id": n.id, "state": n.state}


class CapaIn(BaseModel):
    kind: Literal["correction", "corrective", "preventive"]
    description: str = Field(min_length=1)
    responsible_id: Optional[UUID] = None
    due_date: Optional[date] = None


@router.post("/nonconformities/{nid}/capa", status_code=201)
def add_capa(nid: UUID, body: CapaIn, c: Ctx = Depends(ctx(*WRITE))):
    n = c.db.get(Nonconformity, nid)
    if n is None:
        raise HTTPException(404, "nonconformity not found")
    if n.state == "closed":
        raise HTTPException(409, "nonconformity is closed")
    x = Capa(nonconformity_id=nid, **body.model_dump())
    c.db.add(x)
    c.db.flush()
    audit(c, "capa.create", "capa", x.id)
    c.db.commit()
    return {"id": x.id}


@router.post("/capa/{cid}/complete")
def complete_capa(cid: UUID, c: Ctx = Depends(ctx(*WRITE))):
    x = c.db.get(Capa, cid)
    if x is None:
        raise HTTPException(404, "CAPA not found")
    x.done_at = x.done_at or datetime.now(timezone.utc)
    audit(c, "capa.complete", "capa", x.id)
    c.db.commit()
    return {"id": x.id, "done_at": x.done_at}


class VerifyIn(BaseModel):
    effective: bool
    note: str = Field(min_length=3)


@router.post("/capa/{cid}/verify")
def verify_capa(cid: UUID, body: VerifyIn, c: Ctx = Depends(ctx(*AUDITORS, *APPROVE))):
    x = c.db.get(Capa, cid)
    if x is None:
        raise HTTPException(404, "CAPA not found")
    if x.done_at is None:
        raise HTTPException(409, "CAPA is not completed yet")
    x.effectiveness_checked, x.effectiveness_note = body.effective, body.note
    audit(c, "capa.verify", "capa", x.id, after={"effective": body.effective})
    c.db.commit()
    return {"id": x.id, "effectiveness_checked": x.effectiveness_checked}


# ---------- Management review (9.3) ----------
def _review_inputs(c: Ctx) -> dict:
    """Automatic inputs required by 9.3.2, assembled from live data."""
    since = date.today() - timedelta(days=365)
    nc = dict(c.db.execute(select(Nonconformity.state, func.count()).group_by(Nonconformity.state)).all())
    overdue = c.db.scalar(select(func.count()).select_from(Capa).where(Capa.done_at.is_(None), Capa.due_date < date.today()))
    findings = dict(c.db.execute(select(AuditFinding.severity, func.count()).join(Audit, Audit.id == AuditFinding.audit_id)
                                 .where(Audit.held_on >= since).group_by(AuditFinding.severity)).all())
    targets = list(c.db.scalars(select(Target)))
    met = 0
    for t in targets:
        if t.enpi_id:
            exp, sav = c.db.execute(text("SELECT coalesce(sum(expected),0), coalesce(sum(saving_kwh),0) FROM enpi_value WHERE enpi_id = :e"),
                                    {"e": t.enpi_id}).one()
            met += logic.target_progress(float(exp), float(sav), t.target_pct)["met"]
    return {"nonconformities_by_state": nc, "overdue_capa": overdue or 0, "audit_findings_12m": findings,
            "targets_total": len(targets), "targets_met": met,
            "approved_baselines": c.db.scalar(text("SELECT count(*) FROM baseline WHERE state = 'approved'")),
            "latest_energy_review": c.db.scalar(text("SELECT max(period_end) FROM energy_review WHERE state = 'approved'")),
            "generated_at": datetime.now(timezone.utc).isoformat()}


class ReviewIn(BaseModel):
    held_on: date
    attendees: list[UUID] = []
    outputs: dict = {}            # decisions: policy/targets changes, resources, actions
    minutes_doc_id: Optional[UUID] = None


@router.post("/management-reviews", status_code=201)
def create_mr(body: ReviewIn, c: Ctx = Depends(ctx(*APPROVE))):
    inputs = _review_inputs(c)
    for k, v in list(inputs.items()):
        if isinstance(v, date):
            inputs[k] = v.isoformat()
    m = ManagementReview(organization_id=c.org, held_on=body.held_on, attendees=body.attendees,
                         inputs=inputs, outputs=body.outputs, minutes_doc_id=body.minutes_doc_id)
    c.db.add(m)
    c.db.flush()
    audit(c, "management_review.create", "management_review", m.id)
    c.db.commit()
    return {"id": m.id, "inputs": inputs}


@router.get("/management-reviews")
def list_mr(c: Ctx = Depends(ctx(*READ))):
    return [to_dict(m, "id", "held_on", "attendees", "inputs", "outputs", "minutes_doc_id")
            for m in c.db.scalars(select(ManagementReview).order_by(ManagementReview.held_on.desc()))]


@router.get("/management-reviews/preview")
def preview_mr(c: Ctx = Depends(ctx(*READ))):
    inputs = _review_inputs(c)
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in inputs.items()}
