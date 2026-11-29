#!/usr/bin/env python3
"""
ADS-B Pi feed dashboard - a single-file, standard-library-only web server.

    python3 server.py            # run on the Pi (reads config.json)
    python3 server.py --demo     # run anywhere with made-up data

It serves the dashboard on http://<pi>:8099/ and, in the background:
  * polls aircraft.json from readsb / dump1090-fa every few seconds
  * counts unique aircraft per hour and per day (SQLite, data/history.db)
  * checks every configured feed: systemd units, docker containers,
    live TCP connections to the aggregator, and local feeder status pages
  * reads basic Raspberry Pi health (temperature, CPU, memory, disk, uptime)
"""

import argparse
import json
import math
import os
import random
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from catalog import CATALOG, LOCAL_LINKS  # noqa: E402

CONFIG_PATH = os.environ.get("ADSB_DASH_CONFIG", os.path.join(HERE, "config.json"))
STATIC_DIR = os.path.join(HERE, "static")

DEFAULT_CONFIG = {
    "title": "ADS-B Pi",
    "bind": "0.0.0.0",
    "port": 8099,
    "poll_seconds": 10,
    "history_days": 90,
    "allow_web_settings": True,
    "lat": None,
    "lon": None,
    "aircraft_json": [
        "/run/readsb/aircraft.json",
        "/run/dump1090-fa/aircraft.json",
        "/run/adsb-feeder-ultrafeeder/readsb/aircraft.json",
        "/run/dump1090-mutability/aircraft.json",
        "/run/dump1090/aircraft.json",
        "http://127.0.0.1/tar1090/data/aircraft.json",
        "http://127.0.0.1/skyaware/data/aircraft.json",
        "http://127.0.0.1:8080/data/aircraft.json",
    ],
    "local_links": LOCAL_LINKS,
    # RPi-Monitor (https://github.com/XavierBerger/RPi-Monitor). Values defined in the
    # listed .conf files (e.g. your avionics.conf) are shown in their own section.
    "rpimonitor": {
        "enabled": True,
        "url": "auto",   # "auto" tries port 80 then 8888
        "confs": ["/etc/rpimonitor/template/avionics.conf"],
    },
    "feeds": [],
}


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #
def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH) as f:
            user = json.load(f)
        if isinstance(user.get("rpimonitor"), dict):
            user["rpimonitor"] = dict(DEFAULT_CONFIG["rpimonitor"], **user["rpimonitor"])
        cfg.update(user)
    # Built-in local links always come from catalog.py (so fixes there apply);
    # any extra links added to config.json are kept after them.
    builtin = set(l["url"] for l in LOCAL_LINKS)
    cfg["local_links"] = LOCAL_LINKS + [l for l in cfg.get("local_links", [])
                                        if isinstance(l, dict) and l.get("url") not in builtin]
    return cfg


def save_config(cfg):
    out = dict(cfg)
    builtin = set(l["url"] for l in LOCAL_LINKS)
    extra = [l for l in cfg.get("local_links", []) if l.get("url") not in builtin]
    if extra:
        out["local_links"] = extra
    else:
        out.pop("local_links", None)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(out, f, indent=2)
    os.replace(tmp, CONFIG_PATH)


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def read_text(path, default=None):
    try:
        with open(path) as f:
            return f.read()
    except Exception:
        return default


def fetch_json(src, timeout=3):
    """Read JSON from a local file path or an http(s) URL."""
    if src.startswith("http://") or src.startswith("https://"):
        with urllib.request.urlopen(src, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    with open(src) as f:
        return json.load(f)


def run(cmd, timeout=5):
    try:
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=timeout, universal_newlines=True)
        return out.stdout
    except Exception:
        return ""


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# --------------------------------------------------------------------------- #
# Raspberry Pi system info
# --------------------------------------------------------------------------- #
class System:
    def __init__(self):
        self._last_cpu = None
        self._throttle = (0, None)

    def _cpu_percent(self):
        line = (read_text("/proc/stat", "") or "").splitlines()
        if not line:
            return None
        parts = [int(x) for x in line[0].split()[1:]]
        idle, total = parts[3] + (parts[4] if len(parts) > 4 else 0), sum(parts)
        prev, self._last_cpu = self._last_cpu, (idle, total)
        if not prev or total == prev[1]:
            return None
        return round(100.0 * (1 - (idle - prev[0]) / float(total - prev[1])), 1)

    def _throttled(self):
        ts, val = self._throttle
        if time.time() - ts > 60:
            out = run(["vcgencmd", "get_throttled"]).strip()
            val = out.split("=")[-1] if "=" in out else None
            self._throttle = (time.time(), val)
        return val

    def snapshot(self):
        mem = {}
        for line in (read_text("/proc/meminfo", "") or "").splitlines():
            k, _, v = line.partition(":")
            mem[k] = int(v.split()[0]) * 1024 if v.strip() else 0
        total = mem.get("MemTotal", 0)
        avail = mem.get("MemAvailable", 0)
        disk = shutil.disk_usage("/")
        temp = read_text("/sys/class/thermal/thermal_zone0/temp")
        osr = {}
        for line in (read_text("/etc/os-release", "") or "").splitlines():
            k, _, v = line.partition("=")
            osr[k] = v.strip('"')
        uptime = read_text("/proc/uptime", "0 0").split()[0]
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            s.close()
        except Exception:
            ip = None
        return {
            "hostname": socket.gethostname(),
            "model": (read_text("/proc/device-tree/model", "") or "").strip("\x00\n") or None,
            "os": osr.get("PRETTY_NAME"),
            "kernel": os.uname().release,
            "ip": ip,
            "uptime_s": int(float(uptime)),
            "cpu_temp_c": round(int(temp) / 1000.0, 1) if temp else None,
            "cpu_percent": self._cpu_percent(),
            "cpu_count": os.cpu_count(),
            "load": list(os.getloadavg()),
            "mem_total": total,
            "mem_used": total - avail,
            "disk_total": disk.total,
            "disk_used": disk.used,
            "throttled": self._throttled(),
        }


# --------------------------------------------------------------------------- #
# Feed checks
# --------------------------------------------------------------------------- #
def systemd_units(units):
    """Return {unit: {load, active, sub, since_s}} for the given units."""
    units = sorted(set(u for u in units if u))
    if not units or not shutil.which("systemctl"):
        return {}
    out = run(["systemctl", "show", "--no-pager",
               "-p", "Id,LoadState,ActiveState,SubState,ActiveEnterTimestampMonotonic"]
              + [u if "." in u else u + ".service" for u in units])
    up = float(read_text("/proc/uptime", "0").split()[0])
    res, cur = {}, {}
    for line in out.splitlines() + [""]:
        if not line.strip():
            if cur.get("Id"):
                name = cur["Id"].replace(".service", "")
                mono = int(cur.get("ActiveEnterTimestampMonotonic", "0") or 0)
                res[name] = {
                    "load": cur.get("LoadState"),
                    "active": cur.get("ActiveState"),
                    "sub": cur.get("SubState"),
                    "since_s": int(up - mono / 1e6) if mono and cur.get("ActiveState") == "active" else None,
                }
            cur = {}
            continue
        k, _, v = line.partition("=")
        cur[k] = v
    return res


def docker_containers():
    if not shutil.which("docker"):
        return {}
    out = run(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}"])
    res = {}
    for line in out.splitlines():
        p = line.split("\t")
        if len(p) >= 3:
            res[p[0]] = {"state": p[1], "status": p[2]}
    return res


def established_remotes():
    """Set of (ip, port) for ESTABLISHED TCP connections (IPv4 and IPv6)."""
    remotes = set()
    for path, v6 in (("/proc/net/tcp", False), ("/proc/net/tcp6", True)):
        for line in (read_text(path, "") or "").splitlines()[1:]:
            parts = line.split()
            if len(parts) < 4 or parts[3] != "01":
                continue
            addr, port = parts[2].split(":")
            port = int(port, 16)
            raw = bytes.fromhex(addr)
            if not v6:
                ip = socket.inet_ntop(socket.AF_INET, raw[::-1])
            else:
                # /proc stores IPv6 as four little-endian 32-bit words
                b = b"".join(raw[i:i + 4][::-1] for i in range(0, 16, 4))
                ip = socket.inet_ntop(socket.AF_INET6, b)
                if ip.startswith("::ffff:"):
                    ip = ip[7:]
            remotes.add((ip, port))
    return remotes


def probe_local_links(links):
    """Return the local links whose probe URL answers (deduplicated by label)."""
    out, labels = [], set()
    for l in links:
        if l.get("label") in labels:
            continue
        probe = l.get("probe")
        if probe:
            try:
                with urllib.request.urlopen(probe, timeout=2) as r:
                    body = r.read(8192).decode("utf-8", "replace")
            except Exception:
                continue
            if l.get("expect") and l["expect"].lower() not in body.lower():
                continue
        out.append({"label": l["label"], "url": l["url"]})
        labels.add(l["label"])
    return out


class Resolver:
    def __init__(self):
        self.cache = {}

    def ips(self, host):
        ts, ips = self.cache.get(host, (0, set()))
        if time.time() - ts > 600:
            try:
                ips = set(a[4][0] for a in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP))
            except Exception:
                pass  # keep stale answer
            self.cache[host] = (time.time(), ips)
        return ips


def integration_piaware():
    for src in ("/run/piaware/status.json", "http://127.0.0.1/status.json",
                "http://127.0.0.1/skyaware/data/status.json"):
        try:
            d = fetch_json(src, timeout=2)
        except Exception:
            continue
        info = {"items": []}
        for k, label in (("piaware", "PiAware"), ("adept", "FlightAware link"),
                         ("mlat", "MLAT"), ("radio", "Radio")):
            if isinstance(d.get(k), dict):
                info["items"].append({"label": label, "status": d[k].get("status"),
                                      "message": d[k].get("message")})
        if d.get("site_url"):
            info["site_url"] = d["site_url"]
        if d.get("piaware_version"):
            info["version"] = d["piaware_version"]
        return info
    return None


def integration_fr24():
    try:
        d = fetch_json("http://127.0.0.1:8754/monitor.json", timeout=2)
    except Exception:
        return None
    metrics = []

    def add(label, key):
        if d.get(key) not in (None, ""):
            metrics.append({"label": label, "value": d[key]})

    add("Radar", "feed_alias")
    add("Feed", "feed_status")
    add("Aircraft tracked", "feed_num_ac_tracked")
    add("ADS-B", "feed_num_ac_adsb_tracked")
    add("Non-ADS-B", "feed_num_ac_non_adsb_tracked")
    add("MLAT", "mlat-ok")
    add("Receiver", "last_rx_connect_status")
    add("Mode", "feed_current_mode")
    add("Version", "build_version")
    ok = str(d.get("feed_status", "")).lower() in ("connected", "ok")
    # NB: monitor.json also contains the private sharing key (fr24key) - never pass it on.
    return {"metrics": metrics, "ok": ok, "alias": d.get("feed_alias"),
            "radar_id": d.get("feed_legacy_id")}


def integration_pfclient():
    try:
        with urllib.request.urlopen("http://127.0.0.1:30053/", timeout=2) as r:
            r.read(256)
        return {"metrics": [{"label": "Local client", "value": "responding"}], "ok": True}
    except Exception:
        return {"metrics": [{"label": "Local client", "value": "not responding"}], "ok": False}


INTEGRATIONS = {"piaware": integration_piaware, "fr24": integration_fr24,
                "pfclient": integration_pfclient}


def check_feeds(feeds, resolver):
    enabled = [f for f in feeds if f.get("enabled", True)]
    units = systemd_units([u for f in enabled for u in f.get("services", [])])
    containers = docker_containers() if any(f.get("containers") for f in enabled) else {}
    remotes = established_remotes()
    remote_ips = {}
    for ip, port in remotes:
        remote_ips.setdefault(port, set()).add(ip)

    results = []
    for f in enabled:
        checks, good, bad = [], 0, 0
        for u in f.get("services", []):
            st = units.get(u)
            if not st or st.get("load") == "not-found":
                continue
            ok = st["active"] == "active"
            good, bad = good + ok, bad + (not ok)
            checks.append({"kind": "service", "name": u, "ok": ok,
                           "state": st["active"] + ("/" + st["sub"] if st.get("sub") else ""),
                           "since_s": st.get("since_s")})
        for c in f.get("containers", []):
            st = containers.get(c)
            if not st:
                continue
            ok = st["state"] == "running"
            good, bad = good + ok, bad + (not ok)
            checks.append({"kind": "container", "name": c, "ok": ok, "state": st["status"]})
        for ep in f.get("connections", []):
            host, _, port = ep.rpartition(":")
            try:
                port = int(port)
            except ValueError:
                continue
            if host in ("*", ""):
                ok = bool(remote_ips.get(port))
            else:
                ok = bool(resolver.ips(host) & remote_ips.get(port, set()))
            checks.append({"kind": "connection", "name": ep, "ok": ok,
                           "state": "connected" if ok else "no connection"})
        extra = None
        integ = INTEGRATIONS.get(f.get("integration") or "")
        if integ:
            try:
                extra = integ()
            except Exception:
                extra = None

        # Overall status: a service/container that is down is an error;
        # otherwise missing connections or integration complaints are warnings.
        conns = [c for c in checks if c["kind"] == "connection"]
        if bad:
            status = "down" if good == 0 else "warn"
        elif good or (conns and any(c["ok"] for c in conns)) or (extra and extra.get("ok")):
            status = "ok"
            if conns and not any(c["ok"] for c in conns):
                status = "warn"
            if extra and extra.get("ok") is False:
                status = "warn"
            if extra and extra.get("items"):
                cols = [i.get("status") for i in extra["items"]]
                if "red" in cols:
                    status = "down" if cols[0] == "red" else "warn"
                elif "amber" in cols and status == "ok":
                    status = "warn"
        else:
            status = "unknown"
        results.append({"key": f.get("key"), "name": f.get("name"), "status": status,
                        "checks": checks, "extra": extra})
    return results


# --------------------------------------------------------------------------- #
# Traffic & history
# --------------------------------------------------------------------------- #
class History:
    """Unique aircraft per hour/day, stored in SQLite with in-memory buffering
    for the current hour so the SD card only sees a write every few minutes."""

    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS seen (hour INTEGER, hex TEXT, "
                            "PRIMARY KEY (hour, hex)) WITHOUT ROWID")
            self.db.execute("CREATE TABLE IF NOT EXISTS hourly (hour INTEGER PRIMARY KEY, "
                            "peak INTEGER, messages INTEGER, max_range_km REAL)")
        self.hour = None
        self.hexes, self.peak, self.msgs, self.range = set(), 0, 0, 0.0
        self.last_flush = time.time()

    def add(self, hexes, now_count, new_msgs, max_range, now=None):
        now = now or time.time()
        hour = int(now // 3600 * 3600)
        with self.lock:
            if self.hour is not None and hour != self.hour:
                self._flush()
                self.hexes, self.peak, self.msgs, self.range = set(), 0, 0, 0.0
            if self.hour != hour:
                self.hour = hour
                row = self.db.execute("SELECT peak, messages, max_range_km FROM hourly WHERE hour=?",
                                      (hour,)).fetchone()
                if row:
                    self.peak, self.msgs, self.range = row[0] or 0, row[1] or 0, row[2] or 0.0
            self.hexes.update(hexes)
            self.peak = max(self.peak, now_count)
            self.msgs += max(0, new_msgs)
            self.range = max(self.range, max_range or 0.0)
            if time.time() - self.last_flush > 300:
                self._flush()

    def _flush(self):
        if self.hour is None:
            return
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO seen VALUES (?, ?)",
                                [(self.hour, h) for h in self.hexes])
            self.db.execute("INSERT OR REPLACE INTO hourly VALUES (?, ?, ?, ?)",
                            (self.hour, self.peak, self.msgs, self.range))
        self.last_flush = time.time()

    def flush(self):
        with self.lock:
            self._flush()

    def prune(self, days):
        cutoff = int(time.time() - days * 86400)
        with self.lock, self.db:
            self.db.execute("DELETE FROM seen WHERE hour < ?", (cutoff,))
            self.db.execute("DELETE FROM hourly WHERE hour < ?", (cutoff,))

    def summary(self, hours=24, days=30):
        now = time.time()
        cur = int(now // 3600 * 3600)
        lt = time.localtime(now)
        midnight = int(time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1)))
        with self.lock:
            self._flush()
            db = self.db
            per_hour = dict(db.execute(
                "SELECT hour, COUNT(*) FROM seen WHERE hour >= ? GROUP BY hour",
                (cur - (hours - 1) * 3600,)).fetchall())
            hourly = {r[0]: r[1:] for r in db.execute(
                "SELECT hour, peak, messages, max_range_km FROM hourly WHERE hour >= ?",
                (cur - (hours - 1) * 3600,))}
            hour_rows = []
            for h in range(cur - (hours - 1) * 3600, cur + 1, 3600):
                p, m, r = hourly.get(h, (0, 0, 0))
                hour_rows.append({"t": h, "unique": per_hour.get(h, 0), "peak": p or 0,
                                  "messages": m or 0, "max_range_km": round(r or 0, 1)})

            day_rows = []
            for d in range(days - 1, -1, -1):
                lt0 = time.localtime(midnight - d * 86400 + 43200)  # noon avoids DST edges
                start = int(time.mktime((lt0.tm_year, lt0.tm_mon, lt0.tm_mday, 0, 0, 0, 0, 0, -1)))
                end = int(time.mktime((lt0.tm_year, lt0.tm_mon, lt0.tm_mday, 23, 59, 59, 0, 0, -1)))
                n = db.execute("SELECT COUNT(DISTINCT hex) FROM seen WHERE hour BETWEEN ? AND ?",
                               (start, end)).fetchone()[0]
                peak = db.execute("SELECT MAX(peak), SUM(messages), MAX(max_range_km) FROM hourly "
                                  "WHERE hour BETWEEN ? AND ?", (start, end)).fetchone()
                day_rows.append({"t": start, "unique": n, "peak": peak[0] or 0,
                                 "messages": peak[1] or 0, "max_range_km": round(peak[2] or 0, 1)})
        return {"hours": hour_rows, "days": day_rows}


class Traffic:
    def __init__(self, cfg, history):
        self.cfg, self.history = cfg, history
        self.source = None
        self.last_msgs = None
        self.last_ts = None
        self.snapshot = {"ok": False, "error": "waiting for first poll"}
        self.rx_pos = (cfg.get("lat"), cfg.get("lon"))

    def _receiver_pos(self):
        if self.cfg.get("lat") is not None and self.cfg.get("lon") is not None:
            return self.cfg["lat"], self.cfg["lon"]
        if self.source and self.rx_pos[0] is None:
            src = self.source.replace("aircraft.json", "receiver.json")
            try:
                r = fetch_json(src)
                if r.get("lat") is not None:
                    self.rx_pos = (r["lat"], r["lon"])
            except Exception:
                pass
        return self.rx_pos

    def poll(self):
        data, err = None, None
        candidates = [self.source] if self.source else []
        candidates += [s for s in self.cfg.get("aircraft_json", []) if s != self.source]
        for src in candidates:
            try:
                data = fetch_json(src)
                self.source = src
                break
            except Exception as e:
                err = "%s: %s" % (src, e)
        if data is None:
            self.source = None
            self.snapshot = {"ok": False, "error": "No aircraft.json found (last: %s)" % err}
            return
        now = data.get("now", time.time())
        ac = [a for a in data.get("aircraft", []) if a.get("seen", 0) < 60 and a.get("hex")]
        lat, lon = self._receiver_pos()
        with_pos, rng, mlat = 0, 0.0, 0
        for a in ac:
            if a.get("lat") is not None and a.get("seen_pos", 0) < 60:
                with_pos += 1
                if lat is not None:
                    rng = max(rng, haversine_km(lat, lon, a["lat"], a["lon"]))
            if "lat" in (a.get("mlat") or []):
                mlat += 1
        msgs = data.get("messages", 0)
        rate = None
        new = 0
        if self.last_msgs is not None and msgs >= self.last_msgs and now > self.last_ts:
            new = msgs - self.last_msgs
            rate = round(new / (now - self.last_ts), 1)
        self.last_msgs, self.last_ts = msgs, now
        self.history.add([a["hex"].lower() for a in ac], len(ac), new, rng)
        self.snapshot = {
            "ok": True, "source": self.source, "aircraft": len(ac), "with_position": with_pos,
            "mlat": mlat, "messages_per_s": rate, "range_km": round(rng, 1),
            "lat": lat, "lon": lon, "updated": now,
        }



# --------------------------------------------------------------------------- #
# RPi-Monitor (avionics.conf)
# --------------------------------------------------------------------------- #
import re  # noqa: E402

_HTML = re.compile(r"<[^>]+>")


def _clean_label(text):
    t = _HTML.sub("", text or "").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", t).strip(" :=-|,")


def _split_args(s):
    """Split the argument list of a JS call on top-level commas."""
    out, cur, q, depth = [], "", None, 0
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
            continue
        if ch in "'\"":
            q = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
            continue
        cur += ch
    out.append(cur.strip())
    return out


def _unquote(s):
    s = s.strip()
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"" else s


def _line_label(expr):
    """Best label for a status line: the first table cell, else the text
    just before the first data.<key>."""
    m = re.search(r"<td[^>]*>(.*?)</td>", expr, re.S)
    if m and _clean_label(m.group(1)):
        return _clean_label(m.group(1))
    first = re.search(r"data\.\w+", expr)
    lits = re.findall(r"(['\"])(.*?)\1", expr[:first.start()] if first else expr)
    return _clean_label(lits[-1][1]) if lits else ""


def parse_rpimonitor_conf(text):
    """Pull the value names and the status-page layout out of an RPi-Monitor
    template (e.g. avionics.conf).

    Returns [{title, rows: [{label, values: [{key, rules}]}]}] where rules come
    from RPi-Monitor's Label(data.x, "==8080", "active", "success") calls so the
    dashboard can show the same green/red badges RPi-Monitor does."""
    names, titles, lines = [], {}, {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        if re.match(r"(?:dynamic|static)\.\d+\.name$", k):
            names += [n.strip() for n in v.split(",") if n.strip()]
            continue
        m = re.match(r"web\.status\.(\d+)\.content\.(\d+)\.(name|title)$", k)
        if m:
            titles[(int(m.group(1)), int(m.group(2)))] = _clean_label(_unquote(v))
            continue
        m = re.match(r"web\.status\.(\d+)\.content\.(\d+)\.line\.(\d+)$", k)
        if m:
            lines.setdefault((int(m.group(1)), int(m.group(2))), []).append((int(m.group(3)), v))

    groups, used = [], set()
    for blk in sorted(set(titles) | set(lines)):
        rows = []
        for _, expr in sorted(lines.get(blk, [])):
            keys = []
            for m in re.finditer(r"data\.(\w+)", expr):
                if m.group(1) not in keys:
                    keys.append(m.group(1))
            label = _line_label(expr)
            if not keys:
                # A row with no live value (e.g. a feed RPi-Monitor only links to)
                if "<td" in expr and label:
                    rows.append({"label": label, "values": []})
                continue
            values = []
            for key in keys:
                rules = []
                for lm in re.finditer(r"Label\(\s*data\.%s\s*,(.*?)\)" % re.escape(key), expr):
                    a = _split_args(lm.group(1))
                    if len(a) >= 2:
                        rules.append({"cond": _unquote(a[0]), "text": _unquote(a[1]),
                                      "cls": _unquote(a[2]) if len(a) > 2 else ""})
                values.append({"key": key, "rules": rules})
                used.add(key)
            rows.append({"label": label or keys[0].replace("_", " ").capitalize(), "values": values})
        if rows:
            groups.append({"title": titles.get(blk) or "RPi-Monitor", "rows": rows})
    rest = [n for n in names if n not in used]
    if rest:
        groups.append({"title": "Other values" if groups else "Avionics",
                       "rows": [{"label": n.replace("_", " ").capitalize(),
                                 "values": [{"key": n, "rules": []}]} for n in rest]})
    return groups


def _rule_matches(value, cond):
    """Evaluate an RPi-Monitor Label condition such as ==8080 or !='active'."""
    m = re.match(r"\s*(==|!=|>=|<=|>|<)\s*(.*)$", cond or "")
    if not m:
        return False
    op, rhs = m.group(1), _unquote(m.group(2))
    lhs = "" if value is None else str(value).strip()
    try:
        a, b = float(lhs), float(rhs)
    except ValueError:
        a, b = lhs, rhs
        if op in (">", "<", ">=", "<="):
            return False
    return {"==": a == b, "!=": a != b, ">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]


def render_rpimonitor(groups, data):
    out = []
    for g in groups:
        rows = []
        for r in g["rows"]:
            vals = []
            for v in r["values"]:
                val = data.get(v["key"])
                badge = None
                for rule in v["rules"]:
                    if _rule_matches(val, rule["cond"]):
                        badge = {"text": rule["text"], "cls": rule["cls"]}
                        break
                vals.append({"key": v["key"], "value": val, "badge": badge,
                             "missing": v["key"] not in data})
            if r["values"] and all(v["missing"] for v in vals):
                continue
            rows.append({"label": r["label"], "values": vals})
        if rows:
            out.append({"title": g["title"], "rows": rows})
    return out


class RPiMonitor:
    CANDIDATES = ["http://127.0.0.1/", "http://127.0.0.1:8888/"]

    def __init__(self, cfg):
        self.cfg = cfg.get("rpimonitor") or {}
        self._layout = (None, [])
        self.base = None

    def layout(self):
        sig = []
        for path in self.cfg.get("confs", []):
            try:
                sig.append((path, os.path.getmtime(path)))
            except OSError:
                continue
        if sig != self._layout[0]:
            groups = []
            for path, _ in sig:
                groups += parse_rpimonitor_conf(read_text(path, "") or "")
            self._layout = (sig, groups)
        return self._layout[1]

    def _fetch(self, base):
        d = fetch_json(base + "dynamic.json", timeout=3)
        if not isinstance(d, dict):
            raise ValueError("not RPi-Monitor")
        return d

    def snapshot(self):
        if not self.cfg.get("enabled", True):
            return None
        # Only show the section when there's an avionics.conf (or other listed conf)
        # to display - plain RPi-Monitor stats are already covered elsewhere.
        if not any(os.path.exists(p) for p in self.cfg.get("confs", [])):
            return None
        url = self.cfg.get("url") or "auto"
        cands = ([url.rstrip("/") + "/"] if url != "auto" else []) + self.CANDIDATES
        if self.base:
            cands = [self.base] + [c for c in cands if c != self.base]
        data, err = None, None
        for base in cands:
            try:
                data = self._fetch(base)
                self.base = base
                break
            except Exception as e:
                err = e
        if data is None:
            self.base = None
            return {"ok": False, "groups": [],
                    "error": "RPi-Monitor not found (tried %s): %s" % (", ".join(cands), err)}
        try:
            static = fetch_json(self.base + "static.json", timeout=3)
            if isinstance(static, dict):
                data = dict(static, **data)
        except Exception:
            pass
        port = urlparse(self.base).port
        return {"ok": True, "groups": render_rpimonitor(self.layout(), data),
                "has_conf": bool(self._layout[1]), "port": port,
                "confs": [p for p in self.cfg.get("confs", []) if os.path.exists(p)]}


_PLACEHOLDER = re.compile(r"your|username|example|xxxx|^0{8}-", re.I)


def scan_confs_for_ids(paths):
    """Find feed IDs/usernames inside RPi-Monitor confs (used by setup.py)."""
    text = "\n".join(read_text(p, "") or "" for p in paths)
    found = {}
    for key, t in CATALOG.items():
        for field, pats in (("id", t.get("id_patterns", [])), ("user", t.get("user_patterns", []))):
            for pat in pats:
                vals = [v for v in re.findall(pat, text) if not _PLACEHOLDER.search(v)]
                if vals:
                    found.setdefault(key, {})[field] = vals[0]
                    break
    return found

# --------------------------------------------------------------------------- #
# State & background loop
# --------------------------------------------------------------------------- #
class State:
    def __init__(self, cfg, demo=False):
        self.cfg = cfg
        self.demo = demo
        self.lock = threading.Lock()
        self.history = _demo_history() if demo else History(os.path.join(HERE, "data", "history.db"))
        self.traffic = Traffic(cfg, self.history)
        self.system = System()
        self.resolver = Resolver()
        cfg["rpimonitor"] = dict(DEFAULT_CONFIG["rpimonitor"], **(cfg.get("rpimonitor") or {}))
        self.rpimon = RPiMonitor(cfg)
        self.feeds = []
        self.sys = {}
        self.rpimon_snap = None
        self.local_links = [] if not demo else [
            {"label": l["label"], "url": l["url"]} for l in cfg.get("local_links", [])
            if ":8888" not in l["url"] and "1090/" not in l["url"]]

    def loop(self):
        last_prune = last_links = 0
        while True:
            t0 = time.time()
            try:
                if self.demo:
                    self.feeds, self.sys, self.traffic.snapshot = _demo_snapshot(self.cfg)
                    self.rpimon_snap = _demo_rpimonitor() if self.cfg["rpimonitor"].get("enabled", True) else None
                else:
                    self.traffic.poll()
                    self.sys = self.system.snapshot()
                    self.feeds = check_feeds(self.cfg.get("feeds", []), self.resolver)
                    self.rpimon_snap = self.rpimon.snapshot()
                    # Re-probe every 10 min, or every minute while a page is missing
                    # (e.g. RPi-Monitor was restarting when we last looked).
                    wanted = set(l.get("label") for l in self.cfg.get("local_links", []))
                    found = set(l["label"] for l in self.local_links)
                    if time.time() - last_links > (600 if wanted <= found else 60):
                        self.local_links = probe_local_links(self.cfg.get("local_links", []))
                        last_links = time.time()
                    if time.time() - last_prune > 86400:
                        self.history.prune(self.cfg.get("history_days", 90))
                        last_prune = time.time()
            except Exception as e:  # never let the poller die
                print("poll error:", e, file=sys.stderr)
            time.sleep(max(1, self.cfg.get("poll_seconds", 10) - (time.time() - t0)))

    def status(self):
        today = self.history.summary(hours=1, days=1)
        return {
            "title": self.cfg.get("title"),
            "demo": self.demo,
            "time": time.time(),
            "system": self.sys,
            "traffic": self.traffic.snapshot,
            "this_hour": today["hours"][-1],
            "today": today["days"][-1],
            "feeds": self.feeds,
            "rpimonitor": self.rpimon_snap,
            "local_links": self.local_links,
        }


# --------------------------------------------------------------------------- #
# Demo data (for trying the dashboard away from the Pi)
# --------------------------------------------------------------------------- #
def _demo_history():
    db = sqlite3.connect(":memory:", check_same_thread=False)
    h = History.__new__(History)
    h.db, h.lock = db, threading.Lock()
    with db:
        db.execute("CREATE TABLE seen (hour INTEGER, hex TEXT, PRIMARY KEY (hour, hex)) WITHOUT ROWID")
        db.execute("CREATE TABLE hourly (hour INTEGER PRIMARY KEY, peak INTEGER, messages INTEGER, "
                   "max_range_km REAL)")
    rnd = random.Random(7)
    pool = ["%06x" % rnd.randrange(0x400000, 0x4fffff) for _ in range(6000)]
    now = int(time.time() // 3600 * 3600)
    rows, hrs = [], []
    for i in range(30 * 24, 0, -1):
        hour = now - i * 3600
        lh = time.localtime(hour).tm_hour
        shape = max(0.08, math.sin(math.pi * max(0, lh - 4) / 20.0)) if 4 <= lh <= 23 else 0.08
        n = int((170 + rnd.randint(-25, 25)) * shape * (0.85 if time.localtime(hour).tm_wday >= 5 else 1))
        for hx in rnd.sample(pool, n):
            rows.append((hour, hx))
        hrs.append((hour, int(n * 0.35), n * 4200, 180 + rnd.random() * 160))
    with db:
        db.executemany("INSERT OR IGNORE INTO seen VALUES (?,?)", rows)
        db.executemany("INSERT INTO hourly VALUES (?,?,?,?)", hrs)
    h.hour, h.hexes, h.peak, h.msgs, h.range = now, set(rnd.sample(pool, 92)), 61, 260000, 287.0
    h.last_flush = time.time()
    return h


def _demo_snapshot(cfg):
    rnd = random.Random()
    feeds = []
    for f in cfg.get("feeds", []):
        if not f.get("enabled", True):
            continue
        st = "ok"
        checks = [{"kind": "service", "name": s, "ok": True, "state": "active/running",
                   "since_s": 86400 * 6 + 3600 * 5} for s in f.get("services", [])[:2]]
        checks += [{"kind": "connection", "name": c, "ok": True, "state": "connected"}
                   for c in f.get("connections", [])]
        extra = None
        if f.get("integration") == "fr24":
            extra = {"ok": True, "metrics": [
                {"label": "Radar", "value": "T-EGLF123"}, {"label": "Feed", "value": "connected"},
                {"label": "Aircraft tracked", "value": rnd.randint(55, 70)},
                {"label": "MLAT", "value": "yes"}]}
        if f.get("integration") == "piaware":
            extra = {"items": [
                {"label": "PiAware", "status": "green", "message": "PiAware 9.0 is running"},
                {"label": "FlightAware link", "status": "green", "message": "Connected to FlightAware"},
                {"label": "MLAT", "status": "green", "message": "Multilateration synchronized"},
                {"label": "Radio", "status": "green", "message": "Received Mode S data recently"}]}
        if f.get("key") == "airnavradar":
            st = "warn"
            checks[0]["ok"] = True
            if len(checks) < 2:
                checks.append({"kind": "service", "name": "rbfeeder-mlat", "ok": False,
                               "state": "activating/auto-restart"})
        feeds.append({"key": f.get("key"), "name": f.get("name"), "status": st,
                      "checks": checks, "extra": extra})
    sysinfo = {
        "hostname": "adsb-pi", "model": "Raspberry Pi 4 Model B Rev 1.4",
        "os": "Debian GNU/Linux 12 (bookworm)", "kernel": "6.6.51+rpt-rpi-v8",
        "ip": "192.168.1.27", "uptime_s": 86400 * 6 + 3600 * 5 + 1200,
        "cpu_temp_c": round(51 + rnd.random() * 3, 1), "cpu_percent": round(14 + rnd.random() * 8, 1),
        "cpu_count": 4, "load": [0.42, 0.51, 0.48],
        "mem_total": 4 * 1024 ** 3, "mem_used": int(1.1 * 1024 ** 3),
        "disk_total": 29 * 1024 ** 3, "disk_used": int(7.8 * 1024 ** 3), "throttled": "0x0",
    }
    traffic = {"ok": True, "source": "/run/readsb/aircraft.json", "aircraft": rnd.randint(58, 66),
               "with_position": rnd.randint(44, 50), "mlat": rnd.randint(3, 6),
               "messages_per_s": round(780 + rnd.random() * 90, 1), "range_km": 287.4,
               "lat": 51.47, "lon": -0.45, "updated": time.time()}
    return feeds, sysinfo, traffic


DEMO_AVIONICS_CONF = r"""
dynamic.20.name=dump1090
dynamic.20.source=netstat -nlt
dynamic.20.regexp=tcp .*:(8080).*LISTEN

dynamic.21.name=fr24
dynamic.21.source=netstat -nlt
dynamic.21.regexp=tcp .*:(8754).*LISTEN

dynamic.22.name=adsbexchange
dynamic.22.source=systemctl is-active adsbexchange-feed
dynamic.22.regexp=(.*)

dynamic.23.name=airplaneslive
dynamic.23.source=systemctl is-active airplaneslive-feed
dynamic.23.regexp=(.*)

dynamic.24.name=rbfeeder
dynamic.24.source=systemctl is-active rbfeeder
dynamic.24.regexp=(.*)

static.20.name=dump1090ver
static.20.source=dump1090-fa --help 2>&1
static.20.regexp=dump1090-fa (\S*)

static.21.name=fr24ver
static.21.source=fr24feed --help 2>&1
static.21.regexp=Version: (\S*)

static.22.name=rbfeederver
static.22.source=rbfeeder --help 2>&1 | grep "Version "
static.22.regexp=Version (\S*)

web.status.1.content.3.title="Avionics - Feeder Status"
web.status.1.content.3.icon=daemons.png
web.status.1.content.3.line.1="<table class='table'><thead><tr><th>Service</th><th>Raw Feed / Local</th><th>Status</th><th>Version</th><th>Online Stats Page</th></tr></thead><tbody>"

web.status.1.content.3.line.2="<tr>"
web.status.1.content.3.line.3="<td><a href='https://flightaware.com/adsb/piaware/' target=_blank>FlightAware (dump1090-fa)</a></td><td><a href='http://127.0.0.1:8080/' target=_blank>SkyAware Map</a></td><td>"+Label(data.dump1090,"==8080","active","success")+Label(data.dump1090,"!=8080","inactive","danger")+"</td><td>"+data.dump1090ver+"</td><td><a href='https://flightaware.com/adsb/stats/user/YOUR_USERNAME' target=_blank>FlightAware Stats</a></td>"
web.status.1.content.3.line.4="</tr>"

web.status.1.content.3.line.5="<tr>"
web.status.1.content.3.line.6="<td><a href='https://www.flightradar24.com/' target=_blank>FlightRadar24</a></td><td><a href='http://127.0.0.1:8754' target=_blank>Local Status</a></td><td>"+Label(data.fr24,"==8754","active","success")+Label(data.fr24,"!=8754","inactive","danger")+"</td><td>"+data.fr24ver+"</td><td><a href='https://www.flightradar24.com/account/data-sharing' target=_blank>FR24 My Data Sharing</a></td>"
web.status.1.content.3.line.7="</tr>"

web.status.1.content.3.line.8="<tr>"
web.status.1.content.3.line.9="<td><a href='https://www.adsbexchange.com/' target=_blank>ADS-B Exchange</a></td><td>n/a</td><td>"+Label(data.adsbexchange,"=='active'","active","success")+Label(data.adsbexchange,"!='active'","inactive","danger")+"</td><td>n/a</td><td><a href='https://www.adsbexchange.com/myip/' target=_blank>My Feed Status</a></td>"
web.status.1.content.3.line.10="</tr>"

web.status.1.content.3.line.11="<tr>"
web.status.1.content.3.line.12="<td><a href='https://airplanes.live/' target=_blank>airplanes.live</a></td><td>n/a</td><td>"+Label(data.airplaneslive,"=='active'","active","success")+Label(data.airplaneslive,"!='active'","inactive","danger")+"</td><td>n/a</td><td><a href='https://airplanes.live/myfeed' target=_blank>My Feed Status</a></td>"
web.status.1.content.3.line.13="</tr>"

web.status.1.content.3.line.14="<tr>"
web.status.1.content.3.line.15="<td><a href='https://www.airnavradar.com/' target=_blank>AirNav Radar</a></td><td>n/a</td><td>"+Label(data.rbfeeder,"=='active'","active","success")+Label(data.rbfeeder,"!='active'","inactive","danger")+"</td><td>"+data.rbfeederver+"</td><td><a href='https://www.airnavradar.com/coverage-map/stations' target=_blank>Station Status</a></td>"
web.status.1.content.3.line.16="</tr>"

web.status.1.content.3.line.17="<tr>"
web.status.1.content.3.line.18="<td><a href='https://www.planespotters.net/' target=_blank>Planespotters.net</a></td><td>n/a</td><td>-</td><td>n/a</td><td><a href='https://www.planespotters.net/feed/status/00000000-0000-4000-8000-000000000000' target=_blank>Feed Status</a></td>"
web.status.1.content.3.line.19="</tr>"

web.status.1.content.3.line.20="</tbody></table>"
"""


def _demo_rpimonitor():
    vals = {"dump1090": "8080", "fr24": "8754", "adsbexchange": "active", "airplaneslive": "active",
            "rbfeeder": "active", "dump1090ver": "11.1~bpo12+1", "fr24ver": "1.0.57-1",
            "rbfeederver": "1.0.10"}
    return {"ok": True, "groups": render_rpimonitor(parse_rpimonitor_conf(DEMO_AVIONICS_CONF), vals),
            "has_conf": True, "port": None, "confs": ["/etc/rpimonitor/template/avionics.conf"]}


def demo_config():
    from catalog import new_feed_from_template
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["title"] = "ADS-B Pi (demo)"
    cfg["lat"], cfg["lon"] = 51.47, -0.45
    ids = {"adsbexchange": "1b2c3d4e-0000-4a5b-8c9d-0e1f2a3b4c5d",
           "airplaneslive": "9f8e7d6c-0000-4b5a-9c8d-7e6f5a4b3c2d",
           "flightaware": "123456", "flightradar24": "45678",
           "airnavradar": "EXTRPI012345", "opensky": "",
           "planespotters": "00000000-0000-4000-8000-000000000000"}
    for k in ids:
        f = new_feed_from_template(k)
        f["id"] = ids[k]
        if k == "flightaware":
            f["user"] = "myusername"
        cfg["feeds"].append(f)
    return cfg


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
        ".ico": "image/x-icon", ".json": "application/json"}


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        server_version = "adsb-dashboard/1.0"

        def log_message(self, fmt, *args):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/api/status":
                return self._json(state.status())
            if path == "/api/history":
                return self._json(state.history.summary(hours=48, days=30))
            if path == "/api/config":
                return self._json({"config": state.cfg, "catalog": CATALOG,
                                   "editable": bool(state.cfg.get("allow_web_settings", True))})
            if path == "/":
                path = "/index.html"
            full = os.path.normpath(os.path.join(STATIC_DIR, path.lstrip("/")))
            if not full.startswith(STATIC_DIR) or not os.path.isfile(full):
                return self._json({"error": "not found"}, 404)
            with open(full, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", MIME.get(os.path.splitext(full)[1], "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if urlparse(self.path).path != "/api/config":
                return self._json({"error": "not found"}, 404)
            if not state.cfg.get("allow_web_settings", True):
                return self._json({"error": "Web settings are disabled in config.json"}, 403)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                incoming = json.loads(self.rfile.read(min(n, 1_000_000)).decode())
                feeds = incoming.get("feeds")
                if not isinstance(feeds, list):
                    raise ValueError("feeds must be a list")
                clean = []
                for f in feeds:
                    clean.append({
                        "key": str(f.get("key") or "custom"),
                        "name": str(f.get("name") or "Unnamed feed")[:80],
                        "enabled": bool(f.get("enabled", True)),
                        "color": str(f.get("color") or "#257de0")[:9],
                        "id": str(f.get("id") or "").strip()[:200],
                        "user": str(f.get("user") or "").strip()[:100],
                        "services": [str(s).strip() for s in f.get("services", []) if str(s).strip()][:10],
                        "containers": [str(s).strip() for s in f.get("containers", []) if str(s).strip()][:10],
                        "connections": [str(s).strip() for s in f.get("connections", []) if str(s).strip()][:10],
                        "integration": str(f.get("integration") or ""),
                        "links": {str(k)[:40]: str(v)[:500] for k, v in (f.get("links") or {}).items()
                                  if str(v).startswith(("http://", "https://"))},
                        "notes": str(f.get("notes") or "")[:500],
                    })
                with state.lock:
                    state.cfg["feeds"] = clean
                    if "title" in incoming:
                        state.cfg["title"] = str(incoming["title"])[:60]
                    if "rpimonitor_enabled" in incoming:
                        state.cfg.setdefault("rpimonitor", {})["enabled"] = bool(incoming["rpimonitor_enabled"])
                        if not incoming["rpimonitor_enabled"]:
                            state.rpimon_snap = None
                        else:
                            state.rpimon_snap = _demo_rpimonitor() if state.demo else state.rpimon.snapshot()
                    if not state.demo:
                        save_config(state.cfg)
                return self._json({"ok": True})
            except Exception as e:
                return self._json({"error": str(e)}, 400)

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--demo", action="store_true", help="serve made-up data (for testing off the Pi)")
    ap.add_argument("--port", type=int, help="override the port from config.json")
    args = ap.parse_args()

    if args.demo:
        cfg = demo_config()
    else:
        if not os.path.exists(CONFIG_PATH):
            print("No config.json yet - run:  python3 setup.py", file=sys.stderr)
            print("Starting with an empty feed list for now.", file=sys.stderr)
        cfg = load_config()
    state = State(cfg, demo=args.demo)
    threading.Thread(target=state.loop, daemon=True).start()
    port = args.port or cfg.get("port", 8099)
    srv = ThreadingHTTPServer((cfg.get("bind", "0.0.0.0"), port), make_handler(state))
    print("ADS-B dashboard on http://%s:%d/%s" % (socket.gethostname(), port, " (demo)" if args.demo else ""))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if not args.demo:
            state.history.flush()


if __name__ == "__main__":
    main()
