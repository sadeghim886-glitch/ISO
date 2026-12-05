"""Clause 6.3 (energy review, SEU) and EnPI registry."""
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select, text

import logic
from common import APPROVE, READ, WRITE, audit, kwh_factor, local_midnight, to_dict
from deps import Ctx, ctx
from models import (Baseline, EnergyCarrier, EnergyReview, Enpi, ImprovementOpportunity, Meter, Seu, Unit)

router = APIRouter(tags=["energy"])


def _consumption(c: Ctx, start: datetime, end: datetime, only: Optional[list] = None) -> list:
    """kWh per leaf, non-virtual meter in [start, end). Parent meters are excluded to avoid double counting."""
    rows = c.db.execute(text("""
        SELECT m.id, m.name, m.carrier_id, m.unit_code, sum(r.value) AS total
        FROM meter m JOIN meter_reading r ON r.meter_id = m.id AND r.ts_utc >= :s AND r.ts_utc < :e
        WHERE m.active AND m.kind <> 'virtual'
          AND NOT EXISTS (SELECT 1 FROM meter ch WHERE ch.parent_meter_id = m.id)
        GROUP BY m.id, m.name, m.carrier_id, m.unit_code"""), {"s": start, "e": end}).all()
    units = {u.code: (u.quantity, u.to_base) for u in c.db.scalars(select(Unit))}
    carriers = {x.id: x.kwh_per_unit for x in c.db.scalars(select(EnergyCarrier))}
    code = {x.id: x.code for x in c.db.scalars(select(EnergyCarrier))}
    out = []
    for mid, name, cid, unit, total in rows:
        if only is not None and mid not in only:
            continue
        out.append({"id": mid, "name": name, "carrier": code.get(cid),
                    "kwh": float(total) * kwh_factor(unit, cid, units, carriers)})
    return out


def _pareto_view(c: Ctx, start, end, threshold, min_share) -> dict:
    items = _consumption(c, start, end)
    ranked = logic.pareto(items, threshold, min_share)
    by_carrier = {}
    for i in items:
        by_carrier[i["carrier"]] = by_carrier.get(i["carrier"], 0.0) + i["kwh"]
    return {"total_kwh": sum(i["kwh"] for i in items), "by_carrier_kwh": by_carrier, "items": ranked,
            "criteria": {"threshold_pct": threshold, "min_share_pct": min_share}}


@router.get("/energy/pareto")
def pareto_view(start: AwareDatetime, end: AwareDatetime, threshold_pct: float = Query(80, gt=0, le=100),
                min_share_pct: float = Query(0, ge=0, le=100), c: Ctx = Depends(ctx(*READ))):
    return _pareto_view(c, start, end, threshold_pct, min_share_pct)


# ---------- Energy reviews ----------
class ReviewIn(BaseModel):
    site_id: Optional[UUID] = None
    period_start: date
    period_end: date
    methodology: str = ""
    threshold_pct: float = Field(default=80, gt=0, le=100)
    min_share_pct: float = Field(default=0, ge=0, le=100)


@router.post("/energy/reviews", status_code=201)
def create_review(body: ReviewIn, c: Ctx = Depends(ctx(*WRITE))):
    if body.period_end <= body.period_start:
        raise HTTPException(422, "period_end must be after period_start")
    summary = _pareto_view(c, local_midnight(c, body.period_start), local_midnight(c, body.period_end + timedelta(days=1)),
                           body.threshold_pct, body.min_share_pct)
    for i in summary["items"]:
        i["id"] = str(i["id"])
    r = EnergyReview(organization_id=c.org, site_id=body.site_id, period_start=body.period_start,
                     period_end=body.period_end, methodology=body.methodology, state="draft", summary=summary)
    c.db.add(r)
    c.db.flush()
    audit(c, "energy_review.create", "energy_review", r.id, after={"total_kwh": summary["total_kwh"]})
    c.db.commit()
    return {"id": r.id, "summary": summary}


@router.get("/energy/reviews")
def list_reviews(c: Ctx = Depends(ctx(*READ))):
    return [{**to_dict(r, "id", "period_start", "period_end", "state", "methodology"),
             "total_kwh": (r.summary or {}).get("total_kwh")}
            for r in c.db.scalars(select(EnergyReview).order_by(EnergyReview.period_end.desc()))]


@router.get("/energy/reviews/{rid}")
def get_review(rid: UUID, c: Ctx = Depends(ctx(*READ))):
    r = c.db.get(EnergyReview, rid)
    if r is None:
        raise HTTPException(404, "review not found")
    return to_dict(r, "id", "site_id", "period_start", "period_end", "methodology", "state", "summary")


@router.post("/energy/reviews/{rid}/approve")
def approve_review(rid: UUID, c: Ctx = Depends(ctx(*APPROVE))):
    r = c.db.get(EnergyReview, rid)
    if r is None:
        raise HTTPException(404, "review not found")
    if r.state != "draft":
        raise HTTPException(409, f"review is '{r.state}'")
    r.state, r.approved_by = "approved", c.uid
    audit(c, "energy_review.approve", "energy_review", r.id)
    c.db.commit()
    return {"id": r.id, "state": r.state}


# ---------- SEU ----------
class SeuIn(BaseModel):
    name: str = Field(min_length=1)
    seu_type: Optional[str] = None
    area_id: Optional[UUID] = None
    energy_review_id: Optional[UUID] = None
    meter_ids: list[UUID] = Field(min_length=1)
    variable_ids: list[UUID] = []
    responsible_id: Optional[UUID] = None
    operational_criteria: Optional[str] = None
    significance_criteria: dict = {}


@router.post("/seu", status_code=201)
def create_seu(body: SeuIn, c: Ctx = Depends(ctx(*WRITE))):
    ids = set(body.meter_ids)
    found = set(c.db.scalars(select(Meter.id).where(Meter.id.in_(ids))))
    if found != ids:
        raise HTTPException(422, f"unknown meters: {sorted(map(str, ids - found))}")
    if body.variable_ids:
        v = {r[0] for r in c.db.execute(text("SELECT id FROM relevant_variable WHERE id = ANY(:i)"),
                                        {"i": list(body.variable_ids)})}
        if v != set(body.variable_ids):
            raise HTTPException(422, "unknown relevant variables")
    end = datetime.now(timezone.utc)
    cons = _consumption(c, end - timedelta(days=365), end)
    total = sum(i["kwh"] for i in cons)
    annual = sum(i["kwh"] for i in cons if i["id"] in ids)
    s = Seu(organization_id=c.org, energy_review_id=body.energy_review_id, name=body.name, seu_type=body.seu_type,
            area_id=body.area_id, significance_criteria=body.significance_criteria, annual_kwh=annual,
            share_pct=(100 * annual / total) if total else None, responsible_id=body.responsible_id,
            operational_criteria=body.operational_criteria)
    c.db.add(s)
    c.db.flush()
    for m in ids:
        c.db.execute(text("INSERT INTO seu_meter(seu_id, meter_id) VALUES (:s, :m)"), {"s": s.id, "m": m})
    for v in body.variable_ids:
        c.db.execute(text("INSERT INTO seu_variable(seu_id, variable_id) VALUES (:s, :v)"), {"s": s.id, "v": v})
    audit(c, "seu.create", "seu", s.id, after={"name": s.name, "annual_kwh": annual})
    c.db.commit()
    return {"id": s.id, "annual_kwh": annual, "share_pct": s.share_pct}


@router.get("/seu")
def list_seu(c: Ctx = Depends(ctx(*READ))):
    seus = list(c.db.scalars(select(Seu).where(Seu.active).order_by(Seu.annual_kwh.desc().nulls_last())))
    bl = {}
    for b in c.db.scalars(select(Baseline).where(Baseline.seu_id.in_([s.id for s in seus] or [None])).order_by(Baseline.version)):
        bl[b.seu_id] = b                                   # last (highest version) wins
    out = []
    for s in seus:
        b = bl.get(s.id)
        out.append({**to_dict(s, "id", "name", "seu_type", "annual_kwh", "share_pct", "responsible_id"),
                    "baseline": {"id": b.id, "version": b.version, "state": b.state, "r2": b.r2} if b else None})
    return out


@router.get("/seu/{sid}")
def get_seu(sid: UUID, c: Ctx = Depends(ctx(*READ))):
    s = c.db.get(Seu, sid)
    if s is None:
        raise HTTPException(404, "SEU not found")
    meters = [r[0] for r in c.db.execute(text("SELECT meter_id FROM seu_meter WHERE seu_id = :s"), {"s": sid})]
    variables = [r[0] for r in c.db.execute(text("SELECT variable_id FROM seu_variable WHERE seu_id = :s"), {"s": sid})]
    opps = c.db.scalars(select(ImprovementOpportunity).where(ImprovementOpportunity.seu_id == sid)
                        .order_by(ImprovementOpportunity.priority.nulls_last()))
    enpis = c.db.scalars(select(Enpi).where(Enpi.seu_id == sid))
    return {**to_dict(s, "id", "name", "seu_type", "area_id", "annual_kwh", "share_pct", "responsible_id",
                      "operational_criteria", "significance_criteria", "energy_review_id"),
            "meter_ids": meters, "variable_ids": variables,
            "opportunities": [to_dict(o, "id", "title", "est_saving_kwh", "est_cost", "payback_years", "priority", "state") for o in opps],
            "enpis": [to_dict(e, "id", "code", "name", "unit_text", "method", "baseline_id") for e in enpis]}


class OppIn(BaseModel):
    title: str = Field(min_length=1)
    description: Optional[str] = None
    est_saving_kwh: Optional[float] = Field(default=None, ge=0)
    est_cost: Optional[float] = Field(default=None, ge=0)
    annual_saving_value: Optional[float] = Field(default=None, ge=0)    # currency/year, for payback
    priority: Optional[int] = None


@router.post("/seu/{sid}/opportunities", status_code=201)
def add_opportunity(sid: UUID, body: OppIn, c: Ctx = Depends(ctx(*WRITE))):
    if c.db.get(Seu, sid) is None:
        raise HTTPException(404, "SEU not found")
    o = ImprovementOpportunity(organization_id=c.org, seu_id=sid, title=body.title, description=body.description,
                               est_saving_kwh=body.est_saving_kwh, est_cost=body.est_cost, priority=body.priority,
                               payback_years=logic.payback_years(body.est_cost, body.annual_saving_value))
    c.db.add(o)
    c.db.flush()
    audit(c, "opportunity.create", "improvement_opportunity", o.id)
    c.db.commit()
    return {"id": o.id, "payback_years": o.payback_years}


# ---------- EnPI registry ----------
class EnpiIn(BaseModel):
    seu_id: Optional[UUID] = None
    site_id: Optional[UUID] = None
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    unit_text: Optional[str] = None
    method: Literal["ratio", "regression", "model_diff", "custom"] = "regression"
    formula: Optional[str] = None
    baseline_id: Optional[UUID] = None
    target_direction: Literal["down", "up"] = "down"
    alert_threshold_pct: Optional[float] = Field(default=None, ge=0)


@router.post("/enpis", status_code=201)
def create_enpi(body: EnpiIn, c: Ctx = Depends(ctx(*WRITE))):
    if c.db.scalar(select(Enpi.id).where(Enpi.code == body.code)):
        raise HTTPException(409, f"EnPI code '{body.code}' already exists")
    if body.seu_id and c.db.get(Seu, body.seu_id) is None:
        raise HTTPException(422, "unknown SEU")
    if body.baseline_id and c.db.get(Baseline, body.baseline_id) is None:
        raise HTTPException(422, "unknown baseline")
    e = Enpi(organization_id=c.org, **body.model_dump())
    c.db.add(e)
    c.db.flush()
    audit(c, "enpi.create", "enpi", e.id, after={"code": e.code})
    c.db.commit()
    return {"id": e.id}


@router.get("/enpis")
def list_enpis(c: Ctx = Depends(ctx(*READ))):
    return [to_dict(e, "id", "seu_id", "code", "name", "unit_text", "method", "baseline_id", "target_direction")
            for e in c.db.scalars(select(Enpi).order_by(Enpi.code))]
