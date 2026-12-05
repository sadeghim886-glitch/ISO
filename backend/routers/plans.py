"""Clause 6.2: objectives, targets, action plans with verified savings."""
from datetime import date, datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

import logic
from common import APPROVE, READ, WRITE, audit, to_dict
from deps import Ctx, ctx
from models import ActionPlan, ActionTask, ImprovementOpportunity, Objective, Target, Enpi

router = APIRouter(tags=["plans"])


class ObjIn(BaseModel):
    title: str = Field(min_length=1)
    description: Optional[str] = None
    owner_id: Optional[UUID] = None
    valid_from: Optional[date] = None
    valid_to: Optional[date] = None


@router.post("/objectives", status_code=201)
def create_objective(body: ObjIn, c: Ctx = Depends(ctx(*APPROVE))):
    if body.valid_from and body.valid_to and body.valid_to < body.valid_from:
        raise HTTPException(422, "valid_to is before valid_from")
    o = Objective(organization_id=c.org, state="approved", **body.model_dump())   # set by top management
    c.db.add(o)
    c.db.flush()
    audit(c, "objective.create", "objective", o.id, after={"title": o.title})
    c.db.commit()
    return {"id": o.id}


class TargetIn(BaseModel):
    enpi_id: Optional[UUID] = None
    target_value: Optional[float] = None
    target_pct: Optional[float] = Field(default=None, gt=0, le=100)     # required saving vs baseline (%)
    due_date: Optional[date] = None


@router.post("/objectives/{oid}/targets", status_code=201)
def add_target(oid: UUID, body: TargetIn, c: Ctx = Depends(ctx(*WRITE, *APPROVE))):
    if c.db.get(Objective, oid) is None:
        raise HTTPException(404, "objective not found")
    if body.enpi_id and c.db.get(Enpi, body.enpi_id) is None:
        raise HTTPException(422, "unknown EnPI")
    if body.target_value is None and body.target_pct is None:
        raise HTTPException(422, "provide target_value or target_pct")
    t = Target(objective_id=oid, **body.model_dump())
    c.db.add(t)
    c.db.flush()
    audit(c, "target.create", "target", t.id)
    c.db.commit()
    return {"id": t.id}


def _target_progress(c: Ctx, t: Target) -> dict:
    if not t.enpi_id:
        return logic.target_progress(0, 0, t.target_pct)
    exp, sav = c.db.execute(text("SELECT coalesce(sum(expected),0), coalesce(sum(saving_kwh),0) FROM enpi_value WHERE enpi_id = :e"),
                            {"e": t.enpi_id}).one()
    return {**logic.target_progress(float(exp), float(sav), t.target_pct), "saving_kwh": float(sav)}


@router.get("/objectives")
def list_objectives(c: Ctx = Depends(ctx(*READ))):
    out = []
    for o in c.db.scalars(select(Objective).order_by(Objective.valid_to.nulls_last())):
        targets = list(c.db.scalars(select(Target).where(Target.objective_id == o.id)))
        out.append({**to_dict(o, "id", "title", "description", "state", "valid_from", "valid_to", "owner_id"),
                    "targets": [{**to_dict(t, "id", "enpi_id", "target_value", "target_pct", "due_date", "status"),
                                 "progress": _target_progress(c, t)} for t in targets]})
    return out


# ---------- Action plans ----------
class PlanIn(BaseModel):
    title: str = Field(min_length=1)
    target_id: Optional[UUID] = None
    opportunity_id: Optional[UUID] = None
    responsible_id: Optional[UUID] = None
    budget: Optional[float] = Field(default=None, ge=0)
    expected_saving_kwh: Optional[float] = Field(default=None, ge=0)
    verification_method: Optional[str] = None      # ISO 50001 6.2.1: how results are evaluated
    start_date: Optional[date] = None
    end_date: Optional[date] = None


@router.post("/action-plans", status_code=201)
def create_plan(body: PlanIn, c: Ctx = Depends(ctx(*WRITE))):
    if body.target_id and c.db.get(Target, body.target_id) is None:
        raise HTTPException(422, "unknown target")
    if body.opportunity_id and c.db.get(ImprovementOpportunity, body.opportunity_id) is None:
        raise HTTPException(422, "unknown opportunity")
    if not body.verification_method:
        raise HTTPException(422, "verification_method is required (how the result will be verified)")
    p = ActionPlan(organization_id=c.org, state="planned", **body.model_dump())
    c.db.add(p)
    c.db.flush()
    audit(c, "action_plan.create", "action_plan", p.id)
    c.db.commit()
    return {"id": p.id}


class TaskIn(BaseModel):
    title: str = Field(min_length=1)
    assignee_id: Optional[UUID] = None
    due_date: Optional[date] = None


@router.post("/action-plans/{pid}/tasks", status_code=201)
def add_task(pid: UUID, body: TaskIn, c: Ctx = Depends(ctx(*WRITE))):
    if c.db.get(ActionPlan, pid) is None:
        raise HTTPException(404, "plan not found")
    t = ActionTask(action_plan_id=pid, state="planned", **body.model_dump())
    c.db.add(t)
    c.db.flush()
    c.db.commit()
    return {"id": t.id}


class TaskPatch(BaseModel):
    state: str
    actual_cost: Optional[float] = Field(default=None, ge=0)
    verified_saving_kwh: Optional[float] = None


@router.patch("/tasks/{tid}")
def patch_task(tid: UUID, body: TaskPatch, c: Ctx = Depends(ctx(*WRITE, *APPROVE))):
    t = c.db.get(ActionTask, tid)
    if t is None:
        raise HTTPException(404, "task not found")
    saving = body.verified_saving_kwh if body.verified_saving_kwh is not None else t.verified_saving_kwh
    err = logic.task_transition_error(t.state, body.state, saving)
    if err:
        raise HTTPException(409, err)
    if body.state == "verified" and not (set(APPROVE) & c.user.roles):
        raise HTTPException(403, "verification requires energy_manager or top_management")
    before = t.state
    t.state = body.state
    if body.actual_cost is not None:
        t.actual_cost = body.actual_cost
    if body.verified_saving_kwh is not None:
        t.verified_saving_kwh = body.verified_saving_kwh
    if body.state == "done":
        t.completed_at = datetime.now(timezone.utc)
    c.db.flush()
    plan = c.db.get(ActionPlan, t.action_plan_id)
    plan.state = logic.plan_state(list(c.db.scalars(select(ActionTask.state).where(ActionTask.action_plan_id == plan.id))))
    audit(c, "task.transition", "action_task", t.id, before={"state": before}, after={"state": t.state})
    c.db.commit()
    return {"id": t.id, "state": t.state, "plan_state": plan.state}


@router.get("/action-plans")
def list_plans(c: Ctx = Depends(ctx(*READ))):
    out = []
    for p in c.db.scalars(select(ActionPlan).order_by(ActionPlan.end_date.nulls_last())):
        tasks = list(c.db.scalars(select(ActionTask).where(ActionTask.action_plan_id == p.id)))
        out.append({**to_dict(p, "id", "title", "state", "budget", "expected_saving_kwh", "verification_method",
                              "start_date", "end_date", "target_id", "responsible_id"),
                    "actual_cost": sum(t.actual_cost or 0 for t in tasks),
                    "verified_saving_kwh": sum(t.verified_saving_kwh or 0 for t in tasks),
                    "tasks": [to_dict(t, "id", "title", "state", "due_date", "completed_at", "actual_cost", "verified_saving_kwh")
                              for t in tasks]})
    return out
