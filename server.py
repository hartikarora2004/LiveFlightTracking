"""
India Live Flight Tracker - server.

The free ADS-B APIs don't allow direct calls from a web page (no CORS),
so this small server fetches the data and hands it to the map page.

Run locally:  python server.py          then open http://localhost:8000
On a host:    the host sets PORT; the server then listens on all interfaces.

Settings (environment variables, all optional):
  PORT       port to listen on (default 8000)
  HOST       address to bind (default 127.0.0.1 locally, 0.0.0.0 when PORT is set)
  DATA_DIR   where cache files are written (default: next to this file)

Data: adsb.fi open data (https://adsb.fi) - free for personal, non-commercial use.
Uses only the Python standard library, nothing to install.
"""

import gzip
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

PORT = int(os.environ.get("PORT", "8000"))
HOST = os.environ.get("HOST") or ("0.0.0.0" if "PORT" in os.environ else "127.0.0.1")
HERE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR") or HERE)
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Circles (lat, lon) of 250 nautical miles (~463 km) that together cover India.
REGIONS = [
    (32.0, 75.0),   # J&K, Punjab, Himachal
    (28.0, 77.0),   # Delhi NCR
    (26.0, 82.0),   # UP east, Varanasi
    (25.0, 88.0),   # Bengal, Bihar
    (26.0, 93.0),   # North-east
    (23.0, 72.0),   # Gujarat
    (27.0, 72.0),   # Rajasthan west
    (21.0, 79.0),   # Central India, Nagpur
    (21.5, 85.5),   # Odisha, Jharkhand
    (19.0, 73.0),   # Mumbai, Pune
    (17.0, 78.0),   # Hyderabad
    (17.0, 83.0),   # Andhra coast
    (13.0, 75.0),   # Karnataka west, Goa
    (13.0, 80.0),   # Chennai, Bengaluru
    (9.5, 77.0),    # Kerala, south Tamil Nadu
    (11.5, 92.5),   # Andaman & Nicobar
]
RADIUS_NM = 250
PAUSE_SECONDS = 1.2      # adsb.fi allows about 1 request per second
STALE_AFTER = 90         # drop a plane if not heard from for this many seconds

SOURCES = [
    "https://opendata.adsb.fi/api/v2/lat/{lat}/lon/{lon}/dist/{dist}",
    "https://api.adsb.lol/v2/point/{lat}/{lon}/{dist}",   # backup, ~500 calls/day
]

aircraft = {}            # hex -> plane dict
lock = threading.Lock()
status = {"source": None, "last_error": None, "cycles": 0}


def fetch(lat, lon):
    last_err = None
    for url in SOURCES:
        try:
            req = urllib.request.Request(
                url.format(lat=lat, lon=lon, dist=RADIUS_NM),
                headers={"User-Agent": "india-flight-tracker/1.0 (personal project)"},
            )
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.load(r)
            status["source"] = url.split("/")[2]
            return data.get("aircraft") or data.get("ac") or []
        except Exception as e:  # try the next source
            last_err = e
    raise last_err


# ---------- airport activity: landings, take-offs, parked planes ----------
# Most Indian airports have no ADS-B receiver close enough to hear planes on the ground, so planes
# vanish just before touchdown. We watch for that and keep a record of landings, take-offs and
# parked planes (last known position) so the airport view can still show them.
AIRPORTS = {  # code: (lat, lon, elevation_ft)
    "DEL": (28.5562, 77.1000, 777), "BOM": (19.0896, 72.8656, 39), "NMI": (18.9920, 73.0720, 30),
    "BLR": (13.1986, 77.7066, 3000), "MAA": (12.9941, 80.1709, 52), "HYD": (17.2403, 78.4294, 2024),
    "CCU": (22.6547, 88.4467, 16), "COK": (10.1520, 76.4019, 30), "TRV": (8.4821, 76.9200, 15),
    "CCJ": (11.1368, 75.9553, 342), "CNN": (11.9186, 75.5472, 330), "IXE": (12.9613, 74.8901, 337),
    "GOI": (15.3808, 73.8314, 150), "GOX": (15.7440, 73.8606, 560), "AMD": (23.0772, 72.6347, 189),
    "STV": (21.1141, 72.7418, 16), "PNQ": (18.5821, 73.9197, 1942), "NAG": (21.0922, 79.0472, 1033),
    "IDR": (22.7218, 75.8011, 1850), "JAI": (26.8242, 75.8122, 1263), "LKO": (26.7606, 80.8893, 410),
    "VNS": (25.4524, 82.8593, 266), "GAY": (24.7443, 84.9512, 380), "ATQ": (31.7096, 74.7973, 756),
    "IXC": (30.6735, 76.7885, 1012), "SXR": (33.9871, 74.7742, 5429), "GAU": (26.1061, 91.5859, 162),
    "IMF": (24.7600, 93.8967, 2540), "IXA": (23.8870, 91.2404, 46), "IXB": (26.6812, 88.3286, 412),
    "BBI": (20.2444, 85.8178, 138), "VTZ": (17.7212, 83.2245, 15), "VGA": (16.5304, 80.7968, 82),
    "TRZ": (10.7654, 78.7097, 288), "CJB": (11.0300, 77.0434, 1324), "IXM": (9.8345, 78.0934, 459),
    "IXZ": (11.6412, 92.7297, 14),
}
RECENT_HOURS = 3          # keep landings / take-offs this long
PARKED_HOURS = 8          # remember parked planes this long after their last signal

parked = {}               # hex -> last known ground report (plane switched off or out of range)
recent = []               # [{kind: landed|departed, hex, cs, t, apt, time, inferred}]
route_queue = []          # callsigns waiting for a route lookup


def km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def nearest_airport(p):
    best, bd = None, 1e9
    for code, (la, lo, _) in AIRPORTS.items():
        d = km(p["lat"], p["lon"], la, lo)
        if d < bd:
            best, bd = code, d
    return best, bd


def is_vehicle(p):
    return str(p.get("category", "")).startswith("C") or not p.get("t")


def record(kind, p, apt, when, inferred=False):
    cs = (p.get("flight") or "").replace("@", "").strip()
    for r in recent:   # same plane, same event, within 30 min = duplicate
        if r["hex"] == p["hex"] and r["kind"] == kind and abs(r["time"] - when) < 1800:
            return
    recent.append({"kind": kind, "hex": p["hex"], "cs": cs or p.get("r") or p["hex"].upper(),
                   "t": p.get("t"), "r": p.get("r"), "apt": apt, "time": when, "inferred": inferred})


def on_update(old, p):
    """Compare a plane's previous and new report to spot landings and take-offs."""
    if p.get("flight"):
        cs = p["flight"].replace("@", "").strip()
        if cs and cs not in route_cache and cs not in route_queue and not is_vehicle(p):
            route_queue.append(cs)
    parked.pop(p["hex"], None)
    if old is None or is_vehicle(p):
        return
    was_g, is_g = old.get("alt_baro") == "ground", p.get("alt_baro") == "ground"
    if was_g == is_g:
        return
    apt, d = nearest_airport(p)
    if d < 8:
        record("landed" if is_g else "departed", p, apt, p["ts"])


def on_gone(p):
    """A plane stopped transmitting (or left receiver range)."""
    if is_vehicle(p):
        return
    apt, d = nearest_airport(p)
    if p.get("alt_baro") == "ground":
        if d < 8:
            parked[p["hex"]] = dict(p, memory=True, apt=apt)
        return
    # vanished low and close to an airport while descending: it almost certainly landed there
    try:
        height = float(p.get("alt_baro")) - AIRPORTS[apt][2]
    except (TypeError, ValueError):
        return
    if d < 20 and height < 3000 and (p.get("baro_rate") or 0) <= 300 and (p.get("gs") or 0) < 220:
        record("landed", p, apt, p["ts"], inferred=True)


ACTIVITY_FILE = DATA_DIR / "activity_cache.json"   # so a restart doesn't forget landings and parked planes
try:
    _saved = json.loads(ACTIVITY_FILE.read_text())
    parked.update(_saved.get("parked", {}))
    recent.extend(_saved.get("recent", []))
except (OSError, ValueError):
    pass


def prune(now):
    recent[:] = [r for r in recent if now - r["time"] < RECENT_HOURS * 3600]
    for h in [h for h, p in parked.items() if now - p["ts"] > PARKED_HOURS * 3600]:
        del parked[h]


def save_activity():
    try:
        ACTIVITY_FILE.write_text(json.dumps({"parked": parked, "recent": recent}))
    except OSError:
        pass


def poller():
    while True:
        for lat, lon in REGIONS:
            try:
                planes = fetch(lat, lon)
                now = time.time()
                with lock:
                    for p in planes:
                        if "lat" not in p or "lon" not in p or "hex" not in p:
                            continue
                        p["ts"] = now - float(p.get("seen_pos", 0) or 0)
                        old = aircraft.get(p["hex"])
                        if old is None or p["ts"] >= old["ts"]:
                            on_update(old, p)
                            aircraft[p["hex"]] = p
                    for h in [h for h, p in aircraft.items() if now - p["ts"] > STALE_AFTER]:
                        on_gone(aircraft.pop(h))
                    prune(now)
                status["last_error"] = None
            except Exception as e:
                status["last_error"] = str(e)
            time.sleep(PAUSE_SECONDS)
        status["cycles"] += 1
        with lock:
            save_activity()


def route_filler():
    """Look up routes for every flight in the background (slowly, to be polite to adsbdb)."""
    while True:
        cs = None
        with lock:
            if route_queue:
                cs = route_queue.pop(0)
        if cs:
            lookup_route(cs)
            time.sleep(1.5)
        else:
            time.sleep(3)


def route_codes():
    out = {}
    for cs, r in list(route_cache.items()):
        if r and r.get("origin") and r.get("destination"):
            out[cs] = [r["origin"].get("iata_code") or r["origin"].get("icao_code"),
                       r["destination"].get("iata_code") or r["destination"].get("icao_code")]
    return out


# ---------- flight route, aircraft details and airport stands (cached lookups) ----------
UA = {"User-Agent": "india-flight-tracker/1.0 (personal project)"}
route_cache, info_cache = {}, {}
STANDS_FILE = DATA_DIR / "stands_cache.json"
stands_cache = json.loads(STANDS_FILE.read_text()) if STANDS_FILE.exists() else {}
OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]


def get_json(url, data=None, timeout=15):
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def lookup_route(callsign):
    """Origin/destination for a callsign, from adsbdb.com (a crowd-maintained route database)."""
    if callsign in route_cache:
        return route_cache[callsign]
    result = None
    try:
        d = get_json(f"https://api.adsbdb.com/v0/callsign/{urllib.parse.quote(callsign)}")
        fr = d.get("response", {}).get("flightroute") if isinstance(d.get("response"), dict) else None
        if fr:
            result = fr
    except urllib.error.HTTPError as e:
        if e.code != 404:
            return None  # temporary problem: don't cache
    except Exception:
        return None
    route_cache[callsign] = result
    return result


def lookup_info(hexcode):
    """Aircraft details (type, manufacturer, owner) from adsbdb.com, falling back to hexdb.io."""
    if hexcode in info_cache:
        return info_cache[hexcode]
    result = None
    try:
        d = get_json(f"https://api.adsbdb.com/v0/aircraft/{hexcode}")
        if isinstance(d.get("response"), dict):
            result = d["response"].get("aircraft")
    except Exception:
        pass
    if not result:
        try:
            d = get_json(f"https://hexdb.io/api/v1/aircraft/{hexcode}")
            if d.get("Registration") or d.get("Type"):
                result = {
                    "type": d.get("Type"), "icao_type": d.get("ICAOTypeCode"),
                    "manufacturer": d.get("Manufacturer"), "registration": d.get("Registration"),
                    "registered_owner": d.get("RegisteredOwners") or None,
                }
        except Exception:
            pass
    info_cache[hexcode] = result
    return result


def lookup_stands(code, lat, lon):
    """Gates and aircraft parking stands around an airport, from OpenStreetMap (cached to disk)."""
    if code in stands_cache:
        return stands_cache[code]
    d = 0.05  # ~5 km box
    q = (f'[out:json][timeout:25];node["aeroway"~"^(gate|parking_position)$"]'
         f'({lat - d},{lon - d},{lat + d},{lon + d});out;')
    for url in OVERPASS:
        try:
            data = get_json(url, data=urllib.parse.urlencode({"data": q}).encode(), timeout=40)
            stands = [{"lat": n["lat"], "lon": n["lon"], "kind": n["tags"].get("aeroway"),
                       "ref": n["tags"].get("ref") or n["tags"].get("name") or ""}
                      for n in data.get("elements", []) if n.get("type") == "node"]
            stands_cache[code] = stands
            STANDS_FILE.write_text(json.dumps(stands_cache))
            return stands
        except Exception:
            continue
    return None  # all servers busy: try again next time


KEEP = ("hex", "flight", "r", "t", "desc", "alt_baro", "gs", "track", "lat", "lon",
        "squawk", "baro_rate", "category", "ts", "ownOp", "emergency", "true_heading", "mag_heading")

# ---------- serving many visitors cheaply ----------
# Every visitor gets the same plane list, so it is built and gzipped at most once a second and shared.
_snapshot = {"at": 0.0, "raw": b"", "gz": b""}
_snapshot_lock = threading.Lock()


def snapshot():
    with _snapshot_lock:
        if time.time() - _snapshot["at"] >= 1.0:
            with lock:
                planes = [{k: p[k] for k in KEEP if k in p} for p in aircraft.values()]
                memory = [dict({k: p[k] for k in KEEP if k in p}, memory=True, apt=p["apt"]) for p in parked.values()]
                rec = list(recent)
                st = dict(status)
            raw = json.dumps({"now": time.time(), "aircraft": planes, "parked": memory, "recent": rec,
                              "routes": route_codes(), **st}, separators=(",", ":")).encode()
            _snapshot.update(at=time.time(), raw=raw, gz=gzip.compress(raw, 6))
        return _snapshot["raw"], _snapshot["gz"]


_page = {"mtime": None, "raw": b"", "gz": b"", "etag": ""}


def page():
    """index.html, re-read only when the file changes."""
    f = HERE / "index.html"
    m = f.stat().st_mtime
    if _page["mtime"] != m:
        raw = f.read_bytes()
        _page.update(mtime=m, raw=raw, gz=gzip.compress(raw, 9), etag=f'"{int(m)}-{len(raw)}"')
    return _page


# Simple per-address limits so one person (or bot) can't overload the server or the free data sources.
# Many people can share one address (mobile networks, offices, colleges), so the cheap shared plane
# list allows ~30 open tabs per address; lookups that call outside services are stricter.
LIMITS = {"aircraft": (600, 60), "lookup": (60, 60), "page": (120, 60)}   # (requests, per seconds)
_hits = defaultdict(deque)
_hits_lock = threading.Lock()


def allowed(ip, kind):
    n, per = LIMITS[kind]
    now = time.time()
    with _hits_lock:
        q = _hits[(ip, kind)]
        while q and now - q[0] > per:
            q.popleft()
        if len(q) >= n:
            return False
        q.append(now)
        if len(_hits) > 20000:   # forget idle visitors
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > 300]:
                del _hits[k]
        return True


CALLSIGN = re.compile(r"^[A-Z0-9]{2,8}$")
HEXCODE = re.compile(r"^[0-9a-f]{6}$")
MAX_CACHE = 50000


def trim(cache):
    if len(cache) > MAX_CACHE:
        for k in list(cache)[: len(cache) - MAX_CACHE]:
            del cache[k]


class Handler(BaseHTTPRequestHandler):
    server_version = "IndiaFlightTracker/1.0"
    sys_version = ""
    timeout = 30

    def client_ip(self):
        # behind a host's proxy (Render etc.) the real visitor is the first X-Forwarded-For address
        fwd = self.headers.get("X-Forwarded-For")
        return fwd.split(",")[0].strip() if fwd else self.client_address[0]

    def send(self, code, body, ctype, raw_gz=None, cache="no-store", extra=None):
        use_gz = raw_gz is not None and "gzip" in (self.headers.get("Accept-Encoding") or "")
        data = raw_gz if use_gz else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        if use_gz:
            self.send_header("Content-Encoding", "gzip")
        if raw_gz is not None:
            self.send_header("Vary", "Accept-Encoding")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def send_json(self, obj, code=200):
        raw = json.dumps(obj, separators=(",", ":")).encode()
        self.send(code, raw, "application/json", gzip.compress(raw) if len(raw) > 1000 else None)

    def too_many(self):
        self.send(429, b'{"error":"too many requests, slow down"}', "application/json", extra={"Retry-After": "30"})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        path, ip = url.path, self.client_ip()
        parts = path.strip("/").split("/")

        if path == "/healthz":
            return self.send(200, b"ok", "text/plain")

        if path in ("/", "/index.html"):
            if not allowed(ip, "page"):
                return self.too_many()
            pg = page()
            if self.headers.get("If-None-Match") == pg["etag"]:
                self.send_response(304)
                self.send_header("ETag", pg["etag"])
                self.end_headers()
                return
            return self.send(200, pg["raw"], "text/html; charset=utf-8", pg["gz"], cache="no-cache",
                             extra={"ETag": pg["etag"]})

        if path == "/api/aircraft":
            if not allowed(ip, "aircraft"):
                return self.too_many()
            raw, gz = snapshot()
            return self.send(200, raw, "application/json", gz)

        if len(parts) == 3 and parts[0] == "api" and parts[1] in ("route", "info", "stands"):
            if not allowed(ip, "lookup"):
                return self.too_many()
            kind, arg = parts[1], urllib.parse.unquote(parts[2])
            if kind == "route":
                cs = arg.upper()
                if not CALLSIGN.match(cs):
                    return self.send_json({"route": None})
                result = lookup_route(cs)
                trim(route_cache)
                return self.send_json({"route": result})
            if kind == "info":
                hx = arg.lower()
                if not HEXCODE.match(hx):
                    return self.send_json({"info": None})
                result = lookup_info(hx)
                trim(info_cache)
                return self.send_json({"info": result})
            code = arg.upper()
            if code not in AIRPORTS:       # only our airports, at our coordinates
                return self.send_json({"stands": None})
            lat, lon, _ = AIRPORTS[code]
            return self.send_json({"stands": lookup_stands(code, lat, lon)})

        if path == "/favicon.ico":
            return self.send(204, b"", "image/x-icon", cache="max-age=86400")
        self.send(404, b"not found", "text/plain")   # nothing else is served (no source files, no .git)

    def log_message(self, *args):
        pass  # keep the console quiet


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    threading.Thread(target=poller, daemon=True).start()
    threading.Thread(target=route_filler, daemon=True).start()
    shown = "localhost" if HOST in ("127.0.0.1", "0.0.0.0") else HOST
    print(f"India Live Flight Tracker running at http://{shown}:{PORT}  (listening on {HOST})", flush=True)
    print("The first full scan of India takes about 20 seconds. Press Ctrl+C to stop.", flush=True)
    Server((HOST, PORT), Handler).serve_forever()
