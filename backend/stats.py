"""Energy baseline statistics (OLS) — pure functions, no I/O."""
import numpy as np
from scipy import stats as st

from config import settings


def fit_ols(names: list, rows: list, y: np.ndarray) -> dict:
    """E = b0 + sum(bi * xi). rows: list of {var: value}. Raises ValueError on unusable data."""
    n = len(y)
    X = np.column_stack([np.ones(n)] + [[float(r[k]) for r in rows] for k in names])
    p = X.shape[1]
    if n <= p:
        raise ValueError("number of observations must exceed number of model parameters")
    if np.linalg.matrix_rank(X) < p:
        raise ValueError("relevant variables are collinear or constant")
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - X @ beta
    sse = float(res @ res)
    sst = float(((y - y.mean()) ** 2).sum())
    df = n - p
    r2 = 1 - sse / sst if sst > 0 else 0.0
    adj = 1 - (1 - r2) * (n - 1) / df
    with np.errstate(divide="ignore", invalid="ignore"):
        se = np.sqrt(np.diag((sse / df) * np.linalg.inv(X.T @ X)))
        t = beta / se
    pv = 2 * st.t.sf(np.abs(t), df)
    rmse = (sse / df) ** 0.5                       # ASHRAE-14 style: divide by (n - p)
    mean_y = float(y.mean())
    cv = rmse / abs(mean_y) if mean_y else float("inf")

    labels = ["intercept"] + list(names)
    warnings = []
    if r2 < settings.min_r2:
        warnings.append(f"R² = {r2:.3f} is below the gate {settings.min_r2}")
    if cv > settings.max_cv_rmse:
        warnings.append(f"CV(RMSE) = {cv:.3f} is above the gate {settings.max_cv_rmse}")
    for lab, pval in zip(labels[1:], pv[1:]):
        if pval > settings.max_p_value:
            warnings.append(f"variable '{lab}' is not significant (p = {pval:.3f})")
    return {
        "intercept": float(beta[0]),
        "betas": {k: float(b) for k, b in zip(names, beta[1:])},
        "r2": r2, "adj_r2": float(adj), "rmse": float(rmse), "cv_rmse": float(cv), "n": n,
        "t_stats": {k: float(v) for k, v in zip(labels, t)},
        "p_values": {k: float(v) for k, v in zip(labels, pv)},
        "warnings": warnings,
    }


def gates_failed(r2, cv_rmse) -> bool:
    return (r2 is None or r2 < settings.min_r2) or (cv_rmse is None or cv_rmse > settings.max_cv_rmse)


def predict(intercept: float, betas: dict, variables: dict) -> float:
    return intercept + sum(b * float(variables[k]) for k, b in betas.items())


def cusum(deviations: list) -> list:
    out, c = [], 0.0
    for d in deviations:
        c += d
        out.append(c)
    return out
