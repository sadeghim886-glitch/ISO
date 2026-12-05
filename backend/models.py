"""ORM mapping of the subset of enms_schema.sql used by the API.
Foreign keys live in the SQL schema (the source of truth); they are not repeated here."""
import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, Integer, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, ENUM, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from db import Base

U = UUID(as_uuid=True)
quality_t = ENUM("measured", "estimated", "filled", "suspect", "manual", name="quality_flag", create_type=False)
approval_t = ENUM("draft", "in_review", "approved", "superseded", "rejected", name="approval_state", create_type=False)
model_t = ENUM("simple_ratio", "linear_regression", "multi_regression", "piecewise", "custom",
               name="model_type", create_type=False)
node_t = ENUM("source", "conversion", "distribution", "process", "storage", "output", "loss",
              name="flow_node_type", create_type=False)


def pk():
    return mapped_column(U, primary_key=True, default=uuid.uuid4)


class AppUser(Base):
    __tablename__ = "app_user"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    idp_subject: Mapped[str] = mapped_column(Text)
    full_name: Mapped[str] = mapped_column(Text)
    email: Mapped[Optional[str]] = mapped_column(Text)


class Unit(Base):
    __tablename__ = "unit"
    code: Mapped[str] = mapped_column(Text, primary_key=True)
    quantity: Mapped[str] = mapped_column(Text)
    to_base: Mapped[float] = mapped_column(Float)


class EnergyCarrier(Base):
    __tablename__ = "energy_carrier"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(Text)
    kwh_per_unit: Mapped[Optional[float]] = mapped_column(Float)


class Meter(Base):
    __tablename__ = "meter"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    name: Mapped[str] = mapped_column(Text)
    carrier_id: Mapped[int] = mapped_column(Integer)
    unit_code: Mapped[str] = mapped_column(Text)
    multiplier: Mapped[float] = mapped_column(Float, default=1)
    is_cumulative: Mapped[bool] = mapped_column(Boolean, default=True)
    rollover_value: Mapped[Optional[float]] = mapped_column(Float)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class MeterReading(Base):
    __tablename__ = "meter_reading"
    meter_id: Mapped[uuid.UUID] = mapped_column(U, primary_key=True)
    ts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    value: Mapped[float] = mapped_column(Float)
    raw_value: Mapped[Optional[float]] = mapped_column(Float)
    quality: Mapped[str] = mapped_column(quality_t, default="measured")
    source: Mapped[Optional[str]] = mapped_column(Text)


class Period(Base):
    __tablename__ = "period"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    calendar: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    starts_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Baseline(Base):
    __tablename__ = "baseline"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    seu_id: Mapped[uuid.UUID] = mapped_column(U)
    version: Mapped[int] = mapped_column(Integer)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    granularity: Mapped[str] = mapped_column(Text, default="month")
    model: Mapped[str] = mapped_column(model_t)
    coefficients: Mapped[dict] = mapped_column(JSONB)
    r2: Mapped[Optional[float]] = mapped_column(Float)
    adj_r2: Mapped[Optional[float]] = mapped_column(Float)
    rmse: Mapped[Optional[float]] = mapped_column(Float)
    cv_rmse: Mapped[Optional[float]] = mapped_column(Float)
    n_obs: Mapped[Optional[int]] = mapped_column(Integer)
    p_values: Mapped[Optional[dict]] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(approval_t, default="draft")
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class BaselineAdjustment(Base):
    __tablename__ = "baseline_adjustment"
    id: Mapped[uuid.UUID] = pk()
    baseline_id: Mapped[uuid.UUID] = mapped_column(U)
    reason: Mapped[str] = mapped_column(Text)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    new_baseline_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)


class EnpiValue(Base):
    __tablename__ = "enpi_value"
    enpi_id: Mapped[uuid.UUID] = mapped_column(U, primary_key=True)
    period_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actual: Mapped[Optional[float]] = mapped_column(Float)
    expected: Mapped[Optional[float]] = mapped_column(Float)
    deviation: Mapped[Optional[float]] = mapped_column(Float)
    cusum: Mapped[Optional[float]] = mapped_column(Float)
    saving_kwh: Mapped[Optional[float]] = mapped_column(Float)
    normalized: Mapped[bool] = mapped_column(Boolean, default=True)


class FlowDiagram(Base):
    __tablename__ = "flow_diagram"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    name: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[str] = mapped_column(approval_t, default="draft")


class FlowNode(Base):
    __tablename__ = "flow_node"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    diagram_id: Mapped[uuid.UUID] = mapped_column(U)
    node_type: Mapped[str] = mapped_column(node_t)
    label: Mapped[str] = mapped_column(Text)
    equipment_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    seu_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    loss_meter_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    x: Mapped[Optional[float]] = mapped_column(Float)
    y: Mapped[Optional[float]] = mapped_column(Float)
    loss_kw_manual: Mapped[Optional[float]] = mapped_column(Float)
    client_key: Mapped[Optional[str]] = mapped_column(Text)


class FlowEdge(Base):
    __tablename__ = "flow_edge"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    diagram_id: Mapped[uuid.UUID] = mapped_column(U)
    src_node_id: Mapped[uuid.UUID] = mapped_column(U)
    dst_node_id: Mapped[uuid.UUID] = mapped_column(U)
    carrier_id: Mapped[int] = mapped_column(Integer)
    meter_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    uncertainty_pct: Mapped[Optional[float]] = mapped_column(Float)
    manual_kw: Mapped[Optional[float]] = mapped_column(Float)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    organization_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    action: Mapped[str] = mapped_column(Text)
    entity: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[Optional[str]] = mapped_column(Text)
    before: Mapped[Optional[dict]] = mapped_column(JSONB)
    after: Mapped[Optional[dict]] = mapped_column(JSONB)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------- Core-standard modules (clauses 6-10) ----------------
nc_sev_t = ENUM("observation", "minor", "major", name="nc_severity", create_type=False)
nc_state_t = ENUM("open", "analysis", "action", "verification", "closed", name="nc_state", create_type=False)
task_state_t = ENUM("planned", "in_progress", "done", "verified", "cancelled", name="task_state", create_type=False)
D = lambda: DateTime(timezone=True)  # noqa: E731


class EnergyReview(Base):
    __tablename__ = "energy_review"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    methodology: Mapped[Optional[str]] = mapped_column(Text)
    state: Mapped[str] = mapped_column(approval_t, default="draft")
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    summary: Mapped[Optional[dict]] = mapped_column(JSONB)


class Seu(Base):
    __tablename__ = "seu"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    energy_review_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    name: Mapped[str] = mapped_column(Text)
    seu_type: Mapped[Optional[str]] = mapped_column(Text)
    area_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    significance_criteria: Mapped[Optional[dict]] = mapped_column(JSONB)
    annual_kwh: Mapped[Optional[float]] = mapped_column(Float)
    share_pct: Mapped[Optional[float]] = mapped_column(Float)
    responsible_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    operational_criteria: Mapped[Optional[str]] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ImprovementOpportunity(Base):
    __tablename__ = "improvement_opportunity"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    seu_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    est_saving_kwh: Mapped[Optional[float]] = mapped_column(Float)
    est_cost: Mapped[Optional[float]] = mapped_column(Float)
    payback_years: Mapped[Optional[float]] = mapped_column(Float)
    priority: Mapped[Optional[int]] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(Text, default="identified")


class Enpi(Base):
    __tablename__ = "enpi"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    seu_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    site_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    unit_text: Mapped[Optional[str]] = mapped_column(Text)
    method: Mapped[str] = mapped_column(Text)
    formula: Mapped[Optional[str]] = mapped_column(Text)
    baseline_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    target_direction: Mapped[str] = mapped_column(Text, default="down")
    alert_threshold_pct: Mapped[Optional[float]] = mapped_column(Float)


class Objective(Base):
    __tablename__ = "objective"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[Optional[str]] = mapped_column(Text)
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    valid_from: Mapped[Optional[date]] = mapped_column(Date)
    valid_to: Mapped[Optional[date]] = mapped_column(Date)
    state: Mapped[str] = mapped_column(approval_t, default="draft")


class Target(Base):
    __tablename__ = "target"
    id: Mapped[uuid.UUID] = pk()
    objective_id: Mapped[uuid.UUID] = mapped_column(U)
    enpi_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    target_value: Mapped[Optional[float]] = mapped_column(Float)
    target_pct: Mapped[Optional[float]] = mapped_column(Float)
    due_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text, default="open")


class ActionPlan(Base):
    __tablename__ = "action_plan"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    target_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    opportunity_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    title: Mapped[str] = mapped_column(Text)
    responsible_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    budget: Mapped[Optional[float]] = mapped_column(Float)
    expected_saving_kwh: Mapped[Optional[float]] = mapped_column(Float)
    verification_method: Mapped[Optional[str]] = mapped_column(Text)
    start_date: Mapped[Optional[date]] = mapped_column(Date)
    end_date: Mapped[Optional[date]] = mapped_column(Date)
    state: Mapped[str] = mapped_column(task_state_t, default="planned")


class ActionTask(Base):
    __tablename__ = "action_task"
    id: Mapped[uuid.UUID] = pk()
    action_plan_id: Mapped[uuid.UUID] = mapped_column(U)
    title: Mapped[str] = mapped_column(Text)
    assignee_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    due_date: Mapped[Optional[date]] = mapped_column(Date)
    state: Mapped[str] = mapped_column(task_state_t, default="planned")
    completed_at: Mapped[Optional[datetime]] = mapped_column(D())
    actual_cost: Mapped[Optional[float]] = mapped_column(Float)
    verified_saving_kwh: Mapped[Optional[float]] = mapped_column(Float)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    title: Mapped[str] = mapped_column(Text)
    audit_type: Mapped[str] = mapped_column(Text, default="internal")
    scope: Mapped[Optional[str]] = mapped_column(Text)
    lead_auditor_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    planned_on: Mapped[Optional[date]] = mapped_column(Date)
    held_on: Mapped[Optional[date]] = mapped_column(Date)
    state: Mapped[str] = mapped_column(Text, default="planned")


class AuditFinding(Base):
    __tablename__ = "audit_finding"
    id: Mapped[uuid.UUID] = pk()
    audit_id: Mapped[uuid.UUID] = mapped_column(U)
    iso_clause: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(nc_sev_t)
    evidence: Mapped[Optional[str]] = mapped_column(Text)
    nonconformity_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)


class Nonconformity(Base):
    __tablename__ = "nonconformity"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    source: Mapped[Optional[str]] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[Optional[str]] = mapped_column(nc_sev_t)
    state: Mapped[str] = mapped_column(nc_state_t, default="open")
    detected_on: Mapped[Optional[date]] = mapped_column(Date, server_default=func.current_date())
    root_cause: Mapped[Optional[str]] = mapped_column(Text)
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)


class Capa(Base):
    __tablename__ = "capa"
    id: Mapped[uuid.UUID] = pk()
    nonconformity_id: Mapped[uuid.UUID] = mapped_column(U)
    kind: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    responsible_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    due_date: Mapped[Optional[date]] = mapped_column(Date)
    done_at: Mapped[Optional[datetime]] = mapped_column(D())
    effectiveness_checked: Mapped[bool] = mapped_column(Boolean, default=False)
    effectiveness_note: Mapped[Optional[str]] = mapped_column(Text)


class ManagementReview(Base):
    __tablename__ = "management_review"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    held_on: Mapped[date] = mapped_column(Date)
    attendees: Mapped[Optional[list]] = mapped_column(ARRAY(U))
    inputs: Mapped[Optional[dict]] = mapped_column(JSONB)
    outputs: Mapped[Optional[dict]] = mapped_column(JSONB)
    minutes_doc_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)


class Document(Base):
    __tablename__ = "document"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    code: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    doc_type: Mapped[Optional[str]] = mapped_column(Text)
    iso_clause: Mapped[Optional[str]] = mapped_column(Text)
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    review_cycle_months: Mapped[int] = mapped_column(Integer, default=12)


class DocumentVersion(Base):
    __tablename__ = "document_version"
    id: Mapped[uuid.UUID] = pk()
    document_id: Mapped[uuid.UUID] = mapped_column(U)
    version: Mapped[int] = mapped_column(Integer)
    storage_key: Mapped[str] = mapped_column(Text)
    checksum: Mapped[Optional[str]] = mapped_column(Text)
    state: Mapped[str] = mapped_column(approval_t, default="draft")
    approved_by: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    approved_at: Mapped[Optional[datetime]] = mapped_column(D())
    change_note: Mapped[Optional[str]] = mapped_column(Text)


class Competence(Base):
    __tablename__ = "competence"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    role_title: Mapped[str] = mapped_column(Text)
    required_skills: Mapped[Optional[dict]] = mapped_column(JSONB)


class TrainingRecord(Base):
    __tablename__ = "training_record"
    id: Mapped[uuid.UUID] = pk()
    organization_id: Mapped[uuid.UUID] = mapped_column(U)
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    competence_id: Mapped[Optional[uuid.UUID]] = mapped_column(U)
    title: Mapped[Optional[str]] = mapped_column(Text)
    provider: Mapped[Optional[str]] = mapped_column(Text)
    held_on: Mapped[Optional[date]] = mapped_column(Date)
    valid_until: Mapped[Optional[date]] = mapped_column(Date)
    effective: Mapped[Optional[bool]] = mapped_column(Boolean)
