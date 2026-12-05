"""ISO 50001 EnMS API — PostgreSQL/TimescaleDB-backed, Keycloak-secured.

Run:  uvicorn main:app --reload      (see README.md)
Rules: every write handler ends with ctx.db.commit(); every tenant table is protected by RLS
(app.org_id is set per transaction in deps.ctx). meter_reading is NOT under RLS (TimescaleDB
compression), so readings are only ever accessed after the meter itself was resolved through RLS.
"""
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import UUID

import numpy as np
from fastapi import Body, Depends, FastAPI, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field, model_validator
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

import flow
import jalali
import stats
from config import settings
from deps import Ctx, ctx
from models import (AuditLog, Baseline, BaselineAdjustment, EnergyCarrier, EnpiValue, FlowDiagram,
                    FlowEdge, FlowNode, Meter, MeterReading, Period, Unit)

app = FastAPI(title="ISO 50001 EnMS API", version="0.2")

from common import APPROVE, READ, WRITE, audit            # noqa: E402  (shared with routers)
from routers import docs, energy, plans, quality           # noqa: E402

for _r in (energy.router, plans.router, quality.router, docs.router):
    app.include_router(_r)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/me")
def me(c: Ctx = Depends(ctx())):
    return {"user_id": c.uid, "org_id": c.user.org_id, "roles": sorted(c.user.roles)}


@app.post("/periods/generate", status_code=201)
def generate_periods(year: int = Query(ge=1300, le=1600), calendar: Literal["jalali"] = "jalali",
                     c: Ctx = Depends(ctx(*APPROVE))):
    """Creates the 12 Jalali-month reporting periods (boundaries at local midnight, org timezone)."""
    tz = c.db.execute(text("SELECT timezone FROM organization WHERE id = :o"), {"o": c.org}).scalar() or "Asia/Tehran"
    rows = [dict(organization_id=c.org, calendar=calendar, label=l, starts_utc=s, ends_utc=e)
            for l, s, e in jalali.month_periods(year, tz)]
    res = c.db.execute(pg_insert(Period).values(rows)
                       .on_conflict_do_nothing(index_elements=["organization_id", "calendar", "label"]))
    created = max(res.rowcount or 0, 0)
    audit(c, "period.generate", "period", f"{calendar}:{year}", after={"created": created})
    c.db.commit()
    return {"year": year, "created": created, "already_existing": 12 - created}


# =====================================================================
# 1) Metering: ingestion (append-only) and series
# =====================================================================
class ReadingIn(BaseModel):
    meter_id: UUID
    ts_utc: AwareDatetime
    value: Optional[float] = None        # consumption in the interval (raw register units)
    counter: Optional[float] = None      # OR cumulative register reading
    quality: Literal["measured", "estimated", "filled", "suspect", "manual"] = "measured"
    source: Optional[str] = None

    @model_validator(mode="after")
    def one_of(self):
        if (self.value is None) == (self.counter is None):
            raise ValueError("provide exactly one of 'value' or 'counter'")
        return self


@app.post("/readings", status_code=202)
def ingest(batch: list[ReadingIn] = Body(min_length=1, max_length=5000),
           c: Ctx = Depends(ctx(*WRITE, "operator"))):
    """Normalizes counters to interval consumption (rollover aware) and applies the meter multiplier.
    Existing rows are never overwritten (ON CONFLICT DO NOTHING)."""
    ids = {r.meter_id for r in batch}
    meters = {m.id: m for m in c.db.scalars(select(Meter).where(Meter.id.in_(ids), Meter.active))}
    missing = ids - meters.keys()
    if missing:
        raise HTTPException(422, f"unknown or inactive meters: {sorted(map(str, missing))}")

    by_meter = defaultdict(list)
    for r in batch:
        by_meter[r.meter_id].append(r)

    rows = []
    for mid, items in by_meter.items():
        m = meters[mid]
        items.sort(key=lambda r: r.ts_utc)
        prev = None
        if any(i.counter is not None for i in items):
            prev = c.db.scalar(select(MeterReading.raw_value)
                               .where(MeterReading.meter_id == mid, MeterReading.ts_utc < items[0].ts_utc,
                                      MeterReading.raw_value.is_not(None))
                               .order_by(MeterReading.ts_utc.desc()).limit(1))
        for it in items:
            q, raw = it.quality, None
            if it.counter is not None:
                raw = it.counter
                if prev is None:
                    val, q = 0.0, "suspect"                  # first register reading: reference only
                else:
                    delta = raw - prev
                    if delta < 0:
                        if m.rollover_value:
                            delta += m.rollover_value
                        else:
                            delta, q = 0.0, "suspect"        # counter reset without known rollover
                    val = delta * (m.multiplier or 1)
                prev = raw
            else:
                val = it.value * (m.multiplier or 1)
            if val < 0:
                q = "suspect"
            rows.append(dict(meter_id=mid, ts_utc=it.ts_utc, value=val, raw_value=raw,
                             quality=q, source=it.source))

    res = c.db.execute(pg_insert(MeterReading).values(rows).on_conflict_do_nothing())
    inserted = res.rowcount if res.rowcount is not None and res.rowcount >= 0 else len(rows)
    c.db.commit()
    return {"received": len(rows), "inserted": inserted, "duplicates_ignored": len(rows) - inserted,
            "flagged_suspect": sum(1 for r in rows if r["quality"] == "suspect")}


@app.get("/meters/{meter_id}/series")
def series(meter_id: UUID, start: AwareDatetime, end: AwareDatetime,
           bucket: Literal["hour", "day"] = "day", c: Ctx = Depends(ctx(*READ))):
    if c.db.get(Meter, meter_id) is None:                    # RLS-resolved
        raise HTTPException(404, "meter not found")
    view = "meter_hourly" if bucket == "hour" else "meter_daily"   # whitelisted names
    rows = c.db.execute(text(f"SELECT ts_utc, value FROM {view} WHERE meter_id = :m "
                             "AND ts_utc >= :s AND ts_utc < :e ORDER BY ts_utc"),
                        {"m": meter_id, "s": start, "e": end}).all()
    return {"meter_id": meter_id, "bucket": bucket, "points": [{"ts": r[0], "value": r[1]} for r in rows]}


# =====================================================================
# 2) Baselines (EnB), adjustments, EnPI evaluation
# =====================================================================
class ObsIn(BaseModel):
    period: str
    actual: float
    vars: dict[str, float]


class FitIn(BaseModel):
    seu_id: UUID
    data: list[ObsIn] = Field(min_length=6)
    period_start: AwareDatetime
    period_end: AwareDatetime
    granularity: str = "month"


def _names(data: list[ObsIn]) -> list:
    names = sorted(data[0].vars)
    if not names:
        raise HTTPException(422, "at least one relevant variable is required")
    for o in data:
        if sorted(o.vars) != names:
            raise HTTPException(422, f"period {o.period}: variables differ from the first observation")
    return names


@app.post("/baselines/fit", status_code=201)
def fit_baseline(req: FitIn, c: Ctx = Depends(ctx(*WRITE))):
    if not c.db.execute(text("SELECT 1 FROM seu WHERE id = :i"), {"i": req.seu_id}).first():
        raise HTTPException(404, "SEU not found")
    names = _names(req.data)
    data = sorted(req.data, key=lambda o: o.period)
    try:
        res = stats.fit_ols(names, [o.vars for o in data], np.array([o.actual for o in data]))
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    if req.granularity == "month" and len(data) < 12:
        res["warnings"].append("fewer than 12 monthly observations: seasonality may be unrepresented")

    version = (c.db.scalar(select(func.max(Baseline.version)).where(Baseline.seu_id == req.seu_id)) or 0) + 1
    b = Baseline(organization_id=c.org, seu_id=req.seu_id, version=version,
                 period_start=req.period_start, period_end=req.period_end, granularity=req.granularity,
                 model="linear_regression" if len(names) == 1 else "multi_regression",
                 coefficients={"intercept": res["intercept"], "betas": res["betas"]},
                 r2=res["r2"], adj_r2=res["adj_r2"], rmse=res["rmse"], cv_rmse=res["cv_rmse"],
                 n_obs=res["n"], p_values=res["p_values"], state="draft")
    c.db.add(b)
    c.db.flush()
    audit(c, "baseline.fit", "baseline", b.id, after={"version": version, "r2": res["r2"]})
    c.db.commit()
    return {"baseline_id": b.id, "version": version, **res}


class ApproveIn(BaseModel):
    override_reason: Optional[str] = Field(default=None, min_length=10)


@app.post("/baselines/{bid}/approve")
def approve_baseline(bid: UUID, body: ApproveIn = ApproveIn(), c: Ctx = Depends(ctx(*APPROVE))):
    b = c.db.get(Baseline, bid)
    if b is None:
        raise HTTPException(404, "baseline not found")
    if b.state not in ("draft", "in_review"):
        raise HTTPException(409, f"baseline is '{b.state}' and cannot be approved")
    if stats.gates_failed(b.r2, b.cv_rmse) and not body.override_reason:
        raise HTTPException(422, "model fails quality gates; provide override_reason (min 10 chars) to approve")
    c.db.execute(update(Baseline).where(Baseline.seu_id == b.seu_id, Baseline.state == "approved")
                 .values(state="superseded"))
    b.state, b.approved_by, b.approved_at = "approved", c.uid, datetime.now(timezone.utc)
    audit(c, "baseline.approve", "baseline", b.id, after={"override_reason": body.override_reason})
    c.db.commit()
    return {"baseline_id": b.id, "state": "approved"}


class AdjIn(BaseModel):
    reason: str = Field(min_length=5)        # e.g. equipment replaced, scope change, static factor
    effective_from: AwareDatetime
    new_baseline_id: Optional[UUID] = None


@app.post("/baselines/{bid}/adjustments", status_code=201)
def adjust_baseline(bid: UUID, body: AdjIn, c: Ctx = Depends(ctx(*APPROVE))):
    """ISO 50001 6.6: baselines are adjusted only for defined reasons, and the change is recorded."""
    b = c.db.get(Baseline, bid)
    if b is None:
        raise HTTPException(404, "baseline not found")
    if b.state != "approved":
        raise HTTPException(409, "only an approved baseline can be adjusted")
    if body.new_baseline_id:
        nb = c.db.get(Baseline, body.new_baseline_id)
        if nb is None or nb.seu_id != b.seu_id or nb.version <= b.version:
            raise HTTPException(422, "new_baseline_id must be a newer baseline of the same SEU")
    adj = BaselineAdjustment(baseline_id=b.id, reason=body.reason, effective_from=body.effective_from,
                             new_baseline_id=body.new_baseline_id, approved_by=c.uid)
    c.db.add(adj)
    c.db.flush()
    audit(c, "baseline.adjust", "baseline", b.id, after={"reason": body.reason})
    c.db.commit()
    return {"adjustment_id": adj.id}


class EvalIn(BaseModel):
    baseline_id: UUID
    enpi_id: Optional[UUID] = None           # if given, results are stored in enpi_value
    calendar: str = "jalali"
    data: list[ObsIn] = Field(min_length=1)


@app.post("/enpi/evaluate")
def evaluate(req: EvalIn, c: Ctx = Depends(ctx(*READ))):
    b = c.db.get(Baseline, req.baseline_id)
    if b is None:
        raise HTTPException(404, "baseline not found")
    if b.state != "approved":
        raise HTTPException(409, "baseline must be approved before evaluation")
    betas = b.coefficients["betas"]
    data = sorted(req.data, key=lambda o: o.period)           # CUSUM accumulates in period order
    for o in data:
        lack = set(betas) - set(o.vars)
        if lack:
            raise HTTPException(422, f"period {o.period} lacks variables: {sorted(lack)}")
    exp = [stats.predict(b.coefficients["intercept"], betas, o.vars) for o in data]
    dev = [o.actual - e for o, e in zip(data, exp)]
    cus = stats.cusum(dev)
    rows = [{"period": o.period, "actual": o.actual, "expected": e, "deviation": d,
             "saving": -d, "cusum": cu} for o, e, d, cu in zip(data, exp, dev, cus)]
    total_exp = sum(exp)
    out = {"baseline_version": b.version, "rows": rows, "total_saving": -sum(dev),
           "saving_pct": (-100 * sum(dev) / total_exp) if total_exp else None, "stored": 0, "unmapped_periods": []}

    if req.enpi_id:
        if not (set(WRITE) | set(APPROVE)) & c.user.roles:
            raise HTTPException(403, "storing EnPI values requires a writer role")
        labels = [o.period for o in data]
        per = {p.label: p for p in c.db.scalars(select(Period).where(Period.label.in_(labels),
                                                                      Period.calendar == req.calendar))}
        for r in rows:
            p = per.get(r["period"])
            if p is None:
                out["unmapped_periods"].append(r["period"])
                continue
            vals = dict(actual=r["actual"], expected=r["expected"], deviation=r["deviation"],
                        cusum=r["cusum"], saving_kwh=r["saving"], normalized=True)
            ins = pg_insert(EnpiValue).values(enpi_id=req.enpi_id, period_id=p.id, **vals)
            c.db.execute(ins.on_conflict_do_update(index_elements=["enpi_id", "period_id"], set_=vals))
            out["stored"] += 1
        c.db.commit()
    return out


# =====================================================================
# 3) Energy flow diagrams (PFD editor backend) and reference balance
# =====================================================================
NodeType = Literal["source", "conversion", "distribution", "process", "storage", "output", "loss"]


class NodeIn(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=200)
    node_type: NodeType
    x: float = 0
    y: float = 0
    loss_kw: float = Field(default=0, ge=0)
    seu_id: Optional[UUID] = None
    equipment_id: Optional[UUID] = None
    loss_meter_id: Optional[UUID] = None


class EdgeIn(BaseModel):
    src: str
    dst: str
    carrier: str                              # energy_carrier.code, e.g. ELEC, NG, STEAM, AIR, COOL, USEFUL
    kw: float = Field(default=0, ge=0)        # manual/design value; ignored when meter data exists
    meter_id: Optional[UUID] = None
    uncertainty_pct: float = Field(default=2.0, ge=0)


class GraphIn(BaseModel):
    nodes: list[NodeIn] = Field(max_length=500)
    edges: list[EdgeIn] = Field(max_length=2000)


class DiagramIn(BaseModel):
    name: str = Field(min_length=1)
    site_id: Optional[UUID] = None


def _diagram(c: Ctx, did: UUID) -> FlowDiagram:
    d = c.db.get(FlowDiagram, did)
    if d is None:
        raise HTTPException(404, "diagram not found")
    return d


def _graph(c: Ctx, d: FlowDiagram) -> dict:
    nodes = list(c.db.scalars(select(FlowNode).where(FlowNode.diagram_id == d.id).order_by(FlowNode.label)))
    edges = list(c.db.scalars(select(FlowEdge).where(FlowEdge.diagram_id == d.id)))
    code = {x.id: x.code for x in c.db.scalars(select(EnergyCarrier))}
    key = {n.id: (n.client_key or str(n.id)) for n in nodes}
    return {
        "nodes": [{"key": key[n.id], "label": n.label, "node_type": n.node_type, "x": n.x or 0, "y": n.y or 0,
                   "loss_kw": n.loss_kw_manual or 0, "seu_id": n.seu_id, "equipment_id": n.equipment_id,
                   "loss_meter_id": n.loss_meter_id} for n in nodes],
        "edges": [{"src": key[e.src_node_id], "dst": key[e.dst_node_id], "carrier": code[e.carrier_id],
                   "kw": e.manual_kw or 0, "meter_id": e.meter_id,
                   "uncertainty_pct": e.uncertainty_pct if e.uncertainty_pct is not None else 2.0}
                  for e in edges],
    }


def _replace_graph(c: Ctx, d: FlowDiagram, g: GraphIn):
    keys = [n.key for n in g.nodes]
    if len(set(keys)) != len(keys):
        raise HTTPException(422, "duplicate node keys")
    carriers = {x.code: x.id for x in c.db.scalars(select(EnergyCarrier))}
    for e in g.edges:
        if e.src not in keys or e.dst not in keys:
            raise HTTPException(422, f"edge references unknown node: {e.src} -> {e.dst}")
        if e.src == e.dst:
            raise HTTPException(422, f"self-loop on node {e.src}")
        if e.carrier not in carriers:
            raise HTTPException(422, f"unknown carrier '{e.carrier}'; known: {sorted(carriers)}")
    ids = {k: uuid.uuid4() for k in keys}
    c.db.execute(delete(FlowEdge).where(FlowEdge.diagram_id == d.id))
    c.db.execute(delete(FlowNode).where(FlowNode.diagram_id == d.id))
    c.db.add_all([FlowNode(id=ids[n.key], organization_id=c.org, diagram_id=d.id, node_type=n.node_type,
                           label=n.label, seu_id=n.seu_id, equipment_id=n.equipment_id,
                           loss_meter_id=n.loss_meter_id, x=n.x, y=n.y, loss_kw_manual=n.loss_kw,
                           client_key=n.key) for n in g.nodes])
    c.db.flush()                                              # nodes must exist before edges (FK)
    c.db.add_all([FlowEdge(organization_id=c.org, diagram_id=d.id, src_node_id=ids[e.src],
                           dst_node_id=ids[e.dst], carrier_id=carriers[e.carrier], meter_id=e.meter_id,
                           uncertainty_pct=e.uncertainty_pct, manual_kw=e.kw) for e in g.edges])
    c.db.flush()


@app.get("/flow/diagrams")
def list_diagrams(c: Ctx = Depends(ctx(*READ))):
    return [{"id": d.id, "name": d.name, "version": d.version, "state": d.state, "site_id": d.site_id}
            for d in c.db.scalars(select(FlowDiagram).order_by(FlowDiagram.name))]


@app.post("/flow/diagrams", status_code=201)
def create_diagram(body: DiagramIn, c: Ctx = Depends(ctx(*WRITE))):
    d = FlowDiagram(organization_id=c.org, site_id=body.site_id, name=body.name, version=1, state="draft")
    c.db.add(d)
    c.db.flush()
    audit(c, "flow.create", "flow_diagram", d.id, after={"name": d.name})
    c.db.commit()
    return {"id": d.id}


@app.get("/flow/diagrams/{did}")
def get_diagram(did: UUID, c: Ctx = Depends(ctx(*READ))):
    d = _diagram(c, did)
    return {"id": d.id, "name": d.name, "version": d.version, "state": d.state, **_graph(c, d)}


@app.put("/flow/diagrams/{did}")
def put_diagram(did: UUID, g: GraphIn, c: Ctx = Depends(ctx(*WRITE))):
    """Atomically replaces the whole graph (the editor's JSON). Approved diagrams are frozen."""
    d = _diagram(c, did)
    if d.state == "approved":
        raise HTTPException(409, "diagram is approved; clone it to create a new draft version")
    before = _graph(c, d)
    _replace_graph(c, d, g)
    d.version += 1
    audit(c, "flow.update", "flow_diagram", d.id,
          before={"nodes": len(before["nodes"]), "edges": len(before["edges"])},
          after={"nodes": len(g.nodes), "edges": len(g.edges), "version": d.version})
    c.db.commit()
    return {"id": d.id, "version": d.version, "nodes": len(g.nodes), "edges": len(g.edges)}


@app.post("/flow/diagrams/{did}/approve")
def approve_diagram(did: UUID, c: Ctx = Depends(ctx(*APPROVE))):
    d = _diagram(c, did)
    if d.state == "approved":
        raise HTTPException(409, "already approved")
    d.state = "approved"
    audit(c, "flow.approve", "flow_diagram", d.id, after={"version": d.version})
    c.db.commit()
    return {"id": d.id, "state": d.state}


@app.post("/flow/diagrams/{did}/clone", status_code=201)
def clone_diagram(did: UUID, c: Ctx = Depends(ctx(*WRITE))):
    src = _diagram(c, did)
    new = FlowDiagram(organization_id=c.org, site_id=src.site_id, name=src.name,
                      version=src.version + 1, state="draft")
    c.db.add(new)
    c.db.flush()
    _replace_graph(c, new, GraphIn(**_graph(c, src)))
    audit(c, "flow.clone", "flow_diagram", new.id, after={"from": str(src.id)})
    c.db.commit()
    return {"id": new.id, "version": new.version}


@app.post("/flow/balance")
def adhoc_balance(g: GraphIn, tolerance_pct: float = Query(2.0, ge=0), c: Ctx = Depends(ctx(*READ))):
    """Balance an editor graph without saving it (design what-if)."""
    nodes = [{"id": n.key, "label": n.label, "type": n.node_type, "loss_kw": n.loss_kw} for n in g.nodes]
    edges = [{"src": e.src, "dst": e.dst, "kw": e.kw, "manual": True} for e in g.edges]
    try:
        return flow.balance(nodes, edges, tolerance_pct)
    except ValueError as ex:
        raise HTTPException(422, str(ex))


@app.get("/flow/diagrams/{did}/balance")
def diagram_balance(did: UUID, period: Optional[str] = None, calendar: str = "jalali",
                    tolerance_pct: float = Query(2.0, ge=0), c: Ctx = Depends(ctx(*READ))):
    """With ?period=1404-03 flows come from meter_reading (average kW over the period; unit
    conversion via unit.to_base or carrier.kwh_per_unit). Flows/losses without readings fall back to
    their manual values and are reported as estimated (estimated_input_pct)."""
    d = _diagram(c, did)
    nodes = list(c.db.scalars(select(FlowNode).where(FlowNode.diagram_id == d.id)))
    edges = list(c.db.scalars(select(FlowEdge).where(FlowEdge.diagram_id == d.id)))
    kw_by_meter, hours = {}, None
    if period:
        p = c.db.scalar(select(Period).where(Period.label == period, Period.calendar == calendar))
        if p is None:
            raise HTTPException(404, f"period {period} ({calendar}) not defined")
        hours = (p.ends_utc - p.starts_utc).total_seconds() / 3600
        mids = {e.meter_id for e in edges if e.meter_id} | {n.loss_meter_id for n in nodes if n.loss_meter_id}
        if mids:
            units = {u.code: (u.quantity, u.to_base) for u in c.db.scalars(select(Unit))}
            kwh_pu = {x.id: x.kwh_per_unit or 1.0 for x in c.db.scalars(select(EnergyCarrier))}
            meters = {m.id: m for m in c.db.scalars(select(Meter).where(Meter.id.in_(mids)))}
            sums = c.db.execute(select(MeterReading.meter_id, func.sum(MeterReading.value))
                                .where(MeterReading.meter_id.in_(list(meters)),
                                       MeterReading.ts_utc >= p.starts_utc, MeterReading.ts_utc < p.ends_utc)
                                .group_by(MeterReading.meter_id)).all()
            for mid, s in sums:
                m = meters[mid]
                q, to_base = units.get(m.unit_code, ("", 1.0))
                factor = to_base if q == "energy" else kwh_pu[m.carrier_id]
                kw_by_meter[mid] = float(s) * factor / hours

    f_nodes = []
    for n in nodes:
        loss = kw_by_meter.get(n.loss_meter_id, n.loss_kw_manual or 0.0) if n.loss_meter_id else (n.loss_kw_manual or 0.0)
        f_nodes.append({"id": str(n.id), "label": n.label, "type": n.node_type, "loss_kw": loss})
    f_edges = []
    for e in edges:
        measured = e.meter_id in kw_by_meter
        f_edges.append({"src": str(e.src_node_id), "dst": str(e.dst_node_id),
                        "kw": kw_by_meter[e.meter_id] if measured else (e.manual_kw or 0.0),
                        "manual": not measured})
    try:
        res = flow.balance(f_nodes, f_edges, tolerance_pct)
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    res.update(diagram_id=d.id, period=period, period_hours=hours,
               metered_flows=sum(1 for e in f_edges if not e["manual"]), manual_flows=sum(1 for e in f_edges if e["manual"]))
    return res
