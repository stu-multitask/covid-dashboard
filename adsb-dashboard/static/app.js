/* ADS-B Pi feed dashboard - front end (no dependencies). */
(function () {
  "use strict";

  var S = { status: null, history: null, config: null, catalog: {}, editable: true,
            hourN: 24, dayN: 14, lastOk: 0, draft: null };
  var $ = function (id) { return document.getElementById(id); };
  var HOST = location.hostname || "localhost";

  // ------------------------------------------------------------------ utils
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmtN(n) { return n == null ? "–" : Number(n).toLocaleString(); }
  function fmtBytes(b) {
    if (b == null) return "–";
    var u = ["B", "KB", "MB", "GB", "TB"], i = 0;
    while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
    return (b >= 10 || i === 0 ? b.toFixed(0) : b.toFixed(1)) + " " + u[i];
  }
  function fmtDur(s) {
    if (s == null) return "";
    var d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
    if (d) return d + "d " + h + "h";
    if (h) return h + "h " + m + "m";
    return m + "m";
  }
  function pad(n) { return n < 10 ? "0" + n : "" + n; }
  function getJSON(url) {
    return fetch(url, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error(r.status + " " + r.statusText);
      return r.json();
    });
  }
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }

  var ICON = {
    ok: '<svg viewBox="0 0 16 16"><path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm-1 10.4L3.8 8.2l1.1-1.1L7 9.2l4.1-4.1 1.1 1.1z"/></svg>',
    warn: '<svg viewBox="0 0 16 16"><path d="M8 1 0.5 14h15zm-.8 4.5h1.6v4.2H7.2zm0 5.4h1.6v1.6H7.2z"/></svg>',
    down: '<svg viewBox="0 0 16 16"><path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm3 9-1 1-2-2-2 2-1-1 2-2-2-2 1-1 2 2 2-2 1 1-2 2z"/></svg>',
    unknown: '<svg viewBox="0 0 16 16"><path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1zm.8 11H7.2v-1.6h1.6zm1.6-5.3c-.3.6-.8.9-1.2 1.2-.4.3-.4.4-.4.9H7.2c0-1 .3-1.4.9-1.8.5-.3.8-.5.8-1 0-.4-.4-.8-.9-.8s-.9.3-1 .9L5.5 5.8C5.8 4.6 6.8 4 8 4c1.5 0 2.6.9 2.6 2.1 0 .2 0 .4-.2.6z"/></svg>',
    ext: '<svg viewBox="0 0 16 16"><path d="M9 2h5v5h-1.6V4.7L7.6 9.5 6.5 8.4l4.8-4.8H9zM3 4h4v1.6H4.6v5.8h5.8V9H12v4H3z"/></svg>',
    map: '<svg viewBox="0 0 16 16"><path d="M10 2 6 3.5 2 2v12l4 1.5 4-1.5 4 1.5v-12zm-3.2 3 2.4-.9v6.9l-2.4.9z"/></svg>'
  };
  var STATUS_LABEL = { ok: "Feeding", warn: "Degraded", down: "Down", unknown: "Unknown" };

  // ------------------------------------------------------------------ links
  function fillLink(tpl, f) {
    var t = S.status && S.status.traffic || {};
    var vars = { id: f.id, user: f.user, host: HOST,
                 lat: t.lat != null ? t.lat.toFixed(2) : (S.config && S.config.lat),
                 lon: t.lon != null ? t.lon.toFixed(2) : (S.config && S.config.lon) };
    var missing = false;
    var url = tpl.replace(/\{(\w+)\}/g, function (_, k) {
      var v = vars[k];
      if (v === undefined || v === null || v === "") { missing = true; return ""; }
      return encodeURIComponent(v);
    });
    if (missing && /\{(lat|lon)\}/.test(tpl) && !/\{(id|user)\}/.test(tpl)) {
      return { url: url.replace(/\/,\/\d+$/, "/"), ok: true };   // FR24 map without a location
    }
    return { url: url, ok: !missing };
  }

  // ------------------------------------------------------------------ KPIs
  function renderKpis() {
    var st = S.status, t = st.traffic || {}, h = st.this_hour || {}, d = st.today || {};
    var nm = function (km) { return km ? Math.round(km / 1.852) : null; };
    var tiles = [
      { l: "Aircraft now", v: t.ok ? fmtN(t.aircraft) : "–", f: t.ok ? fmtN(t.with_position) + " with position" + (t.mlat ? " · " + t.mlat + " MLAT" : "") : "receiver offline" },
      { l: "Messages / sec", v: t.messages_per_s != null ? fmtN(Math.round(t.messages_per_s)) : "–", f: "from receiver" },
      { l: "Unique this hour", v: fmtN(h.unique), f: "since " + pad(new Date(h.t * 1000).getHours()) + ":00" },
      { l: "Unique today", v: fmtN(d.unique), f: "since midnight" },
      { l: "Peak today", v: fmtN(d.peak), f: "aircraft at once" },
      { l: "Max range today", v: d.max_range_km ? fmtN(Math.round(d.max_range_km)) + "<small>km</small>" : "–",
        f: d.max_range_km ? nm(d.max_range_km) + " nm" + (t.range_km ? " · now " + Math.round(t.range_km) + " km" : "") : (t.lat == null ? "set receiver location" : "") }
    ];
    $("kpis").innerHTML = tiles.map(function (k) {
      return '<div class="card kpi"><div class="label">' + k.l + '</div><div class="value">' + k.v +
        '</div><div class="foot">' + esc(k.f) + "</div></div>";
    }).join("");
  }

  // ------------------------------------------------------------------ charts
  function niceScale(v) {
    // pick a round tick step (1/2/2.5/5 x 10^n) giving 3-6 gridlines
    if (!(v > 0)) return { max: 4, ticks: 4 };
    var raw = v / 5, p = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / p;
    var step = (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
    var ticks = Math.max(2, Math.ceil(v / step));
    return { max: step * ticks, ticks: ticks };
  }
  function barChart(el, rows, opts) {
    var W = el.clientWidth - 24, H = el.clientHeight - 18;
    if (W <= 0) return;
    var padL = 34, padB = 20, padT = 6, iw = W - padL, ih = H - padB - padT;
    var sc = niceScale(Math.max.apply(null, rows.map(function (r) { return r.unique; })) * 1.05), max = sc.max;
    var n = rows.length, bw = iw / n, gap = Math.max(2, Math.min(bw * 0.25, 6)), w = Math.max(1, bw - gap);
    var out = ['<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(opts.title) + '">'];
    out.push('<g class="axis">');
    for (var i = 0; i <= sc.ticks; i++) {
      var yv = max / sc.ticks * i, y = padT + ih - ih * i / sc.ticks;
      out.push('<line class="gridline" x1="' + padL + '" x2="' + W + '" y1="' + y + '" y2="' + y + '"/>');
      out.push('<text x="' + (padL - 8) + '" y="' + (y + 4) + '" text-anchor="end">' + fmtN(Math.round(yv)) + "</text>");
    }
    var every = Math.ceil(n / Math.max(2, Math.floor(iw / 46)));
    rows.forEach(function (r, i) {
      if ((n - 1 - i) % every === 0) {
        out.push('<text x="' + (padL + i * bw + bw / 2) + '" y="' + (H - 4) + '" text-anchor="middle">' + esc(opts.xLabel(r)) + "</text>");
      }
    });
    out.push("</g>");
    rows.forEach(function (r, i) {
      var bh = r.unique ? Math.max(2, ih * r.unique / max) : 0, x = padL + i * bw + gap / 2, y = padT + ih - bh;
      var rad = Math.min(4, w / 2, bh);
      var path = bh ? "M" + x + "," + (padT + ih) + "V" + (y + rad) + "Q" + x + "," + y + " " + (x + rad) + "," + y +
        "H" + (x + w - rad) + "Q" + (x + w) + "," + y + " " + (x + w) + "," + (y + rad) + "V" + (padT + ih) + "Z" : "";
      out.push('<g class="col" data-i="' + i + '"><rect class="hit" x="' + (padL + i * bw) + '" y="' + padT + '" width="' + bw + '" height="' + ih + '"/>' +
        (path ? '<path class="bar' + (i === n - 1 ? " now" : "") + '" d="' + path + '"/>' : "") + "</g>");
    });
    out.push("</svg>");
    el.innerHTML = out.join("");
    el.querySelectorAll("g.col").forEach(function (g) {
      g.addEventListener("mousemove", function (e) { showTip(e, opts.tip(rows[+g.dataset.i], +g.dataset.i === n - 1)); });
      g.addEventListener("mouseleave", hideTip);
    });
  }
  function showTip(e, html) {
    var t = $("tip");
    t.innerHTML = html; t.hidden = false;
    var x = e.clientX + 14, y = e.clientY - 10, r = t.getBoundingClientRect();
    if (x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
    if (y + r.height > innerHeight - 8) y = innerHeight - r.height - 8;
    t.style.left = x + "px"; t.style.top = y + "px";
  }
  function hideTip() { $("tip").hidden = true; }

  var DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function renderCharts() {
    if (!S.history) return;
    var hours = S.history.hours.slice(-S.hourN), days = S.history.days.slice(-S.dayN);
    barChart($("hourChart"), hours, {
      title: "Unique aircraft per hour",
      xLabel: function (r) { return pad(new Date(r.t * 1000).getHours()) + ":00"; },
      tip: function (r, now) {
        var d = new Date(r.t * 1000);
        return "<b>" + DAYS[d.getDay()] + " " + pad(d.getHours()) + ":00–" + pad((d.getHours() + 1) % 24) + ":00</b>" + (now ? " (so far)" : "") +
          "<br>" + fmtN(r.unique) + " unique aircraft<br>Peak " + fmtN(r.peak) + " at once" +
          (r.max_range_km ? "<br>Max range " + Math.round(r.max_range_km) + " km" : "");
      }
    });
    barChart($("dayChart"), days, {
      title: "Unique aircraft per day",
      xLabel: function (r) { var d = new Date(r.t * 1000); return d.getDate() + " " + MONTHS[d.getMonth()]; },
      tip: function (r, now) {
        var d = new Date(r.t * 1000);
        return "<b>" + DAYS[d.getDay()] + " " + d.getDate() + " " + MONTHS[d.getMonth()] + "</b>" + (now ? " (so far)" : "") +
          "<br>" + fmtN(r.unique) + " unique aircraft<br>Peak " + fmtN(r.peak) + " at once" +
          (r.max_range_km ? "<br>Max range " + Math.round(r.max_range_km) + " km" : "");
      }
    });
  }

  // ------------------------------------------------------------------ feeds
  function renderFeeds() {
    var live = {};
    (S.status.feeds || []).forEach(function (f) { live[f.key] = f; });
    var cfgFeeds = (S.config && S.config.feeds || []).filter(function (f) { return f.enabled !== false; });
    var counts = { ok: 0, warn: 0, down: 0, unknown: 0 };
    if (!cfgFeeds.length) {
      $("feeds").innerHTML = '<div class="card empty">No feeds configured yet. Run <code>python3 setup.py</code> on the Pi, or open <a href="#" id="emptySettings">Settings</a>.</div>';
      var es = $("emptySettings"); if (es) es.onclick = function (e) { e.preventDefault(); openDrawer(); };
      $("feedSummary").innerHTML = "";
      return;
    }
    $("feeds").innerHTML = cfgFeeds.map(function (f) {
      var L = live[f.key] || { status: "unknown", checks: [] }, st = L.status || "unknown";
      counts[st]++;
      var ex = L.extra || {};
      var checks = (L.checks || []).map(function (c) {
        var hp = c.name.split(":"), label = c.kind === "connection" ? "→ " + (hp[0] === "*" ? "any server" : hp[0]) + ":" + hp[1] : c.name;
        var s = c.state + (c.since_s ? " · " + fmtDur(c.since_s) : "");
        return '<li><span class="dot ' + (c.ok ? "ok" : "bad") + '"></span><span class="n" title="' + esc(c.kind + ": " + c.name) + '">' +
          esc(label) + '</span><span class="s">' + esc(s) + "</span></li>";
      });
      (ex.items || []).forEach(function (it) {
        var cls = it.status === "green" ? "ok" : it.status === "amber" ? "warn" : "bad";
        checks.push('<li title="' + esc(it.message) + '"><span class="dot ' + cls + '"></span><span class="n">' + esc(it.label) +
          '</span><span class="s">' + esc(it.message || it.status) + "</span></li>");
      });
      if (!checks.length) checks.push('<li><span class="dot"></span><span class="n">No local checks found</span><span class="s">add a service in Settings</span></li>');
      var metrics = (ex.metrics || []).map(function (m) {
        return '<div class="metric"><div class="l">' + esc(m.label) + '</div><div class="v" title="' + esc(m.value) + '">' + esc(m.value === true ? "yes" : m.value === false ? "no" : m.value) + "</div></div>";
      }).join("");
      var links = Object.keys(f.links || {}).map(function (label, i) {
        var tpl = f.links[label];
        if (label === "My stats" && ex.site_url) tpl = ex.site_url;
        var r = fillLink(tpl, f), primary = i === 0;
        if (!r.ok) return '<span class="btn sm" aria-disabled="true" title="Add your ' + esc(label.indexOf("stats") >= 0 || label.indexOf("Station") >= 0 ? "station ID / username" : "ID") + ' in Settings">' + esc(label) + "</span>";
        return '<a class="btn sm' + (primary ? " primary" : "") + '" href="' + esc(r.url) + '" target="_blank" rel="noopener">' +
          (primary ? ICON.map : "") + esc(label) + (primary ? "" : " " + ICON.ext) + "</a>";
      }).join("");
      var needsId = Object.keys(f.links || {}).some(function (k) { return /\{(id|user)\}/.test(f.links[k]); });
      var id = !f.id && !needsId ? "" : f.id ? '<div class="feed-id" title="Click to copy: ' + esc(f.id) + '" data-copy="' + esc(f.id) + '">' + esc(f.id) + "</div>"
                    : '<div class="feed-id missing" data-open="1">Add station ID →</div>';
      return '<article class="card feed" style="--feed-color:' + esc(f.color || "#257de0") + '">' +
        '<div class="feed-h"><div style="min-width:0"><h3>' + esc(f.name) + "</h3>" + id + "</div>" +
        '<span class="pill ' + st + '">' + ICON[st] + STATUS_LABEL[st] + "</span></div>" +
        '<ul class="checks">' + checks.join("") + "</ul>" +
        (metrics ? '<div class="metrics">' + metrics + "</div>" : "") +
        '<div class="links">' + links + "</div></article>";
    }).join("");
    var parts = [];
    if (counts.ok) parts.push('<span class="pill ok">' + ICON.ok + counts.ok + " feeding</span>");
    if (counts.warn) parts.push('<span class="pill warn">' + ICON.warn + counts.warn + " degraded</span>");
    if (counts.down) parts.push('<span class="pill down">' + ICON.down + counts.down + " down</span>");
    if (counts.unknown) parts.push('<span class="pill unknown">' + ICON.unknown + counts.unknown + " unknown</span>");
    $("feedSummary").innerHTML = parts.join("");
    $("feeds").querySelectorAll("[data-copy]").forEach(function (el) {
      el.onclick = function () {
        try { navigator.clipboard.writeText(el.dataset.copy); el.textContent = "Copied ✓"; setTimeout(function () { el.textContent = el.dataset.copy; }, 1200); } catch (e) {}
      };
    });
    $("feeds").querySelectorAll("[data-open]").forEach(function (el) { el.onclick = openDrawer; });
  }

  // ------------------------------------------------------------------ system
  function meter(label, val, pct, warnAt, badAt) {
    var cls = pct >= badAt ? "bad" : pct >= warnAt ? "warn" : "";
    return '<div class="meter"><div class="top-line"><span>' + label + "</span><b>" + val + '</b></div><div class="track"><i class="' + cls +
      '" style="width:' + Math.max(0, Math.min(100, pct || 0)) + '%"></i></div></div>';
  }
  function throttleText(hex) {
    if (hex == null) return "n/a";
    var v = parseInt(hex, 16);
    if (!v) return "OK – no throttling";
    var now = [], past = [];
    if (v & 1) now.push("under-voltage"); if (v & 2) now.push("freq capped"); if (v & 4) now.push("throttled"); if (v & 8) now.push("temp limit");
    if (v & 0x10000) past.push("under-voltage"); if (v & 0x20000) past.push("freq capped"); if (v & 0x40000) past.push("throttled"); if (v & 0x80000) past.push("temp limit");
    return (now.length ? "Now: " + now.join(", ") : "") + (past.length ? (now.length ? "; " : "") + "Since boot: " + past.join(", ") : "");
  }
  function renderSystem() {
    var s = S.status.system || {};
    if (!s.hostname) { $("system").innerHTML = '<div class="hint">Waiting for system data…</div>'; return; }
    var memPct = s.mem_total ? 100 * s.mem_used / s.mem_total : 0, diskPct = s.disk_total ? 100 * s.disk_used / s.disk_total : 0;
    var loadPct = s.cpu_count ? 100 * s.load[0] / s.cpu_count : 0;
    $("system").innerHTML =
      '<div class="sys-h"><h2>' + esc(s.model || "Raspberry Pi") + '</h2><span class="meta">' + esc(s.hostname) + (s.ip ? " · " + esc(s.ip) : "") + " · up " + fmtDur(s.uptime_s) + "</span></div>" +
      '<div class="sys-grid">' +
        meter("CPU temperature", s.cpu_temp_c != null ? s.cpu_temp_c + " °C" : "n/a", s.cpu_temp_c != null ? s.cpu_temp_c / 85 * 100 : 0, 70 / 85 * 100, 80 / 85 * 100) +
        meter("CPU usage", s.cpu_percent != null ? s.cpu_percent + "%" : "…", s.cpu_percent, 70, 90) +
        meter("Memory", fmtBytes(s.mem_used) + " / " + fmtBytes(s.mem_total), memPct, 80, 92) +
        meter("Disk (/)", fmtBytes(s.disk_used) + " / " + fmtBytes(s.disk_total), diskPct, 80, 92) +
      "</div>" +
      '<div class="facts">' +
        fact("Load average", s.load ? s.load.map(function (x) { return x.toFixed(2); }).join(" · ") + " (" + Math.round(loadPct) + "%)" : "–") +
        fact("Power / throttling", throttleText(s.throttled)) +
        fact("Operating system", s.os || "–") +
        fact("Kernel", s.kernel || "–") +
        fact("Receiver data", (S.status.traffic || {}).source || "not found") +
        fact("Receiver location", (S.status.traffic || {}).lat != null ? S.status.traffic.lat.toFixed(3) + ", " + S.status.traffic.lon.toFixed(3) : "not set") +
        fact("Uptime", fmtDur(s.uptime_s)) +
        fact("CPU cores", s.cpu_count || "–") +
      "</div>";
  }
  function fact(l, v) { return '<div class="fact"><div class="l">' + l + '</div><div class="v" title="' + esc(v) + '">' + esc(v) + "</div></div>"; }

  // ------------------------------------------------------------------ RPi-Monitor
  function fmtVal(v) {
    if (v === null || v === undefined || v === "") return "–";
    if (typeof v === "number") return Math.abs(v) >= 1000 ? fmtN(Math.round(v)) : String(Math.round(v * 100) / 100);
    var n = Number(v);
    if (String(v).trim() !== "" && !isNaN(n)) return fmtVal(n);
    return String(v).replace(/<[^>]+>/g, "");
  }
  var BADGE = { success: "ok", danger: "down", important: "down", warning: "warn", info: "unknown", "default": "unknown" };
  function renderRpiMonitor() {
    var r = S.status.rpimonitor, el = $("rpimon");
    if (!r) { el.hidden = true; return; }
    var rpUrl = "http://" + HOST + (r.port && r.port !== 80 ? ":" + r.port : "") + "/";
    var head = '<div class="sys-h"><h2>RPi-Monitor' + (r.has_conf ? " · avionics" : "") + '</h2><span class="meta">' +
      (r.ok ? '<a href="' + rpUrl + '" target="_blank" rel="noopener">Status</a> · <a href="' + rpUrl + 'statistics.html" target="_blank" rel="noopener">Statistics</a>' : "") + "</span></div>";
    el.hidden = false;
    if (!r.ok) { el.innerHTML = head + '<p class="hint">' + esc(r.error) + "</p>"; return; }
    if (!r.groups.length) {
      el.innerHTML = head + '<p class="hint">RPi-Monitor is running, but no avionics values were found. Check that <code>rpimonitor.confs</code> in config.json points at your avionics.conf.</p>';
      return;
    }
    el.innerHTML = head + '<div class="rp-groups">' + r.groups.map(function (g) {
      return '<div class="rp-group"><h3>' + esc(g.title) + "</h3>" + g.rows.map(function (row) {
        var vals = row.values.map(function (v) {
          if (v.badge) {
            var cls = BADGE[v.badge.cls] || "unknown";
            return '<span class="pill ' + cls + '">' + (ICON[cls] || "") + esc(v.badge.text) + "</span>";
          }
          return '<b title="' + esc(v.key) + '">' + esc(fmtVal(v.value)) + "</b>";
        }).join("");
        return '<div class="rp-row"><span>' + esc(row.label) + '</span><div class="rp-vals">' + (vals || '<b class="muted">–</b>') + "</div></div>";
      }).join("") + "</div>";
    }).join("") + "</div>";
  }

  // ------------------------------------------------------------------ header
  function renderHeader() {
    var st = S.status, s = st.system || {};
    document.title = (st.title || "ADS-B Pi") + " · Feeds";
    $("title").textContent = st.title || "ADS-B Pi";
    var age = Math.round((Date.now() - S.lastOk) / 1000);
    $("subtitle").innerHTML = '<span class="live' + (age > 40 ? " stale" : "") + '"></span>' +
      esc(s.hostname || HOST) + (s.ip ? " · " + esc(s.ip) : "") + " · updated " + new Date(S.lastOk).toLocaleTimeString() + (st.demo ? " · demo data" : "");
    var b = $("banner");
    if (st.traffic && !st.traffic.ok) { b.hidden = false; b.textContent = "Receiver data not available: " + (st.traffic.error || "") + " – check readsb / dump1090-fa, or set aircraft_json in config.json."; }
    else b.hidden = true;
  }
  function renderLocalLinks() {
    var links = (S.status && S.status.local_links) || [];
    $("localLinks").innerHTML = links.map(function (l) {
      return '<a class="btn ghost sm" target="_blank" rel="noopener" href="' + esc(l.url.replace("{host}", HOST)) + '">' + esc(l.label) + "</a>";
    }).join("");
  }

  // ------------------------------------------------------------------ settings drawer
  function openDrawer() {
    if (!S.config) return;
    S.draft = JSON.parse(JSON.stringify(S.config));
    $("cfgTitle").value = S.draft.title || "";
    $("cfgRpimon").checked = !S.draft.rpimonitor || S.draft.rpimonitor.enabled !== false;
    renderEditor();
    var sel = $("addSelect");
    sel.innerHTML = Object.keys(S.catalog).map(function (k) { return '<option value="' + k + '">' + esc(S.catalog[k].name) + "</option>"; }).join("") +
      '<option value="__custom">Custom feed…</option>';
    $("saveMsg").textContent = S.editable ? "" : "Web editing is turned off in config.json – use setup.py.";
    $("saveBtn").disabled = !S.editable;
    $("drawer").hidden = false; $("scrim").hidden = false;
  }
  function closeDrawer() { $("drawer").hidden = true; $("scrim").hidden = true; }
  function lines(a) { return (a || []).join("\n"); }
  function unlines(s) { return s.split(/[\n,]/).map(function (x) { return x.trim(); }).filter(Boolean); }
  function renderEditor() {
    var box = $("feedEditor");
    box.innerHTML = S.draft.feeds.map(function (f, i) {
      var t = S.catalog[f.key] || {};
      var linkText = Object.keys(f.links || {}).map(function (k) { return k + " | " + f.links[k]; }).join("\n");
      return '<div class="ed" data-i="' + i + '">' +
        '<div class="ed-h"><label class="toggle" title="Show on dashboard"><input type="checkbox" data-f="enabled"' + (f.enabled !== false ? " checked" : "") + '><span></span></label>' +
        '<span class="swatch" style="background:' + esc(f.color) + '"></span>' +
        '<span class="nm" data-toggle>' + esc(f.name) + "<small>" + esc(f.id ? "" : "no ID set") + "</small></span>" +
        '<button class="btn ghost sm" data-toggle>Edit</button></div>' +
        '<div class="ed-b" hidden>' +
          field("Name", "name", f.name) + field(t.id_label || "Station ID / UUID", "id", f.id) +
          (t.user_label || f.user ? field(t.user_label || "Username", "user", f.user) : "") +
          field("Card colour", "color", f.color) +
          area("Links (one per line:  Label | URL). Placeholders: {id} {user} {host} {lat} {lon}", "links", linkText) +
          area("systemd services to check", "services", lines(f.services)) +
          area("Docker containers to check", "containers", lines(f.containers)) +
          area("Aggregator connections (host:port)", "connections", lines(f.connections)) +
          '<div class="full" style="display:flex;justify-content:space-between;gap:8px">' +
            '<span style="display:flex;gap:6px"><button class="btn sm" data-move="-1">↑ Move up</button><button class="btn sm" data-move="1">↓ Move down</button></span>' +
            '<button class="btn sm danger" data-remove>Remove feed</button></div>' +
        "</div></div>";
    }).join("") || '<p class="hint">No feeds yet – add one below.</p>';

    box.querySelectorAll(".ed").forEach(function (ed) {
      var i = +ed.dataset.i, f = S.draft.feeds[i];
      ed.querySelectorAll("[data-toggle]").forEach(function (b) { b.onclick = function () { var body = ed.querySelector(".ed-b"); body.hidden = !body.hidden; }; });
      ed.querySelectorAll("[data-f]").forEach(function (inp) {
        inp.oninput = inp.onchange = function () {
          var k = inp.dataset.f;
          if (k === "enabled") f.enabled = inp.checked;
          else if (k === "links") {
            f.links = {};
            inp.value.split("\n").forEach(function (ln) {
              var p = ln.split("|"); if (p.length >= 2 && p[0].trim() && p.slice(1).join("|").trim()) f.links[p[0].trim()] = p.slice(1).join("|").trim();
            });
          } else if (k === "services" || k === "containers" || k === "connections") f[k] = unlines(inp.value);
          else f[k] = inp.value.trim();
          if (k === "name") ed.querySelector(".nm").firstChild.textContent = f.name;
          if (k === "color") ed.querySelector(".swatch").style.background = f.color;
        };
      });
      var rm = ed.querySelector("[data-remove]");
      rm.onclick = function () { if (confirm("Remove " + f.name + " from the dashboard?")) { S.draft.feeds.splice(i, 1); renderEditor(); } };
      ed.querySelectorAll("[data-move]").forEach(function (b) {
        b.onclick = function () {
          var j = i + +b.dataset.move; if (j < 0 || j >= S.draft.feeds.length) return;
          var tmp = S.draft.feeds[i]; S.draft.feeds[i] = S.draft.feeds[j]; S.draft.feeds[j] = tmp; renderEditor();
          box.querySelectorAll(".ed")[j].querySelector(".ed-b").hidden = false;
        };
      });
    });
  }
  function field(label, key, val) { return '<label class="field"><span>' + esc(label) + '</span><input data-f="' + key + '" value="' + esc(val || "") + '"></label>'; }
  function area(label, key, val) { return '<label class="field full"><span>' + esc(label) + '</span><textarea rows="' + Math.max(2, String(val || "").split("\n").length + 1) + '" data-f="' + key + '" spellcheck="false">' + esc(val || "") + "</textarea></label>"; }
  function addFeed() {
    var k = $("addSelect").value, f;
    if (k === "__custom") {
      f = { key: "custom-" + Date.now().toString(36), name: "New feed", enabled: true, color: "#9887ef", id: "", user: "",
            services: [], containers: [], connections: [], integration: "", links: { "Map": "https://" }, notes: "" };
    } else {
      var t = S.catalog[k];
      if (S.draft.feeds.some(function (x) { return x.key === k; }) && !confirm(t.name + " is already in the list. Add another copy?")) return;
      f = { key: k, name: t.name, enabled: true, color: t.color, id: "", user: "", services: (t.services || []).slice(),
            containers: (t.containers || []).slice(), connections: (t.connections || []).slice(), integration: t.integration || "",
            links: JSON.parse(JSON.stringify(t.links || {})), notes: "" };
    }
    S.draft.feeds.push(f);
    renderEditor();
    var eds = $("feedEditor").querySelectorAll(".ed"); var last = eds[eds.length - 1];
    last.querySelector(".ed-b").hidden = false; last.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  function save() {
    S.draft.title = $("cfgTitle").value.trim() || "ADS-B Pi";
    $("saveMsg").textContent = "Saving…";
    fetch("api/config", { method: "POST", headers: { "Content-Type": "application/json" },
                          body: JSON.stringify({ title: S.draft.title, feeds: S.draft.feeds, rpimonitor_enabled: $("cfgRpimon").checked }) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.status); return j; }); })
      .then(function () { $("saveMsg").textContent = "Saved ✓"; return loadConfig(); })
      .then(function () { setTimeout(closeDrawer, 400); loadStatus(); })
      .catch(function (e) { $("saveMsg").textContent = "Save failed: " + e.message; });
  }

  // ------------------------------------------------------------------ loading
  function loadConfig() {
    return getJSON("api/config").then(function (j) {
      S.config = j.config; S.catalog = j.catalog; S.editable = j.editable;
      renderLocalLinks();
      if (S.status) renderFeeds();
    });
  }
  function loadStatus() {
    return getJSON("api/status").then(function (st) {
      S.status = st; S.lastOk = Date.now();
      renderHeader(); renderLocalLinks(); renderKpis(); renderFeeds(); renderRpiMonitor(); renderSystem();
    }).catch(function () {
      if (S.status) renderHeader();
      else $("subtitle").innerHTML = '<span class="live stale"></span>Can’t reach the dashboard service';
    });
  }
  function loadHistory() {
    return getJSON("api/history").then(function (h) { S.history = h; renderCharts(); }).catch(function () {});
  }

  // ------------------------------------------------------------------ wiring
  function segment(id, key) {
    $(id).querySelectorAll("button").forEach(function (b) {
      b.onclick = function () {
        $(id).querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x === b); });
        S[key] = +b.dataset.n; store(key, b.dataset.n); renderCharts();
      };
      if (store(key) === b.dataset.n) b.click();
    });
  }
  function applyTheme(t) { if (t) document.documentElement.setAttribute("data-theme", t); }
  applyTheme(store("theme"));
  $("themeBtn").onclick = function () {
    var cur = document.documentElement.getAttribute("data-theme") ||
      (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    var next = cur === "dark" ? "light" : "dark";
    applyTheme(next); store("theme", next);
  };
  $("settingsBtn").onclick = openDrawer;
  $("closeDrawer").onclick = $("cancelBtn").onclick = $("scrim").onclick = closeDrawer;
  $("addBtn").onclick = addFeed;
  $("saveBtn").onclick = save;
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeDrawer(); });
  segment("hourRange", "hourN"); segment("dayRange", "dayN");
  var rt; addEventListener("resize", function () { clearTimeout(rt); rt = setTimeout(renderCharts, 120); });

  loadConfig().then(loadStatus).then(loadHistory);
  setInterval(loadStatus, 10000);
  setInterval(loadHistory, 60000);
})();
