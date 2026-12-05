"""Run: python tests/check_gateway.py  (stdlib only; spins up a fake EnMS API)"""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["GATEWAY_TOKEN"] = "t0k3n"
import struct
import gateway as G

# ---- decoding ----
hi, lo = struct.unpack(">HH", struct.pack(">f", 1.5))
assert G.decode_registers([hi, lo], "float32") == 1.5
assert G.decode_registers([lo, hi], "float32", word_order="little") == 1.5
assert G.decode_registers([0x0001, 0x0000], "uint32") == 65536
assert G.decode_registers([0xFFFF], "int16") == -1 and G.decode_registers([0xFFFF], "uint16") == 65535
assert G.decode_registers([100], "uint16", scale=0.1, offset=1) == 11.0
# ---- grid timestamps are idempotent within one interval ----
assert G.grid_ts(900, 1_800_000_100) == G.grid_ts(900, 1_800_000_800) != G.grid_ts(900, 1_800_000_900)

# ---- fake API ----
class H(BaseHTTPRequestHandler):
    script, received, auth = [], [], []                     # script: list of status codes, consumed in order
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        H.auth.append(self.headers.get("Authorization"))
        code = H.script.pop(0) if H.script else 202
        if code == 202: H.received.append(body)
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps({"detail": "bad meter" if code == 422 else "x"}).encode())
    def log_message(self, *a): pass
srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}"

def make(api_url, batch=2):
    d = tempfile.mkdtemp()
    return G.Gateway({"name": "t", "api_url": api_url, "buffer_path": os.path.join(d, "b.db"), "batch_size": batch,
                      "drivers": {"sim": {"type": "simulator", "base_kw": 100}},
                      "points": [{"meter_id": f"m{i}", "driver": "sim", "mode": "counter", "interval_seconds": 900} for i in range(5)]})

# 1) polling creates counter readings on the grid; a second poll in the same slot does nothing
gw = make(url)
now = 1_800_000_000.0
assert gw.poll_once(now) == 5 and gw.poll_once(now + 10) == 0 and gw.poll_once(now + 900) == 5
assert gw.buf.size() == 10
ids, items = gw.buf.peek(3)
assert set(items[0]) == {"meter_id", "ts_utc", "source", "counter"} and items[0]["source"] == "gateway:t"

# 2) server unreachable → data stays buffered, back-off grows
dead = make("http://127.0.0.1:9")                           # closed port
dead.poll_once(now)
assert dead.flush() == 0 and dead.buf.size() == 5 and dead.backoff >= 2.0
b1 = dead.backoff; dead.flush(); assert dead.backoff > b1

# 3) 503 keeps data; then success drains everything in batches (10 rows / batch 2) with the bearer token
H.script = [503]
assert gw.flush() == 0 and gw.buf.size() == 10
assert gw.flush() == 10 and gw.buf.size() == 0 and gw.backoff == 0.0
assert sum(len(b) for b in H.received) == 10 and len(H.received) == 5 and all(a == "Bearer t0k3n" for a in H.auth)

# 4) poison batch (422) goes to dead-letter and does not block following data
gw.poll_once(now + 1800)
H.script = [422]
assert gw.flush() == 3 and gw.buf.dead_size() == 2 and gw.buf.size() == 0     # 5 rows: 2 buried, 3 sent

# 5) 401 → one retry with refreshed header; persistent 401 keeps data buffered
gw.poll_once(now + 2700)
H.script = [401, 401]
assert gw.flush() == 0 and gw.buf.size() == 5
H.script = [401]                                                              # retry succeeds
assert gw.flush() == 5 and gw.buf.size() == 0

# 6) a failing device does not stop others
class Boom:
    def read(self, p):
        if p["meter_id"] == "m0": raise IOError("device offline")
        return 1.0
gw2 = make(url); gw2.drivers["sim"] = Boom()
assert gw2.poll_once(now) == 4 and gw2.fail == {"m0": 1}
print("gateway checks passed")
