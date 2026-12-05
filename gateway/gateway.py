#!/usr/bin/env python3
"""EnMS data-acquisition gateway: poll meters (Modbus TCP / MQTT / simulator), buffer in SQLite
(store-and-forward) and upload to POST /readings. Standard library only; pymodbus / paho-mqtt are
imported lazily and only if a point uses that driver.

Usage:  python gateway.py config.json [--once]
Auth:   GATEWAY_TOKEN env var (static bearer, dev) OR Keycloak client-credentials (see config "auth").
"""
import json, logging, math, os, random, sqlite3, struct, sys, threading, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

log = logging.getLogger("gateway")


# ----------------------------- store-and-forward buffer -----------------------------
class Buffer:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS q (id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS dead (id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL,
                                             reason TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS state (k TEXT PRIMARY KEY, v REAL);""")

    def put(self, readings):
        with self.lock:
            self.db.execute("BEGIN")
            self.db.executemany("INSERT INTO q(payload) VALUES (?)", [(json.dumps(r),) for r in readings])
            self.db.execute("COMMIT")

    def peek(self, n):
        with self.lock:
            rows = self.db.execute("SELECT id, payload FROM q ORDER BY id LIMIT ?", (n,)).fetchall()
        return [r[0] for r in rows], [json.loads(r[1]) for r in rows]

    def ack(self, ids):
        with self.lock:
            self.db.executemany("DELETE FROM q WHERE id = ?", [(i,) for i in ids])

    def bury(self, ids, payloads, reason):
        with self.lock:
            self.db.execute("BEGIN")
            self.db.executemany("INSERT INTO dead(payload, reason) VALUES (?, ?)", [(json.dumps(p), reason[:500]) for p in payloads])
            self.db.executemany("DELETE FROM q WHERE id = ?", [(i,) for i in ids])
            self.db.execute("COMMIT")

    def size(self):
        return self.db.execute("SELECT count(*) FROM q").fetchone()[0]

    def dead_size(self):
        return self.db.execute("SELECT count(*) FROM dead").fetchone()[0]


# ----------------------------- decoding -----------------------------
def decode_registers(regs, dtype="uint16", word_order="big", scale=1.0, offset=0.0):
    """Modbus registers (16-bit words) → number. word_order: 'big' = high word first."""
    if dtype in ("uint16", "int16"):
        raw = struct.unpack(">H" if dtype == "uint16" else ">h", struct.pack(">H", regs[0]))[0]
    else:
        hi, lo = (regs[0], regs[1]) if word_order == "big" else (regs[1], regs[0])
        b = struct.pack(">HH", hi, lo)
        raw = {"uint32": ">I", "int32": ">i", "float32": ">f"}[dtype]
        raw = struct.unpack(raw, b)[0]
    return raw * scale + offset


# ----------------------------- drivers -----------------------------
class SimulatorDriver:
    """Deterministic-ish counter for tests/demos: kW load around `base_kw` accumulating kWh."""
    def __init__(self, cfg):
        self.base, self.val, self.last = cfg.get("base_kw", 100.0), cfg.get("start", 1000.0), time.time()

    def read(self, point):
        now = time.time()
        self.val += self.base * (1 + 0.2 * math.sin(now / 600) + random.uniform(-0.02, 0.02)) * (now - self.last) / 3600
        self.last = now
        return self.val


class ModbusDriver:
    def __init__(self, cfg):
        from pymodbus.client import ModbusTcpClient          # lazy: only needed for modbus points
        self.cfg, self.client = cfg, ModbusTcpClient(cfg["host"], port=cfg.get("port", 502), timeout=cfg.get("timeout", 3))

    def read(self, point):
        if not self.client.connect():
            raise ConnectionError(f"modbus connect failed {self.cfg['host']}")
        n = 1 if point.get("type", "uint16") in ("uint16", "int16") else 2
        reader = self.client.read_holding_registers if point.get("function", "holding") == "holding" else self.client.read_input_registers
        try:
            rr = reader(point["register"], count=n, slave=point.get("unit", 1))
        except TypeError:                                     # pymodbus >= 3.10 renamed the argument
            rr = reader(point["register"], count=n, device_id=point.get("unit", 1))
        if rr.isError():
            raise IOError(f"modbus error: {rr}")
        return decode_registers(rr.registers, point.get("type", "uint16"), point.get("word_order", "big"),
                                point.get("scale", 1.0), point.get("offset", 0.0))


class MqttDriver:
    """Subscribes to topics; read() returns the latest numeric payload (plain number or JSON field)."""
    def __init__(self, cfg):
        import paho.mqtt.client as mqtt                       # lazy
        v = getattr(mqtt, "CallbackAPIVersion", None)
        self.client = mqtt.Client(v.VERSION2) if v else mqtt.Client()
        if cfg.get("username"):
            self.client.username_pw_set(cfg["username"], cfg.get("password"))
        self.latest, self.topics = {}, set()
        self.client.on_message = self._on_message
        self.client.on_connect = lambda c, *a, **k: [c.subscribe(t) for t in self.topics]
        self.client.connect(cfg["host"], cfg.get("port", 1883), 30)
        self.client.loop_start()

    def _on_message(self, _c, _u, msg):
        self.latest[msg.topic] = msg.payload

    def read(self, point):
        t = point["topic"]
        if t not in self.topics:
            self.topics.add(t); self.client.subscribe(t)
        raw = self.latest.get(t)
        if raw is None:
            raise LookupError(f"no message yet on {t}")
        txt = raw.decode()
        try:
            val = float(txt)
        except ValueError:
            val = json.loads(txt)
            for k in point.get("json_path", "value").split("."):
                val = val[k]
        return float(val) * point.get("scale", 1.0) + point.get("offset", 0.0)


DRIVERS = {"simulator": SimulatorDriver, "modbus": ModbusDriver, "mqtt": MqttDriver}


# ----------------------------- auth -----------------------------
class Auth:
    def __init__(self, cfg):
        self.cfg, self.token, self.exp = cfg or {}, os.environ.get("GATEWAY_TOKEN"), (float("inf") if os.environ.get("GATEWAY_TOKEN") else 0)

    def header(self, force=False):
        if force and not os.environ.get("GATEWAY_TOKEN"):
            self.exp = 0
        if time.time() > self.exp - 30 and self.cfg.get("token_url"):
            body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": self.cfg["client_id"],
                                           "client_secret": os.environ.get("GATEWAY_CLIENT_SECRET", self.cfg.get("client_secret", ""))}).encode()
            with urllib.request.urlopen(urllib.request.Request(self.cfg["token_url"], body), timeout=10) as r:
                j = json.load(r)
            self.token, self.exp = j["access_token"], time.time() + j.get("expires_in", 60)
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}


# ----------------------------- gateway -----------------------------
def grid_ts(interval, now=None):
    """Timestamp snapped to the interval grid (UTC) → retries/duplicates are idempotent on the server."""
    t = int((now or time.time()) // interval * interval)
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


class Gateway:
    def __init__(self, cfg):
        self.cfg = cfg
        self.buf = Buffer(cfg.get("buffer_path", "gateway_buffer.db"))
        self.auth = Auth(cfg.get("auth"))
        self.drivers, self.next_due, self.fail = {}, {}, {}
        for name, d in cfg.get("drivers", {}).items():
            self.drivers[name] = DRIVERS[d["type"]](d)
        self.backoff = 0.0

    def poll_once(self, now=None):
        now = now or time.time()
        out = []
        for p in self.cfg["points"]:
            iv = p.get("interval_seconds", 900)
            if self.next_due.get(p["meter_id"], 0) > now:
                continue
            self.next_due[p["meter_id"]] = (now // iv + 1) * iv        # next grid slot
            try:
                v = self.drivers[p["driver"]].read(p)
            except Exception as e:                                       # one bad device must not stop the others
                self.fail[p["meter_id"]] = self.fail.get(p["meter_id"], 0) + 1
                log.warning("read failed for %s: %s", p["meter_id"], e)
                continue
            r = {"meter_id": p["meter_id"], "ts_utc": grid_ts(iv, now), "source": f"gateway:{self.cfg.get('name', 'gw')}"}
            r["counter" if p.get("mode", "counter") == "counter" else "value"] = v
            out.append(r)
        if out:
            self.buf.put(out)
        return len(out)

    def _post(self, readings):
        req = urllib.request.Request(self.cfg["api_url"].rstrip("/") + "/readings", json.dumps(readings).encode(),
                                     {"Content-Type": "application/json", **self.auth.header()})
        return urllib.request.urlopen(req, timeout=self.cfg.get("http_timeout", 15))

    def flush(self):
        """Upload buffered readings in batches. Returns number uploaded."""
        sent, bs = 0, self.cfg.get("batch_size", 500)
        while True:
            ids, items = self.buf.peek(bs)
            if not items:
                self.backoff = 0.0
                return sent
            try:
                try:
                    with self._post(items):
                        pass
                except urllib.error.HTTPError as e:
                    if e.code == 401:                                     # token expired → refresh once
                        with self._post_retry(items):
                            pass
                    else:
                        raise
            except urllib.error.HTTPError as e:
                if 400 <= e.code < 500 and e.code not in (401, 403, 408, 429):
                    detail = e.read().decode(errors="replace")
                    log.error("batch rejected (%s): %s → dead-letter", e.code, detail[:200])
                    self.buf.bury(ids, items, f"{e.code}: {detail}")        # poison data must not block the queue
                    continue
                self._fail(f"HTTP {e.code}")
                return sent
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                self._fail(str(e))
                return sent
            self.buf.ack(ids)
            sent += len(ids)

    def _post_retry(self, items):
        self.auth.header(force=True)
        return self._post(items)

    def _fail(self, why):
        self.backoff = min(max(self.backoff * 2, 2.0), 300.0)
        log.warning("upload failed (%s); %d buffered; retry in %.0fs", why, self.buf.size(), self.backoff)

    def run(self, once=False):
        last_flush = 0.0
        while True:
            self.poll_once()
            if time.time() - last_flush >= max(self.cfg.get("flush_seconds", 30), self.backoff):
                self.flush()
                last_flush = time.time()
            if once:
                self.flush()
                return
            time.sleep(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    Gateway(json.load(open(sys.argv[1]))).run(once="--once" in sys.argv)
