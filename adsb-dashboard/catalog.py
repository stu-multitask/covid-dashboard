"""
Catalogue of known ADS-B feed services.

Each entry is a *template*. The setup wizard (setup.py) or the Settings panel in
the dashboard copies a template into config.json, where you can fill in your
own station ID / UUID and turn it on or off.

Template fields
---------------
name          Display name
color         Accent colour for the card (brand-neutral, just for identity)
services      systemd units to check (e.g. "piaware"). Missing units are ignored.
containers    Docker container names to check (for adsb.im / ultrafeeder setups)
connections   "host:port" endpoints. If the Pi has an ESTABLISHED TCP
              connection to one of them, the feed shows as connected.
integration   Optional extra local data source: "piaware", "fr24", "pfclient"
id_label      What the identifier is called on that service
id_files      Files the wizard reads to auto-detect the identifier
id_ini        (file, key) pair the wizard reads to auto-detect the identifier
id_patterns   Regexes run over RPi-Monitor's avionics.conf (and other configs)
              to pick the identifier out of a map/stats URL
links         Dict of link label -> URL template. Placeholders:
                {id}   your station identifier
                {user} your username on that service (if any)
                {host} the Pi's address as seen by your browser
                {lat} {lon} receiver location (from readsb / config)
"""

CATALOG = {
    "adsbexchange": {
        "id_patterns": [r"adsbexchange\.com/[^\s\"\']*[?&]feed=([0-9a-fA-F-]{8,})"],
        "name": "ADS-B Exchange",
        "color": "#f2a600",
        "services": ["adsbexchange-feed", "adsbexchange-mlat"],
        "containers": ["adsbx"],
        "connections": ["feed1.adsbexchange.com:30004", "feed.adsbexchange.com:64590"],
        "id_label": "Feed UUID",
        "id_files": ["/usr/local/share/adsbexchange/adsbx-uuid", "/boot/adsbx-uuid"],
        "links": {
            "Map": "https://globe.adsbexchange.com/?feed={id}",
            "Feed status": "https://www.adsbexchange.com/myip/",
        },
    },
    "airplaneslive": {
        "id_patterns": [r"airplanes\.live/[^\s\"\']*[?&]feed=([0-9a-fA-F-]{8,})"],
        "name": "airplanes.live",
        "color": "#257de0",
        "services": ["airplanes-feed", "airplanes-mlat", "airplaneslive-feed", "airplaneslive-mlat"],
        "containers": [],
        "connections": ["feed.airplanes.live:64004", "feed.airplanes.live:31090"],
        "id_label": "Feed UUID",
        "id_files": ["/usr/local/share/airplanes/airplanes-uuid"],
        "links": {
            "Map": "https://globe.airplanes.live/?feed={id}",
            "Feed status": "https://airplanes.live/myfeed/",
        },
    },
    "flightaware": {
        "id_patterns": [r"flightaware\.com/adsb/stats/(?:user/[^\s\"\'#]+#stats-|site/)(\d+)"],
        "name": "FlightAware (SkyAware)",
        "color": "#00b894",
        "services": ["piaware"],
        "containers": ["piaware"],
        "connections": ["*:1200"],   # FlightAware uses port 1200 only
        "integration": "piaware",
        "id_label": "Site ID",
        "user_label": "FlightAware username",
        "user_patterns": [r"flightaware\.com/adsb/stats/user/([^\s\"'#/]+)"],
        "id_files": [],
        "links": {
            "Map": "https://flightaware.com/live/",
            "My stats": "https://flightaware.com/adsb/stats/user/{user}#stats-{id}",
            "SkyAware (local)": "http://{host}:8080/",
        },
    },
    "flightradar24": {
        "id_patterns": [r"flightradar24\.com/account/feed-stats/?\?id=(\d+)"],
        "name": "Flightradar24",
        "color": "#f47230",
        "services": ["fr24feed"],
        "containers": ["fr24"],
        "connections": [],
        "integration": "fr24",
        "id_label": "Radar number (feed_legacy_id in fr24feed status)",
        "id_files": [],
        "links": {
            "Map": "https://www.flightradar24.com/{lat},{lon}/9",
            "Feed stats": "https://www.flightradar24.com/account/feed-stats/?id={id}",
            "Data sharing": "https://www.flightradar24.com/account/data-sharing",
            "fr24feed (local)": "http://{host}:8754/",
        },
    },
    "airnavradar": {
        "id_patterns": [r"(?:airnavradar|radarbox)\.com/stations/([A-Za-z0-9]+)"],
        "name": "AirNav Radar",
        "color": "#6a4ce2",
        "services": ["rbfeeder"],
        "containers": ["rbfeeder"],
        "connections": [],
        "id_label": "Station serial (e.g. EXTRPI012345)",
        "id_files": [],
        "id_ini": ["/etc/rbfeeder.ini", "sn"],
        "links": {
            "Map": "https://www.airnavradar.com/",
            "Station page": "https://www.airnavradar.com/stations/{id}",
            "Stations map": "https://www.airnavradar.com/coverage-map/stations",
        },
    },
    "adsbfi": {
        "id_patterns": [r"adsb\.fi/[^\s\"\']*[?&]feed=([0-9a-fA-F-]{8,})"],
        "name": "adsb.fi",
        "color": "#0aac23",
        "services": ["adsbfi-feed", "adsbfi-mlat"],
        "containers": [],
        "connections": ["feed.adsb.fi:30004", "feed.adsb.fi:31090"],
        "id_label": "Feed UUID",
        "id_files": ["/usr/local/share/adsbfi/adsbfi-uuid"],
        "links": {
            "Map": "https://globe.adsb.fi/?feed={id}",
            "Feed status": "https://adsb.fi/",
        },
    },
    "adsblol": {
        "id_patterns": [r"adsb\.lol/[^\s\"\']*[?&]feed=([0-9a-fA-F-]{8,})"],
        "name": "adsb.lol",
        "color": "#ee7fac",
        "services": ["adsblol-feed", "adsblol-mlat"],
        "containers": [],
        "connections": ["feed.adsb.lol:30004", "feed.adsb.lol:31090"],
        "id_label": "Feed UUID",
        "id_files": ["/usr/local/share/adsblol/adsblol-uuid"],
        "links": {
            "Map": "https://adsb.lol/?feed={id}",
            "Feed status": "https://my.adsb.lol/",
        },
    },
    "planefinder": {
        "id_patterns": [r"planefinder\.net/coverage/receiver/(\d+)"],
        "name": "Plane Finder",
        "color": "#ec4647",
        "services": ["pfclient"],
        "containers": ["planefinder"],
        "connections": [],
        "integration": "pfclient",
        "id_label": "Receiver ID",
        "id_files": [],
        "links": {
            "Map": "https://planefinder.net/",
            "Receiver stats": "https://planefinder.net/coverage/receiver/{id}",
            "pfclient (local)": "http://{host}:30053/",
        },
    },
    "opensky": {
        "name": "OpenSky Network",
        "color": "#338ced",
        "services": ["opensky-feeder"],
        "containers": ["opensky"],
        "connections": ["*:10004"],
        "id_label": "Serial",
        "id_files": [],
        "links": {
            "Map": "https://map.opensky-network.org/",
            "My receivers": "https://opensky-network.org/my-opensky",
        },
    },
    "planespotters": {
        "name": "Planespotters.net",
        "color": "#00a888",
        "services": ["planespotters-feed", "planespotters-mlat-client"],
        "containers": [],
        "connections": ["mlat.planespotters.net:31090"],
        "id_patterns": [r"planespotters\.net/feed/status/([0-9a-fA-F-]{8,})"],
        "id_label": "Feed UUID",
        "id_files": ["/usr/local/share/planespotters/planespotters-uuid"],
        "links": {
            "Map": "https://radar.planespotters.net/",
            "Feed status": "https://www.planespotters.net/feed/status/{id}",
        },
    },
    "planewatch": {
        "name": "Plane.watch",
        "color": "#e24d8b",
        "services": ["pw-feeder"],
        "containers": ["planewatch"],
        "connections": [],
        "id_label": "API key (optional)",
        "id_files": [],
        "links": {"Map": "https://plane.watch/desktop.html"},
    },
    "theairtraffic": {
        "id_patterns": [r"theairtraffic\.com/[^\s\"\']*[?&]feed=([0-9a-fA-F-]{8,})"],
        "name": "TheAirTraffic",
        "color": "#d28e05",
        "services": ["theairtraffic-feed", "theairtraffic-mlat"],
        "containers": [],
        "connections": ["feed.theairtraffic.com:30004", "feed.theairtraffic.com:31090"],
        "id_label": "Feed UUID",
        "id_files": ["/usr/local/share/theairtraffic/theairtraffic-uuid"],
        "links": {"Map": "https://globe.theairtraffic.com/?feed={id}"},
    },
    "radarvirtuel": {
        "name": "RadarVirtuel",
        "color": "#9887ef",
        "services": ["radarvirtuel"],
        "containers": ["radarvirtuel"],
        "connections": [],
        "id_label": "Station ID",
        "id_files": [],
        "links": {"Map": "https://www.radarvirtuel.com/"},
    },
}

# Local pages on the Pi itself (shown in the header as quick links).
LOCAL_LINKS = [
    # Each is checked from the Pi; ones that don't answer are hidden. "expect" is
    # text the page must contain - some web servers (e.g. RPi-Monitor on port 80)
    # answer 200 for any path, so a bare 200 isn't proof the page exists.
    {"label": "RPi-Monitor", "url": "http://{host}/", "probe": "http://127.0.0.1/dynamic.json", "expect": "{"},
    {"label": "RPi-Monitor", "url": "http://{host}:8888/", "probe": "http://127.0.0.1:8888/dynamic.json", "expect": "{"},
    {"label": "SkyAware", "url": "http://{host}:8080/", "probe": "http://127.0.0.1:8080/", "expect": "SkyAware"},
    {"label": "tar1090", "url": "http://{host}/tar1090/", "probe": "http://127.0.0.1/tar1090/", "expect": "tar1090"},
    {"label": "graphs1090", "url": "http://{host}/graphs1090/", "probe": "http://127.0.0.1/graphs1090/", "expect": "graphs1090"},
    {"label": "FR24 local", "url": "http://{host}:8754/", "probe": "http://127.0.0.1:8754/", "expect": "FR24"},
]


def new_feed_from_template(key):
    """Return a config entry for a catalogue template (identifier left blank)."""
    t = CATALOG[key]
    return {
        "key": key,
        "name": t["name"],
        "enabled": True,
        "color": t.get("color", "#257de0"),
        "id": "",
        "user": "",
        "services": list(t.get("services", [])),
        "containers": list(t.get("containers", [])),
        "connections": list(t.get("connections", [])),
        "integration": t.get("integration", ""),
        "links": dict(t.get("links", {})),
        "notes": "",
    }
