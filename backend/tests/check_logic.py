import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from datetime import date, datetime
import logic as L

# Pareto: 50/30/15/5 → threshold 80 flags the first two; the third starts at 80 (not < 80) so it is not flagged
p = L.pareto([dict(id=i, kwh=k) for i, k in enumerate([15, 50, 5, 30, 0])])
assert [r["id"] for r in p] == [1, 3, 0, 2] and [r["significant"] for r in p] == [True, True, False, False]
assert abs(p[-1]["cumulative_pct"] - 100) < 1e-9
assert [r["significant"] for r in L.pareto([dict(id=1, kwh=50), dict(id=2, kwh=30), dict(id=3, kwh=15), dict(id=4, kwh=5)], 80, 10)] == [True, True, True, False]
assert L.pareto([]) == [] and L.pareto([dict(id=1, kwh=0)]) == []
# Payback / targets
assert L.payback_years(1000, 250) == 4 and L.payback_years(1000, 0) is None and L.payback_years(None, 5) is None
t = L.target_progress(1000, 80, 5); assert t["met"] and abs(t["achieved_pct"] - 8) < 1e-9
assert not L.target_progress(1000, 20, 5)["met"] and L.target_progress(0, 0, 5)["achieved_pct"] is None
# Task workflow
assert L.task_transition_error("planned", "in_progress", None) is None
assert L.task_transition_error("planned", "done", None)            # cannot skip
assert L.task_transition_error("done", "verified", None)           # needs verified saving
assert L.task_transition_error("done", "verified", 120.0) is None
assert L.task_transition_error("done", "cancelled", None)
assert L.plan_state(["verified", "cancelled"]) == "verified" and L.plan_state(["done", "verified"]) == "done"
assert L.plan_state(["planned", "in_progress"]) == "in_progress" and L.plan_state([]) == "planned"
# NC workflow
cap = lambda k, d, e: dict(kind=k, done=d, effective=e)
assert L.nc_transition_error("open", "analysis", None, []) is None
assert L.nc_transition_error("open", "action", None, [])
assert L.nc_transition_error("analysis", "action", " ", [])
assert L.nc_transition_error("analysis", "action", "worn seal", []) is None
assert L.nc_transition_error("action", "verification", "x", [])                         # no CAPA
assert L.nc_transition_error("action", "verification", "x", [cap("corrective", False, False)])
assert L.nc_transition_error("action", "verification", "x", [cap("corrective", True, False)]) is None
assert L.nc_transition_error("verification", "closed", "x", [cap("corrective", True, False)])
assert L.nc_transition_error("verification", "closed", "x", [cap("corrective", True, True), cap("correction", True, False)]) is None
# Dates
assert L.add_months(date(2026, 1, 31), 1) == date(2026, 2, 28) and L.add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)
assert L.next_review(datetime(2026, 3, 15), 12) == date(2027, 3, 15) and L.next_review(None, 12) is None
print("logic checks passed")
