#!/usr/bin/env python3
"""
Setup wizard for the ADS-B Pi feed dashboard.

  python3 setup.py                 interactive wizard (detects what's installed)
  python3 setup.py --auto          non-interactive: add everything detected
  python3 setup.py --list          show configured feeds
  python3 setup.py --add KEY       add a feed from the catalogue (see --catalog)
  python3 setup.py --enable KEY    turn a configured feed on
  python3 setup.py --disable KEY   turn a configured feed off (kept in config)
  python3 setup.py --remove KEY    delete a feed from config
  python3 setup.py --set-id KEY VALUE   set a feed's station ID / UUID
  python3 setup.py --rpimonitor off     hide the RPi-Monitor avionics section
  python3 setup.py --catalog       list the services the dashboard knows about

Feeds can also be edited from the dashboard's Settings panel.
After changing config.json by hand or with this script, restart the service:
  sudo systemctl restart adsb-dashboard
"""

import argparse
import configparser
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from catalog import CATALOG, new_feed_from_template  # noqa: E402
import server  # noqa: E402

B, D, G, Y, R, X = "\033[1m", "\033[2m", "\033[32m", "\033[33m", "\033[31m", "\033[0m"
if not sys.stdout.isatty():
    B = D = G = Y = R = X = ""


# --------------------------------------------------------------------------- #
def installed_units():
    if not shutil.which("systemctl"):
        return set()
    out = ""
    for _ in range(2):  # the first call can be slow on a busy Pi
        try:
            out = subprocess.run(["systemctl", "list-unit-files", "--no-legend", "--type=service"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 universal_newlines=True, timeout=30).stdout
        except Exception:
            out = ""
        if out.strip():
            break
    if not out.strip():
        print("Warning: couldn't list systemd units - feeds may show as not found.", file=sys.stderr)
    return set(line.split()[0].replace(".service", "") for line in out.splitlines() if line.strip())


def detect_id(t):
    for p in t.get("id_files", []):
        try:
            with open(p) as f:
                v = f.read().strip()
            if v:
                return v
        except Exception:
            pass
    ini = t.get("id_ini")
    if ini and os.path.exists(ini[0]):
        cp = configparser.ConfigParser(strict=False)
        try:
            cp.read(ini[0])
            for sec in cp.sections():
                if cp.has_option(sec, ini[1]):
                    return cp.get(sec, ini[1]).strip()
        except Exception:
            pass
    return ""


def live_ids():
    """IDs the running feeders report about themselves."""
    out = {}
    try:  # PiAware: site_url = https://flightaware.com/adsb/stats/user/<user>#stats-<site>
        d = server.fetch_json("/run/piaware/status.json")
        m = re.search(r"/user/([^#/]+)#stats-(\d+)", d.get("site_url", ""))
        if m:
            out["flightaware"] = {"user": m.group(1), "id": m.group(2)}
    except Exception:
        pass
    try:  # fr24feed: feed_legacy_id is the number in the feed-stats URL
        d = server.fetch_json("http://127.0.0.1:8754/monitor.json")
        if d.get("feed_legacy_id"):
            out["flightradar24"] = {"id": str(d["feed_legacy_id"])}
    except Exception:
        pass
    return out


def rpimonitor_confs(cfg):
    """The avionics.conf (and any other non-stock RPi-Monitor templates) to scan."""
    paths = list((cfg.get("rpimonitor") or {}).get("confs", []))
    tdir = "/etc/rpimonitor/template"
    if os.path.isdir(tdir):
        for name in sorted(os.listdir(tdir)):
            if "avionic" in name.lower() or "adsb" in name.lower() or "feeder" in name.lower():
                paths.append(os.path.join(tdir, name))
    seen = []
    for p in paths:
        if p not in seen and os.path.isfile(p):
            seen.append(p)
    return seen


def detect(cfg):
    units = installed_units()
    containers = set(server.docker_containers().keys())
    confs = rpimonitor_confs(cfg)
    from_conf = server.scan_confs_for_ids(confs)
    live = live_ids()
    found = {}
    for key, t in CATALOG.items():
        hit = [u for u in t.get("services", []) if u in units]
        hit += [c for c in t.get("containers", []) if c in containers]
        c = dict(from_conf.get(key, {}))
        c.update({k: v for k, v in live.get(key, {}).items() if v})
        if c:
            hit.append("avionics.conf / feeder status")
        found[key] = {"present": bool(hit), "via": hit, "id": detect_id(t) or c.get("id", ""),
                      "user": c.get("user", "")}
    return found, confs


def ask(prompt, default=""):
    suffix = " [%s]" % default if default else ""
    try:
        v = input("  %s%s: " % (prompt, suffix)).strip()
    except EOFError:
        v = ""
    return v or default


def yesno(prompt, default=True):
    d = "Y/n" if default else "y/N"
    v = ask("%s (%s)" % (prompt, d)).lower()
    return default if not v else v.startswith("y")


def find(cfg, key):
    for f in cfg["feeds"]:
        if f.get("key") == key:
            return f
    return None


def print_list(cfg):
    if not cfg["feeds"]:
        print("No feeds configured yet.")
    for f in cfg["feeds"]:
        mark = G + "on " + X if f.get("enabled", True) else D + "off" + X
        print("  [%s] %-16s %-26s id=%s" % (mark, f.get("key"), f.get("name"), f.get("id") or "-"))


# --------------------------------------------------------------------------- #
def wizard(cfg, auto=False):
    print("\n%sADS-B Pi dashboard setup%s\n" % (B, X))
    print("Looking for feeder software on this Pi...")
    found, confs = detect(cfg)
    if confs:
        print("Reading feed IDs from RPi-Monitor: %s" % ", ".join(confs))
        rp = cfg.setdefault("rpimonitor", {"enabled": True, "url": "http://127.0.0.1:8888/", "confs": []})
        rp["confs"] = sorted(set(rp.get("confs", [])) | set(confs))
    for key, t in CATALOG.items():
        d = found[key]
        tag = G + "found" + X + " (" + ", ".join(d["via"]) + ")" if d["present"] else D + "not found" + X
        print("  %-24s %s" % (t["name"], tag))
    print()

    if not auto:
        cfg["title"] = ask("Dashboard title", cfg.get("title") or "ADS-B Pi")

    for key, t in CATALOG.items():
        d = found[key]
        existing = find(cfg, key)
        default_on = d["present"] or bool(existing and existing.get("enabled", True))
        if auto:
            if not d["present"]:
                continue
            include = True
        else:
            print("%s%s%s" % (B, t["name"], X))
            include = yesno("Show this feed on the dashboard?", default_on)
        if not include:
            if existing:
                existing["enabled"] = False
            continue
        f = existing or new_feed_from_template(key)
        f["enabled"] = True
        if not existing:
            cfg["feeds"].append(f)
        if d["id"] and not f.get("id"):
            f["id"] = d["id"]
        if d.get("user") and not f.get("user"):
            f["user"] = d["user"]
        if not auto:
            f["id"] = ask(t.get("id_label", "Station ID") + " (used in map/stats links)", f.get("id", ""))
            if t.get("user_label"):
                f["user"] = ask(t["user_label"], f.get("user", ""))
        print()

    if not auto:
        while yesno("Add a custom feed that isn't in the list?", False):
            f = {"key": "custom-%d" % (len(cfg["feeds"]) + 1), "enabled": True, "color": "#9887ef",
                 "id": "", "user": "", "integration": "", "notes": "", "links": {}}
            f["name"] = ask("Name", "My feed")
            f["key"] = ask("Short key (letters/numbers)", f["name"].lower().replace(" ", "-"))
            f["id"] = ask("Station ID (optional)")
            m = ask("Map URL (optional, {id} is replaced)")
            s = ask("Stats URL (optional)")
            if m:
                f["links"]["Map"] = m
            if s:
                f["links"]["Stats"] = s
            f["services"] = [x.strip() for x in ask("systemd service name(s), comma separated").split(",") if x.strip()]
            f["containers"] = [x.strip() for x in ask("Docker container name(s), comma separated").split(",") if x.strip()]
            f["connections"] = [x.strip() for x in ask("Aggregator host:port to watch, comma separated").split(",") if x.strip()]
            cfg["feeds"].append(f)

        rp = cfg.setdefault("rpimonitor", {"enabled": True, "url": "auto", "confs": []})
        if confs:
            rp["enabled"] = yesno("Show the RPi-Monitor avionics section on the dashboard?", rp.get("enabled", True))
        print("\n%sReceiver location%s (used for range and FR24 map link; blank = read from readsb)" % (B, X))
        lat = ask("Latitude", "" if cfg.get("lat") is None else str(cfg["lat"]))
        lon = ask("Longitude", "" if cfg.get("lon") is None else str(cfg["lon"]))
        try:
            cfg["lat"], cfg["lon"] = (float(lat), float(lon)) if lat and lon else (None, None)
        except ValueError:
            print(Y + "  Couldn't read that location - leaving it blank." + X)
        port = ask("Dashboard port", str(cfg.get("port", 8099)))
        cfg["port"] = int(port) if port.isdigit() else 8099
    return cfg


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--auto", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--catalog", action="store_true")
    ap.add_argument("--add")
    ap.add_argument("--enable")
    ap.add_argument("--disable")
    ap.add_argument("--remove")
    ap.add_argument("--set-id", nargs=2, metavar=("KEY", "VALUE"))
    ap.add_argument("--rpimonitor", choices=["on", "off"], help="show or hide the RPi-Monitor section")
    a = ap.parse_args()

    cfg = server.load_config()

    if a.catalog:
        for k, t in CATALOG.items():
            print("  %-16s %s" % (k, t["name"]))
        return
    if a.list:
        print_list(cfg)
        return

    changed = False
    if a.add:
        if a.add not in CATALOG:
            sys.exit("Unknown feed '%s'. See: python3 setup.py --catalog" % a.add)
        if find(cfg, a.add):
            find(cfg, a.add)["enabled"] = True
        else:
            f = new_feed_from_template(a.add)
            f["id"] = detect_id(CATALOG[a.add]) or \
                server.scan_confs_for_ids(rpimonitor_confs(cfg)).get(a.add, {}).get("id", "")
            cfg["feeds"].append(f)
        changed = True
    for key, val in ((a.enable, True), (a.disable, False)):
        if key:
            f = find(cfg, key)
            if not f:
                sys.exit("'%s' is not configured. Use --add %s" % (key, key))
            f["enabled"] = val
            changed = True
    if a.remove:
        cfg["feeds"] = [f for f in cfg["feeds"] if f.get("key") != a.remove]
        changed = True
    if a.rpimonitor:
        cfg.setdefault("rpimonitor", {"enabled": True, "url": "auto", "confs": []})["enabled"] = a.rpimonitor == "on"
        changed = True
    if a.set_id:
        f = find(cfg, a.set_id[0])
        if not f:
            sys.exit("'%s' is not configured." % a.set_id[0])
        f["id"] = a.set_id[1]
        changed = True

    if not changed:
        cfg = wizard(cfg, auto=a.auto)

    server.save_config(cfg)
    print("\nSaved %s" % server.CONFIG_PATH)
    print_list(cfg)
    print("\nRestart to apply:  %ssudo systemctl restart adsb-dashboard%s" % (B, X))
    print("Dashboard:         http://<this-pi>:%d/" % cfg.get("port", 8099))


if __name__ == "__main__":
    main()
