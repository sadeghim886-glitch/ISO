"""Run: python tests/check_core.py   (pure-function checks; no DB/web deps needed)"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    import config  # noqa
except ModuleNotFoundError:   # pydantic-settings not installed: use a stub with the same defaults
    import types
    m = types.ModuleType("config")
    m.settings = types.SimpleNamespace(min_r2=0.75, max_cv_rmse=0.15, max_p_value=0.05)
    sys.modules["config"] = m
import numpy as np
import flow, stats

# 1) OLS recovers a known relation: E = 5000 + 42 P  (+ small noise)
rng = np.random.default_rng(1)
P = np.linspace(100, 400, 12)
E = 5000 + 42 * P + rng.normal(0, 30, 12)
r = stats.fit_ols(["P"], [{"P": p} for p in P], E)
assert abs(r["betas"]["P"] - 42) < 1.0 and r["r2"] > 0.99, r
assert stats.predict(r["intercept"], r["betas"], {"P": 200}) > 0
assert stats.cusum([1, -2, 3]) == [1, -1, 2]
try:
    stats.fit_ols(["P"], [{"P": 1.0}] * 5, np.arange(5.0)); raise SystemExit("expected ValueError")
except ValueError:
    pass

# 2) Balanced flow graph closes at 0 %; a metering error is detected
N = [dict(id="s", type="source"), dict(id="u", type="process", loss_kw=100), dict(id="o", type="output")]
E1 = [dict(src="s", dst="u", kw=1000), dict(src="u", dst="o", kw=900)]
b = flow.balance(N, E1)
assert b["all_ok"] and abs(b["system_efficiency"] - 0.9) < 1e-9 and abs(b["unaccounted_kw"]) < 1e-9
E2 = [dict(src="s", dst="u", kw=1000), dict(src="u", dst="o", kw=850)]
assert flow.balance(N, E2)["nodes"][0]["status"] == "check_meters"
print("core checks passed")
