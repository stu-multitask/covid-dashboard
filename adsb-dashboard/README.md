# ADS-B Pi feed dashboard

A modern, self-hosted dashboard for a Raspberry Pi ADS-B receiver. It shows:

- **Every feed the Pi sends to**: ADS-B Exchange, FlightAware/SkyAware, Flightradar24,
  airplanes.live, AirNav Radar, adsb.fi, adsb.lol, Plane Finder, OpenSky, and others.
  Each one has a live status (Feeding / Degraded / Down), the checks behind that status,
  your station ID, and buttons for **that service's map** and your stats page.
- **Traffic**: aircraft now, messages/sec, **unique aircraft this hour and today**, the peak
  number of aircraft at once, and max range. It also has bar charts of **unique aircraft per hour**
  (24h/48h) and **per day** (14/30 days).
- **The Pi itself**: model, CPU temperature, CPU usage, memory, disk, load, uptime,
  under-voltage/throttling flags, OS and kernel.

- **Your RPi-Monitor avionics values**: if RPi-Monitor is running with an `avionics.conf` template,
  the values defined in it are shown in their own section. The section headings and labels come from that file.

It is a single Python 3 program that uses only the standard library: no pip, no Node, no
database server. It runs alongside your existing feeders and doesn't change them.

![Dashboard](docs/screenshot-dark.png)

## Install on the Pi

Copy the `adsb-dashboard` folder to the Pi (e.g. `scp -r adsb-dashboard pi@192.168.1.27:~`), then:

```bash
cd ~/adsb-dashboard
./install.sh
```

The installer runs the **setup wizard** first. The wizard detects which feeder services are installed and
reads any station IDs/UUIDs it can find. It then asks which feeds to show and lets you fill in or
correct each ID. Finally it installs a `systemd` service that starts on boot.

Open **http://192.168.1.27:8099/**. The header has quick links back to the Pi's own pages (the Pi home page,
RPi-Monitor, tar1090, SkyAware and graphs1090).

## Working with RPi-Monitor and avionics.conf

The dashboard sits alongside RPi-Monitor and doesn't replace it. RPi-Monitor is found automatically on port 80 or 8888.

- It reads RPi-Monitor's `dynamic.json` and `static.json`, and shows only the values defined in
  `/etc/rpimonitor/template/avionics.conf`. The groups and labels come from the `web.status…content…title/line` entries. Table rows keep their first column as the label, and `Label(data.x, "==…", "active", "success")` badges are shown as the same green/red badges.
- **The setup wizard scans `avionics.conf`** (and any template in `/etc/rpimonitor/template/` with
  "avionics", "adsb" or "feeder" in its name) for feed URLs. It picks up your feed UUIDs, the FR24 radar number,
  the FlightAware site ID and username, the AirNav station serial, and so on, so you don't have to type them again.
- If your conf lives elsewhere, or you have more than one, list them in `config.json`:
  ```json
  "rpimonitor": { "enabled": true, "url": "http://127.0.0.1:8888/",
                  "confs": ["/etc/rpimonitor/template/avionics.conf"] }
  ```
- The header has a link to RPi-Monitor, and the section links to its Status and Statistics pages.

## Adding, excluding or changing feeds later

There are three ways to do it:

1. **In the browser**: click **Settings**. You can toggle feeds on/off, edit IDs, links and checks, reorder
   them, add one from the built-in catalogue, or add a custom feed. Saving writes `config.json`.
   This takes effect straight away, with no restart.
2. **Setup wizard**: `python3 setup.py` re-runs the interactive routine, keeping your existing answers as defaults.
3. **One-liners**:
   ```bash
   python3 setup.py --catalog                # list known services
   python3 setup.py --list                   # what's configured
   python3 setup.py --add adsblol            # add from catalogue (auto-detects the UUID)
   python3 setup.py --disable planefinder    # hide but keep settings
   python3 setup.py --enable planefinder
   python3 setup.py --remove opensky
   python3 setup.py --set-id flightradar24 12345
   sudo systemctl restart adsb-dashboard     # needed after CLI changes
   ```

To add a service that isn't in the catalogue permanently, add an entry to `catalog.py`.

## How feed status is worked out

For each feed, the dashboard checks any of the following that exist:

| Check | Example | How |
|---|---|---|
| systemd service | `adsbexchange-feed`, `piaware`, `fr24feed`, `rbfeeder` | `systemctl show` (active + how long it's been up) |
| Docker container | `ultrafeeder`, `fr24`, `piaware` (adsb.im / sdr-enthusiasts) | `docker ps` |
| Live connection | `feed1.adsbexchange.com:30004`, MLAT `:31090` | ESTABLISHED TCP connection in `/proc/net/tcp` |
| Local status | PiAware `status.json`, FR24 `:8754/monitor.json`, pfclient `:30053` | read directly |

**Feeding** means everything it found is healthy. **Degraded** means something is partly working (e.g. the feed
client is running but MLAT is restarting, or there's no connection to the aggregator). **Down** means the
service has stopped. **Unknown** means none of the checks exist on this Pi; open Settings and set the right
service or container name.

> Running the adsb.im / ultrafeeder Docker image? The aggregator feeds live inside the `ultrafeeder`
> container, so the Pi doesn't see their connections or units. Put `ultrafeeder` in each of those
> feeds' "Docker containers" box in Settings.

## Map and stats links

Links are templates. These placeholders are filled in automatically:

- `{id}`: your station ID / feed UUID (ADS-B Exchange and airplanes.live use it to highlight *your* feed on their globe)
- `{user}`: your username (FlightAware)
- `{host}`: the Pi's address as your browser sees it
- `{lat}`, `{lon}`: receiver location (FR24 map opens centred on you)

A link that needs an ID you haven't entered is greyed out until you add it in Settings.
For FlightAware, if PiAware reports your site URL, the **My stats** button uses it automatically.

## Configuration (`config.json`)

| Key | Default | Meaning |
|---|---|---|
| `port` | `8099` | Web port (80 is left to lighttpd/tar1090) |
| `aircraft_json` | readsb, dump1090-fa, tar1090 paths | Sources tried in order; files or URLs |
| `lat`, `lon` | `null` | Receiver location. Blank = read from `receiver.json` |
| `poll_seconds` | `10` | How often traffic and feeds are checked |
| `history_days` | `90` | How long per-hour history is kept |
| `allow_web_settings` | `true` | Set `false` to make the Settings panel read-only |

History is stored in `data/history.db` (SQLite). The current hour is kept in memory and written every
5 minutes to keep SD-card writes low.

## Try it without a Pi

```bash
python3 server.py --demo     # http://localhost:8099/ with made-up data
```

## Uninstall

```bash
./install.sh uninstall
```
