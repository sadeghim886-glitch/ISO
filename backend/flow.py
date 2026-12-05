"""Energy-flow reference system: node balance  inputs = outputs + losses."""
from collections import defaultdict


def balance(nodes: list, edges: list, tol_pct: float = 2.0) -> dict:
    """nodes: [{id,label,type,loss_kw}]; edges: [{src,dst,kw,manual}] — all kW (average power).
    Node types: 'source' (no inputs expected), 'output' (useful sink), others are balanced."""
    ids = {n["id"] for n in nodes}
    ins, outs, man = defaultdict(float), defaultdict(float), defaultdict(float)
    for e in edges:
        if e["src"] not in ids or e["dst"] not in ids:
            raise ValueError(f"edge references unknown node: {e['src']} -> {e['dst']}")
        if e["kw"] < 0:
            raise ValueError("flows must be non-negative")
        outs[e["src"]] += e["kw"]
        ins[e["dst"]] += e["kw"]
        if e.get("manual"):
            man[e["dst"]] += e["kw"]

    rows, sys_in, useful, sys_loss = [], 0.0, 0.0, 0.0
    for n in nodes:
        i, o, loss = ins[n["id"]], outs[n["id"]], float(n.get("loss_kw") or 0.0)
        t = n.get("type", "process")
        if t == "source":
            sys_in += o
            continue
        if t == "output":
            useful += i
            continue
        sys_loss += loss
        closure = i - o - loss
        pct = 100 * closure / i if i else 0.0
        if i == 0:
            status = "isolated"                      # balanced node without any input flow
        elif abs(pct) > tol_pct:
            status = "check_meters"
        else:
            status = "ok"
        rows.append({
            "node": n["id"], "label": n.get("label"), "in_kw": i, "out_kw": o, "loss_kw": loss,
            "closure_kw": closure, "closure_pct": pct, "efficiency": (o / i) if i else None,
            "estimated_input_pct": (100 * man[n["id"]] / i) if i else None, "status": status,
        })
    return {
        "nodes": rows, "tolerance_pct": tol_pct,
        "system_input_kw": sys_in, "useful_output_kw": useful, "system_loss_kw": sys_loss,
        "unaccounted_kw": sys_in - useful - sys_loss,
        "system_efficiency": (useful / sys_in) if sys_in else None,
        "all_ok": all(r["status"] == "ok" for r in rows),
    }
