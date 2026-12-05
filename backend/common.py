"""Shared constants/helpers for all routers."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text

from deps import Ctx
from models import AuditLog

READ = ("viewer", "operator", "energy_team", "energy_manager", "auditor", "top_management")
WRITE = ("energy_team", "energy_manager")
APPROVE = ("energy_manager", "top_management")
AUDITORS = ("auditor", "energy_manager")


def audit(c: Ctx, action: str, entity: str, entity_id, before=None, after=None):
    c.db.add(AuditLog(organization_id=c.org, user_id=c.uid, action=action, entity=entity,
                      entity_id=str(entity_id), before=before, after=after))


def kwh_factor(unit_code: str, carrier_id: int, units: dict, carriers: dict) -> float:
    """Conversion of a meter's unit to kWh: energy units via unit.to_base, otherwise carrier.kwh_per_unit."""
    q, to_base = units.get(unit_code, ("", 1.0))
    return to_base if q == "energy" else (carriers.get(carrier_id) or 1.0)


def local_midnight(c: Ctx, d: date) -> datetime:
    tz = c.db.execute(text("SELECT timezone FROM organization WHERE id = :o"), {"o": c.org}).scalar() or "Asia/Tehran"
    return datetime(d.year, d.month, d.day, tzinfo=ZoneInfo(tz)).astimezone(timezone.utc)


def to_dict(o, *fields) -> dict:
    return {f: getattr(o, f) for f in fields}
