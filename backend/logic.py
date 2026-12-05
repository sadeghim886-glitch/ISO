"""Pure business rules for the ISO 50001 core modules (no I/O → unit-testable)."""
from calendar import monthrange
from datetime import date, datetime
from typing import Optional

# ---------- 6.3 Energy review: Pareto / significant energy use candidates ----------
def pareto(items: list, threshold_pct: float = 80.0, min_share_pct: float = 0.0) -> list:
    """items: [{id, name, kwh, ...}]. Ranks by consumption and flags SEU candidates:
    every item needed to reach `threshold_pct` cumulative share, plus any item whose own share >= min_share_pct (>0).
    The criteria are organizational choices (ISO 50001 6.3), recorded with the review."""
    pos = [dict(i) for i in items if i["kwh"] > 0]
    total = sum(i["kwh"] for i in pos)
    out, cum = [], 0.0
    for r in sorted(pos, key=lambda r: -r["kwh"]):
        share = 100 * r["kwh"] / total
        before, cum = cum, cum + share
        r.update(share_pct=share, cumulative_pct=cum,
                 significant=before < threshold_pct or (min_share_pct > 0 and share >= min_share_pct))
        out.append(r)
    return out


def payback_years(cost: Optional[float], annual_saving_value: Optional[float]) -> Optional[float]:
    if cost is None or not annual_saving_value or annual_saving_value <= 0:
        return None
    return cost / annual_saving_value


# ---------- 6.2 Targets & action plans ----------
def target_progress(expected_sum: float, saving_sum: float, target_pct: Optional[float]) -> dict:
    achieved = 100 * saving_sum / expected_sum if expected_sum else None
    return {"achieved_pct": achieved, "target_pct": target_pct,
            "met": (achieved is not None and target_pct is not None and achieved >= target_pct)}


TASK_ORDER = ["planned", "in_progress", "done", "verified"]


def task_transition_error(cur: str, new: str, verified_saving) -> Optional[str]:
    if new == "cancelled":
        return None if cur in ("planned", "in_progress") else "only open tasks can be cancelled"
    if cur not in TASK_ORDER or new not in TASK_ORDER or TASK_ORDER.index(new) != TASK_ORDER.index(cur) + 1:
        return f"invalid transition {cur} -> {new}"
    if new == "verified" and verified_saving is None:
        return "verified_saving_kwh is required to verify a task"
    return None


def plan_state(task_states: list) -> str:
    live = [s for s in task_states if s != "cancelled"]
    if not live:
        return "planned"
    if all(s == "verified" for s in live):
        return "verified"
    if all(s in ("done", "verified") for s in live):
        return "done"
    if any(s != "planned" for s in live):
        return "in_progress"
    return "planned"


# ---------- 9.2 / 10.2 Nonconformity & CAPA workflow ----------
NC_ORDER = ["open", "analysis", "action", "verification", "closed"]


def nc_transition_error(cur: str, new: str, root_cause: Optional[str], capas: list) -> Optional[str]:
    """capas: [{kind, done: bool, effective: bool}]. Corrections are exempt from effectiveness checks."""
    if cur not in NC_ORDER or new not in NC_ORDER or NC_ORDER.index(new) != NC_ORDER.index(cur) + 1:
        return f"invalid transition {cur} -> {new}"
    if cur == "analysis" and not (root_cause or "").strip():
        return "root cause must be recorded before planning actions"
    if cur == "action" and (not capas or any(not c["done"] for c in capas)):
        return "at least one CAPA is required and all must be completed"
    if new == "closed" and any(c["kind"] != "correction" and not c["effective"] for c in capas):
        return "effectiveness of every corrective/preventive action must be verified"
    return None


# ---------- 7.5 Documented information ----------
def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, monthrange(y, m)[1]))


def next_review(approved_at: Optional[datetime], cycle_months: int) -> Optional[date]:
    return add_months(approved_at.date(), cycle_months) if approved_at and cycle_months else None
