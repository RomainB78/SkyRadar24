(() => {
  "use strict";

  // ==================== ALTITUDE COLOR GRADIENT (FR24 SCALE) ====================
  const ALT_STOPS = [
    [0,     [255, 255, 255]], // White on ground
    [1200,  [255, 214,   0]], // Golden Yellow takeoff
    [4500,  [ 60, 230,  85]], // Bright Emerald
    [11000, [  0, 212, 224]], // Turquoise / Cyan
    [20000, [ 18, 138, 255]], // Sky Blue
    [30000, [ 58,  64, 255]], // Royal Blue / Indigo
    [40000, [205,  56, 255]], // Electric Violet / Purple
  ];

  function altToColor(altFt, onGround) {
    if (onGround || altFt <= 45) return "#ffffff";
    const alt = Math.max(50, Math.min(45000, altFt));
    for (let i = 0; i < ALT_STOPS.length - 1; i++) {
      const [a0, c0] = ALT_STOPS[i];
      const [a1, c1] = ALT_STOPS[i + 1];
      if (alt >= a0 && alt <= a1) {
        const t = (alt - a0) / Math.max(1, a1 - a0);
        const r = Math.round(c0[0] + (c1[0] - c0[0]) * t);
        const g = Math.round(c0[1] + (c1[1] - c0[1]) * t);
        const b = Math.round(c0[2] + (c1[2] - c0[2]) * t);
        return `rgb(${r},${g},${b})`;
      }
    }
    return "#cd38ff";
  }

  // ==================== SPHERICAL GREAT-CIRCLE INTERPOLATION ====================
  function greatCircleSegments(lat1, lon1, lat2, lon2, steps = 42) {
    const toRad = Math.PI / 180;
    const toDeg = 180 / Math.PI;
    const p1 = lat1 * toRad, l1 = lon1 * toRad;
    const p2 = lat2 * toRad, l2 = lon2 * toRad;
    const d = 2 * Math.asin(Math.sqrt(
      Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin((l2 - l1) / 2) ** 2
    ));
    if (d < 1e-6) return [[[lat1, lon1], [lat2, lon2]]];

    const pts = [];
    for (let i = 0; i <= steps; i++) {
      const f = i / steps;
      const A = Math.sin((1 - f) * d) / Math.sin(d);
      const B = Math.sin(f * d) / Math.sin(d);
      const x = A * Math.cos(p1) * Math.cos(l1) + B * Math.cos(p2) * Math.cos(l2);
      const y = A * Math.cos(p1) * Math.sin(l1) + B * Math.cos(p2) * Math.sin(l2);
      const z = A * Math.sin(p1) + B * Math.sin(p2);
      const lat = Math.atan2(z, Math.sqrt(x * x + y * y)) * toDeg;
      const lon = Math.atan2(y, x) * toDeg;
      pts.push([lat, lon]);
    }

    // Split across antimeridian to avoid horizontal screen tear
    const chunks = [[]];
    for (let i = 0; i < pts.length; i++) {
      const cur = pts[i];
      const chunk = chunks[chunks.length - 1];
      if (chunk.length > 0 && Math.abs(cur[1] - chunk[chunk.length - 1][1]) > 180) {
        chunks.push([cur]);
      } else {
        chunk.push(cur);
      }
    }
    return chunks;
  }

  // ==================== WEATHER SVG ICONS ====================
  function getWeatherSvg(kind) {
    const map = {
      clear: `<svg width="28" height="26" viewBox="0 0 28 26"><circle cx="14" cy="13" r="6" fill="#f59e0b"/><g stroke="#f59e0b" stroke-width="2" stroke-linecap="round"><line x1="14" y1="2" x2="14" y2="5"/><line x1="14" y1="21" x2="14" y2="24"/><line x1="3" y1="13" x2="6" y2="13"/><line x1="22" y1="13" x2="25" y2="13"/><line x1="6" y1="5" x2="8" y2="7"/><line x1="20" y1="19" x2="22" y2="21"/><line x1="22" y1="5" x2="20" y2="7"/><line x1="8" y1="19" x2="6" y2="21"/></g></svg>`,
      partly: `<svg width="28" height="26" viewBox="0 0 28 26"><circle cx="10" cy="10" r="4.5" fill="#f59e0b"/><path d="M9 21h12a4 4 0 0 0 .4-8A5.5 5.5 0 0 0 11 12a3.8 3.8 0 0 0-2 9z" fill="#94a3b8"/></svg>`,
      overcast: `<svg width="28" height="26" viewBox="0 0 28 26"><path d="M7 21h14a4.5 4.5 0 0 0 .4-9A6 6 0 0 0 10 10a4.3 4.3 0 0 0-3 11z" fill="#64748b"/></svg>`,
      fog: `<svg width="28" height="26" viewBox="0 0 28 26"><g stroke="#475569" stroke-width="2.4" stroke-linecap="round"><line x1="5" y1="9" x2="23" y2="9"/><line x1="3" y1="14" x2="25" y2="14"/><line x1="7" y1="19" x2="21" y2="19"/></g></svg>`,
      rain: `<svg width="28" height="26" viewBox="0 0 28 26"><path d="M7 16h14a4 4 0 0 0 .3-8A5.5 5.5 0 0 0 10.5 6.5 4 4 0 0 0 7 16z" fill="#64748b"/><g stroke="#0284c7" stroke-width="2" stroke-linecap="round"><line x1="9" y1="19" x2="8" y2="23"/><line x1="14" y1="19" x2="13" y2="23"/><line x1="19" y1="19" x2="18" y2="23"/></g></svg>`,
      storm: `<svg width="28" height="26" viewBox="0 0 28 26"><path d="M7 15h14a4 4 0 0 0 .3-8A5.5 5.5 0 0 0 10.5 5.5 4 4 0 0 0 7 15z" fill="#475569"/><polygon points="15,15 11,21 14,21 12,25 18,19 15,19" fill="#eab308"/></svg>`,
      snow: `<svg width="28" height="26" viewBox="0 0 28 26"><path d="M7 16h14a4 4 0 0 0 .3-8A5.5 5.5 0 0 0 10.5 6.5 4 4 0 0 0 7 16z" fill="#64748b"/><circle cx="10" cy="21" r="1.5" fill="#0ea5e9"/><circle cx="15" cy="22" r="1.5" fill="#0ea5e9"/><circle cx="20" cy="20.5" r="1.5" fill="#0ea5e9"/></svg>`,
    };
    return map[kind] || map.partly;
  }

  // ==================== APP STATE ====================
  let appState = null;
  let currentStyle = "fr24";
  let autoFollow = true;
  let hasInitialCenter = false;
  let currentAirportCode = "";
  let cachedAcftPhotoKey = "";
  let lastRenderedTrailCount = "";
  let lastChartPointsRef = [];
  let clientTrail = [];
  let clientChart = [];
  let cachedWaypoints = [];
  let cachedWpSig = "";
  let isRemoteClient = false;
  let wasInStandby = false;

  const localPrefs = (() => {
    try { return JSON.parse(localStorage.getItem("skyradar_prefs") || "{}"); }
    catch (_) { return {}; }
  })();

  // Replay state (Flightradar24 Playback mode)
  const replay = {
    active: false,
    playing: false,
    speed: 20,
    record: null,
    simTimeSec: 0,
    startTs: 0,
    endTs: 0,
    lastRafMs: 0,
    lastDrawMs: 0,
    rafId: null,
    cumNm: [],
    scrubbing: false,
  };

  let isUserZooming = false;

  // ==================== MAP & CANVAS LAYERS ====================
  const map = L.map("map", {
    center: [48.6, 4.2],
    zoom: 6,
    zoomControl: false,
    attributionControl: false,
    preferCanvas: true,
    zoomAnimation: true,
    fadeAnimation: false,
    markerZoomAnimation: true,
    worldCopyJump: true,
  });

  map.on("zoomstart", () => { isUserZooming = true; });
  map.on("zoomend", () => { isUserZooming = false; });

  const canvasRenderer = L.canvas({ padding: 0.35 });
  let tileLayer = null;

  function applyTileLayer(style) {
    currentStyle = style || "fr24";
    if (tileLayer) map.removeLayer(tileLayer);
    tileLayer = L.tileLayer(`/tiles/${currentStyle}/{z}/{x}/{y}`, {
      maxZoom: 18,
      minZoom: 2,
      updateWhenZooming: false,
      updateWhenIdle: true,
      keepBuffer: 4,
    }).addTo(map);
    document.querySelectorAll("#mapStyleButtons .style-opt").forEach((el) => {
      el.classList.toggle("active", el.dataset.style === currentStyle);
    });
  }
  applyTileLayer("fr24");

  // Single-canvas altitude-colored trail layer (padded + synced transform-origin: 0 0, zero zoom glitches)
  const AltitudeTrailLayer = L.Layer.extend({
    onAdd(m) {
      this._map = m;
      this._points = [];
      this._padRatio = 0.25;
      this._drawnNwLatLng = null;
      this._drawnZoom = null;
      this._canvas = L.DomUtil.create("canvas", "leaflet-layer leaflet-zoom-animated");
      this._canvas.style.pointerEvents = "none";
      this._canvas.style.transformOrigin = "0 0";
      this._ctx = this._canvas.getContext("2d");
      m.getPanes().overlayPane.appendChild(this._canvas);
      m.on("moveend viewreset zoomend resize", this._redraw, this);
      m.on("zoomanim", this._onZoomAnim, this);
      m.on("zoom", this._onZoomFallback, this);
      this._redraw();
    },
    onRemove(m) {
      L.DomUtil.remove(this._canvas);
      m.off("moveend viewreset zoomend resize", this._redraw, this);
      m.off("zoomanim", this._onZoomAnim, this);
      m.off("zoom", this._onZoomFallback, this);
    },
    setPoints(pts) {
      this._points = pts || [];
      this._redraw();
    },
    _onZoomAnim(e) {
      if (!this._map || !this._drawnNwLatLng || this._drawnZoom == null) return;
      const topLeft = this._map._latLngToNewLayerPoint(this._drawnNwLatLng, e.zoom, e.center);
      const scale = this._map.getZoomScale(e.zoom, this._drawnZoom);
      L.DomUtil.setTransform(this._canvas, topLeft, scale);
    },
    _onZoomFallback() {
      if (!this._map || this._map._animatingZoom || !this._drawnNwLatLng || this._drawnZoom == null) return;
      const topLeft = this._map.latLngToLayerPoint(this._drawnNwLatLng);
      const scale = this._map.getZoomScale(this._map.getZoom(), this._drawnZoom);
      L.DomUtil.setTransform(this._canvas, topLeft, scale);
    },
    _redraw() {
      if (!this._map) return;
      const size = this._map.getSize();
      if (!size || size.x <= 0 || size.y <= 0) return;

      const padX = Math.round(size.x * this._padRatio);
      const padY = Math.round(size.y * this._padRatio);
      const totalW = size.x + padX * 2;
      const totalH = size.y + padY * 2;
      const dpr = Math.min(2, window.devicePixelRatio || 1);

      const topLeft = this._map.containerPointToLayerPoint([-padX, -padY]);
      this._drawnNwLatLng = this._map.containerPointToLatLng([-padX, -padY]);
      this._drawnZoom = this._map.getZoom();

      L.DomUtil.setTransform(this._canvas, topLeft, 1);

      if (this._canvas.width !== Math.round(totalW * dpr) || this._canvas.height !== Math.round(totalH * dpr)) {
        this._canvas.width = Math.round(totalW * dpr);
        this._canvas.height = Math.round(totalH * dpr);
        this._canvas.style.width = `${totalW}px`;
        this._canvas.style.height = `${totalH}px`;
      }
      const ctx = this._ctx;
      ctx.setTransform(dpr, 0, 0, dpr, padX * dpr, padY * dpr);
      ctx.clearRect(-padX, -padY, totalW, totalH);

      const pts = this._points;
      if (!pts || pts.length < 2) return;

      const colorKey = (p) => (p.gnd || p.alt <= 45 ? -1 : Math.round(p.alt / 350) * 350);

      // Screen-space decimation (1.5 px threshold) keeps zoom/pan silky smooth on 10k-pt flights
      const proj = [];
      let prevX = 0, prevY = 0, prevCk = null;
      for (let i = 0; i < pts.length; i++) {
        const p = pts[i];
        const cp = this._map.latLngToContainerPoint([p.lat, p.lon]);
        const ck = colorKey(p);
        const jump = i > 0 && Math.abs(p.lon - pts[i - 1].lon) > 180;
        if (i === 0 || i === pts.length - 1 || jump || ck !== prevCk) {
          proj.push({ x: cp.x, y: cp.y, lon: p.lon, alt: p.alt, gnd: p.gnd, jump });
          prevX = cp.x;
          prevY = cp.y;
          prevCk = ck;
        } else {
          const dx = cp.x - prevX, dy = cp.y - prevY;
          if (dx * dx + dy * dy >= 2.25) {
            proj.push({ x: cp.x, y: cp.y, lon: p.lon, alt: p.alt, gnd: p.gnd, jump: false });
            prevX = cp.x;
            prevY = cp.y;
          }
        }
      }
      if (proj.length < 2) return;

      ctx.lineCap = "round";
      ctx.lineJoin = "round";

      // Pass 1: Continuous smooth outer dark casing (zero overlapping circle blobs!)
      ctx.save();
      ctx.globalAlpha = 0.52;
      ctx.strokeStyle = "#0f172a";
      ctx.lineWidth = 6.2;
      ctx.beginPath();
      ctx.moveTo(proj[0].x, proj[0].y);
      for (let i = 1; i < proj.length; i++) {
        if (proj[i].jump) {
          ctx.moveTo(proj[i].x, proj[i].y);
        } else {
          ctx.lineTo(proj[i].x, proj[i].y);
        }
      }
      ctx.stroke();
      ctx.restore();

      // Pass 2: Contiguous batched colored paths at full opacity (crisp, bright, zero vertex dots!)
      ctx.globalAlpha = 1.0;
      ctx.lineWidth = 3.5;

      let curKey = colorKey(proj[1]);
      let curCol = altToColor(curKey, curKey < 0);
      ctx.beginPath();
      ctx.moveTo(proj[0].x, proj[0].y);

      for (let i = 1; i < proj.length; i++) {
        const jump = proj[i].jump;
        const k = colorKey(proj[i]);
        if (k !== curKey || jump) {
          ctx.strokeStyle = curCol;
          ctx.stroke();
          curKey = k;
          curCol = altToColor(curKey, curKey < 0);
          ctx.beginPath();
          ctx.moveTo(jump ? proj[i].x : proj[i - 1].x, jump ? proj[i].y : proj[i - 1].y);
        }
        ctx.lineTo(proj[i].x, proj[i].y);
      }
      ctx.strokeStyle = curCol;
      ctx.stroke();
    },
  });

  const routeLayerGroup = L.layerGroup().addTo(map);
  const wptLayerGroup = L.layerGroup().addTo(map);
  const trailLayer = new AltitudeTrailLayer().addTo(map);
  const airportPinsGroup = L.layerGroup().addTo(map);
  const aiTrafficGroup = L.layerGroup().addTo(map);

  // Single lightweight throttled trail hover inspector
  let lastHoverCheck = 0;
  map.on("mousemove", (e) => {
    const now = performance.now();
    if (now - lastHoverCheck < 45) return;
    lastHoverCheck = now;
    const pts = appState?.trail;
    const tt = document.getElementById("trailTooltip");
    if (!pts || pts.length < 2) {
      tt.classList.add("hidden");
      return;
    }
    const mx = e.containerPoint.x, my = e.containerPoint.y;
    let best = null, bestD2 = 100; // 10px radius squared
    for (let i = 0; i < pts.length; i++) {
      const cp = map.latLngToContainerPoint([pts[i].lat, pts[i].lon]);
      const dx = cp.x - mx, dy = cp.y - my;
      const d2 = dx * dx + dy * dy;
      if (d2 < bestD2) {
        bestD2 = d2;
        best = pts[i];
      }
    }
    if (best) {
      tt.textContent = `${fmtNum(best.alt)} ft • ${best.vs > 0 ? "+" : ""}${best.vs} fpm • ${best.gs} kt`;
      tt.style.left = `${e.originalEvent.clientX + 12}px`;
      tt.style.top = `${e.originalEvent.clientY - 24}px`;
      tt.classList.remove("hidden");
    } else {
      tt.classList.add("hidden");
    }
  });

  let planeMarker = null;
  let planeMarkerKey = "";
  let lastOrigKey = "";
  let lastDestKey = "";
  let lastWptKey = "";
  let lastGcKey = "";

  // User dragging disengages auto-follow cleanly (re-enables in 1 click on Avion!)
  map.on("dragstart", () => {
    if (autoFollow) setAutoFollow(false);
  });

  function setAutoFollow(val) {
    autoFollow = Boolean(val);
    const btn = document.getElementById("btnRecenter");
    btn.classList.toggle("active", autoFollow);
    saveConfigPatch({ auto_follow: autoFollow });
  }

  function makePlaneIcon(hdgDeg, callsign, isUser, isHeavy) {
    const size = isUser ? (isHeavy ? 34 : 30) : 22;
    const fill = isUser ? "#ef3e36" : "#f5c328";
    const stroke = isUser ? "#ffffff" : "#242933";
    const badgeHtml = callsign
      ? `<div class="callsign-tag ${isUser ? "" : "small-ai"}">${escapeHtml(callsign)}</div>`
      : "";
    return L.divIcon({
      className: "fr24-plane-wrap",
      iconSize: [size, size],
      iconAnchor: [size / 2, size / 2],
      html: `<div class="plane-marker-inner" style="width:${size}px;height:${size}px;">
        <svg class="plane-svg-rot" viewBox="0 0 32 32" width="${size}" height="${size}" style="transform:rotate(${hdgDeg}deg);filter:drop-shadow(0 2px 4px rgba(0,0,0,0.45));">
          <path d="M16 2 L18.3 11.2 L28.5 17.5 L28.5 20.5 L18.3 17 L18.1 24.5 L22.2 27.5 L22.2 29.6 L16 27.8 L9.8 29.6 L9.8 27.5 L13.9 24.5 L13.7 17 L3.5 20.5 L3.5 17.5 L13.7 11.2 Z"
                fill="${fill}" stroke="${stroke}" stroke-width="1.3" stroke-linejoin="round"/>
        </svg>
        ${badgeHtml}
      </div>`,
    });
  }

  function makeAirportPinIcon(ap) {
    const label = ap.iata ? `${ap.iata} / ${ap.icao}` : ap.icao;
    return L.divIcon({
      className: "ap-pin-wrap",
      iconSize: [70, 42],
      iconAnchor: [35, 13],
      html: `<div class="ap-pin">
        <div class="ap-pin-circle">✈</div>
        <div class="ap-pin-label">${escapeHtml(label)}</div>
      </div>`,
    });
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtNum(n) {
    if (n === null || n === undefined || Number.isNaN(n)) return "--";
    return Math.round(n).toLocaleString("fr-FR");
  }

  // ==================== RENDERING ENGINE ====================
  function mergeDeltaAndRender(st) {
    isRemoteClient = Boolean(st.is_remote);
    document.body.classList.toggle("is-remote", isRemoteClient);

    if (st.trail_mode === "delta") {
      if (st.trail_from === clientTrail.length) {
        if (st.trail && st.trail.length) clientTrail.push(...st.trail);
      } else {
        // Out of sync -> re-fetch full state next tick cleanly
        clientTrail = [];
      }
      st.trail = clientTrail;
    } else {
      clientTrail = Array.isArray(st.trail) ? st.trail.slice() : [];
      st.trail = clientTrail;
    }

    if (st.chart_mode === "delta") {
      if (st.chart_from === clientChart.length && st.chart && st.chart.length) {
        clientChart.push(...st.chart);
      }
      st.chart = clientChart;
    } else {
      clientChart = Array.isArray(st.chart) ? st.chart.slice() : [];
      st.chart = clientChart;
    }

    const rt = st.route || {};
    if (rt.waypoints === null) {
      rt.waypoints = cachedWaypoints;
    } else if (Array.isArray(rt.waypoints)) {
      cachedWaypoints = rt.waypoints;
      cachedWpSig = rt.wp_sig || "";
    }

    if (isRemoteClient) {
      st.config = { ...(st.config || {}), ...localPrefs };
    }
    renderState(st);
  }

  function renderState(st) {
    appState = st;
    const cfg = st.config || {};
    const metric = cfg.units === "metric";
    const ac = st.aircraft || {};
    const rt = st.route || {};
    const sim = st.sim || {};

    // 1. Top bar
    document.getElementById("utcClock").textContent = st.utc_str || "--:-- UTC";
    const pill = document.getElementById("simStatusPill");
    const stTxt = document.getElementById("simStatusText");
    pill.classList.remove("connected", "demo", "disconnected", "replay");
    if (st.is_replay) {
      pill.classList.add("replay");
      stTxt.textContent = `REPLAY • ${ac.callsign || "VOL"}`;
      document.getElementById("btnExitReplay").classList.remove("hidden");
    } else {
      document.getElementById("btnExitReplay").classList.add("hidden");
      if (sim.connected) {
        pill.classList.add("connected");
        stTxt.textContent = sim.paused ? "MSFS (PAUSE)" : "MSFS CONNECTÉ";
      } else {
        pill.classList.add("disconnected");
        stTxt.textContent = "EN ATTENTE DE MSFS";
      }
    }

    const isStandby = !st.is_replay && (Boolean(sim.standby) || (!ac.has_position && !rt.origin));
    const canClose = !st.is_replay && !isStandby && Boolean(sim.flight_ready_to_close);
    document.getElementById("btnCloseFlight").style.opacity = canClose ? "1" : "0.7";
    const btnCloseTop = document.getElementById("btnCloseFlightTop");
    if (btnCloseTop) btnCloseTop.classList.toggle("hidden", Boolean(st.is_replay) || isStandby);
    document.getElementById("btnSimBriefSync").classList.toggle("hidden", Boolean(st.is_replay));
    document.getElementById("flightCompleteBanner").classList.toggle("hidden", st.is_replay || !sim.landed);

    if (isStandby) {
      wasInStandby = true;
      document.getElementById("flightPanel").classList.add("hidden");
      document.getElementById("reopenFlightChip").classList.add("hidden");
    } else if (wasInStandby) {
      wasInStandby = false;
      hasInitialCenter = false;
      if (document.getElementById("airportPanel").classList.contains("hidden") && cfg.panel_open !== false) {
        document.getElementById("flightPanel").classList.remove("hidden");
      }
    }

    document.getElementById("sbDot").classList.toggle("ready", Boolean(rt.simbrief_ready));

    // Sync config UI controls once
    if (cfg.map_style && cfg.map_style !== currentStyle && !document.getElementById("layersPopover").dataset.dirty) {
      applyTileLayer(cfg.map_style);
    }
    document.getElementById("chkWaypoints").checked = cfg.show_waypoints !== false;
    document.getElementById("chkGreatCircle").checked = cfg.show_great_circle !== false;
    document.getElementById("chkAiTraffic").checked = cfg.show_ai_traffic === true;
    if (cfg.auto_follow !== undefined) {
      autoFollow = Boolean(cfg.auto_follow);
      document.getElementById("btnRecenter").classList.toggle("active", autoFollow);
    }

    // 2. Flight Panel Header & Hero
    document.getElementById("fpCallsign").textContent = ac.callsign || "SKYSIM";
    document.getElementById("fpFlightNum").textContent = ac.flight_number || ac.callsign || "---";
    document.getElementById("fpAcftIcao").textContent = ac.icao_type || "---";
    document.getElementById("fpAirline").textContent = ac.airline || "Flight Simulator";
    document.getElementById("fpPhase").textContent = ac.phase || "EN ATTENTE";
    document.getElementById("fpHeroReg").textContent = `REG ${ac.reg || "---"}`;
    document.getElementById("fpHeroSqk").textContent = `SQK ${ac.xpdr || "2000"}`;

    document.getElementById("chipCallsign").textContent = ac.callsign || "SKYSIM";
    const oTag = rt.origin ? (rt.origin.iata || rt.origin.icao) : "---";
    const dTag = rt.destination ? (rt.destination.iata || rt.destination.icao) : "---";
    document.getElementById("chipRoute").textContent = `${oTag} ✈ ${dTag}`;

    // Aircraft photo fetch (once per reg + airline + aircraft type)
    const pKey = `${ac.reg || ""}|${ac.airline || ""}|${ac.icao_type || ""}|${ac.type_name || ""}`;
    if ((ac.reg || ac.type_name) && pKey !== cachedAcftPhotoKey) {
      cachedAcftPhotoKey = pKey;
      fetch(`/api/aircraft-photo?icao=${encodeURIComponent(ac.icao_type || "")}&name=${encodeURIComponent(ac.type_name || "")}&reg=${encodeURIComponent(ac.reg || "")}&airline=${encodeURIComponent(ac.airline || "")}`)
        .then((r) => r.json())
        .then((d) => {
          const img = document.getElementById("fpHeroImg");
          const fb = document.getElementById("fpHeroFallback");
          if (d && d.url) {
            img.src = d.url;
            img.classList.remove("hidden");
            fb.classList.add("hidden");
          } else {
            img.classList.add("hidden");
            fb.classList.remove("hidden");
          }
        })
        .catch(() => {});
    }

    const tm = rt.times || {};
    // 3. Split Airport Card
    if (rt.origin) {
      document.getElementById("origCode").textContent = rt.origin.iata || rt.origin.icao;
      document.getElementById("origCity").textContent = rt.origin.city || rt.origin.name;
      document.getElementById("origSub").textContent = `${rt.origin.icao}${rt.origin_rwy ? " • RWY " + rt.origin_rwy : ""} • ${tm.orig_tz || "UTC"}`;
    } else {
      document.getElementById("origCode").textContent = "---";
      document.getElementById("origCity").textContent = "DÉPART";
      document.getElementById("origSub").textContent = "OFP / Manuel";
    }
    if (rt.destination) {
      document.getElementById("destCode").textContent = rt.destination.iata || rt.destination.icao;
      document.getElementById("destCity").textContent = rt.destination.city || rt.destination.name;
      document.getElementById("destSub").textContent = `${rt.destination.icao}${rt.dest_rwy ? " • RWY " + rt.dest_rwy : ""} • ${tm.dest_tz || "UTC"}`;
    } else {
      document.getElementById("destCode").textContent = "---";
      document.getElementById("destCity").textContent = "ARRIVÉE";
      document.getElementById("destSub").textContent = "OFP / Manuel";
    }

    document.getElementById("tmSchedOut").textContent = `${tm.sched_out || "--:--"}`;
    document.getElementById("tmSchedIn").textContent = `${tm.sched_in || "--:--"}`;
    document.getElementById("tmActualOut").textContent = `${tm.actual_out || "--:--"}`;
    document.getElementById("tmEstIn").textContent = `${tm.est_in || "--:--"}`;

    const pct = rt.progress_pct || 0;
    document.getElementById("fpProgFill").style.width = `${pct}%`;
    document.getElementById("fpProgPlane").style.left = `${pct}%`;
    const distUnit = metric ? "km" : "NM";
    const fDist = rt.dist_flown_nm != null ? fmtNum(metric ? rt.dist_flown_nm * 1.852 : rt.dist_flown_nm) : "--";
    const rDist = rt.dist_rem_nm != null ? fmtNum(metric ? rt.dist_rem_nm * 1.852 : rt.dist_rem_nm) : "--";
    document.getElementById("fpFlownInfo").textContent = `${fDist} ${distUnit} • ${rt.elapsed_str || "00:00:00"}`;
    document.getElementById("fpRemInfo").textContent = `${rDist} ${distUnit} • dans ${rt.rem_str || "--:--:--"}`;

    // 4. Info & Telemetry Fields
    document.getElementById("valAcftType").textContent = `${ac.type_name || "---"} (${ac.icao_type || "--"})`;
    document.getElementById("valReg").textContent = ac.reg || "---";
    document.getElementById("valXpdr").textContent = `${ac.xpdr || "2000"}${ac.heavy ? " (HEAVY)" : ""}`;

    const meta = rt.meta || {};
    document.getElementById("valCruiseInfo").textContent = meta.cruise_ft
      ? `FL${Math.round(meta.cruise_ft / 100)}${meta.cost_index ? " • CI " + meta.cost_index : ""}`
      : (ac.alt_baro_ft >= 10000 ? ac.flight_level : "---");
    document.getElementById("valPlanSrc").textContent = meta.source || "AUTO";
    document.getElementById("valRouteStr").textContent = meta.route_str
      ? meta.route_str
      : rt.origin && rt.destination
        ? `${rt.origin.icao} → ${rt.destination.icao}`
        : "Aucun OFP actif — cliquer sur ✎ ou SimBrief";

    // Telemetry numbers
    const altMain = metric ? `${fmtNum(ac.alt_baro_ft * 0.3048)} m` : `${fmtNum(ac.alt_baro_ft)} ft`;
    document.getElementById("valAltBaro").textContent = ac.alt_baro_ft >= 5000 ? `${altMain} (${ac.flight_level})` : altMain;

    const vsEl = document.getElementById("valVS");
    const vsVal = ac.vs_fpm || 0;
    vsEl.textContent = `${vsVal > 0 ? "+" : ""}${fmtNum(vsVal)} fpm`;
    vsEl.classList.remove("vs-up", "vs-dn");
    if (vsVal >= 120) vsEl.classList.add("vs-up");
    else if (vsVal <= -120) vsEl.classList.add("vs-dn");

    document.getElementById("valAltGpsAgl").textContent = `${fmtNum(ac.alt_gps_ft)} / ${fmtNum(ac.alt_agl_ft)} ft`;
    document.getElementById("valTrackHdg").textContent = `${Math.round(ac.track || 0)}° / ${Math.round(ac.hdg_mag || 0)}°`;

    document.getElementById("valGS").textContent = metric
      ? `${fmtNum(ac.gs_kmh)} km/h (${ac.gs_kt} kt)`
      : `${fmtNum(ac.gs_kt)} kt (${fmtNum(ac.gs_kmh)} km/h)`;

    document.getElementById("valAirspeeds").textContent = `${ac.ias_kt || 0} / ${ac.tas_kt || 0} kt${ac.mach >= 0.35 ? " • M" + ac.mach.toFixed(2) : ""}`;
    document.getElementById("valWindOat").textContent = ac.has_position
      ? `${ac.wind_dir || 0}°/${ac.wind_kt || 0} kt • ${ac.oat_c ?? "--"}°C`
      : "---";
    document.getElementById("valQnhAp").textContent = ac.has_position
      ? `${ac.qnh_hpa || 1013} hPa • ${ac.ap_master ? "AP " + fmtNum(ac.ap_alt_ft) + "ft" : (ac.mach >= 0.35 ? "M" + ac.mach.toFixed(2) : (ac.on_ground ? "SOL" : "AP MAN"))}`
      : "---";
    document.getElementById("valFuel").textContent = ac.fuel_kg != null
      ? `${fmtNum(ac.fuel_kg)} kg (TOT ${fmtNum((ac.weight_kg || 0) / 1000)} t)`
      : "---";
    document.getElementById("valNextWp").textContent = ac.gps_next_id
      ? `${ac.gps_next_id}${ac.gps_wp_dist_nm != null ? " (" + ac.gps_wp_dist_nm + " NM)" : ""}`
      : "---";

    // 5. Render Chart (with playback cursor line in Replay mode)
    lastChartPointsRef = st.chart || [];
    const cursorFrac = st.is_replay && replay.endTs > replay.startTs
      ? Math.max(0, Math.min(1, (replay.simTimeSec - replay.startTs) / (replay.endTs - replay.startTs)))
      : null;
    drawTelemetryChart(lastChartPointsRef, metric, cursorFrac);

    // 6. Render Map Layers
    updateMapObjects(st, cfg);
  }

  function updateMapObjects(st, cfg) {
    const ac = st.aircraft || {};
    const rt = st.route || {};
    const trail = st.trail || [];

    // Airport Pins (only redraw when origin/dest changed)
    const oKey = rt.origin ? rt.origin.icao : "";
    const dKey = rt.destination ? rt.destination.icao : "";
    if (oKey !== lastOrigKey || dKey !== lastDestKey) {
      lastOrigKey = oKey;
      lastDestKey = dKey;
      airportPinsGroup.clearLayers();
      if (rt.origin) {
        const mOrig = L.marker([rt.origin.lat, rt.origin.lon], {
          icon: makeAirportPinIcon(rt.origin),
          zIndexOffset: 200,
        }).addTo(airportPinsGroup);
        mOrig.on("click", () => openAirportWeather(rt.origin.icao, false));
      }
      if (rt.destination) {
        const mDest = L.marker([rt.destination.lat, rt.destination.lon], {
          icon: makeAirportPinIcon(rt.destination),
          zIndexOffset: 200,
        }).addTo(airportPinsGroup);
        mDest.on("click", () => openAirportWeather(rt.destination.icao, false));
      }
    }

    // Waypoints Layer
    const showWpt = cfg.show_waypoints !== false;
    const wpts = rt.waypoints || [];
    const wKey = `${showWpt}|${wpts.length}|${wpts[0]?.ident || ""}|${wpts[wpts.length - 1]?.ident || ""}`;
    if (wKey !== lastWptKey) {
      lastWptKey = wKey;
      wptLayerGroup.clearLayers();
      if (showWpt && wpts.length >= 2) {
        const coords = wpts.map((w) => [w.lat, w.lon]);
        L.polyline(coords, {
          renderer: canvasRenderer,
          color: "#0284c7",
          weight: 1.6,
          opacity: 0.45,
          dashArray: "3, 5",
        }).addTo(wptLayerGroup);

        const step = wpts.length > 35 ? Math.ceil(wpts.length / 26) : 1;
        wpts.forEach((w, idx) => {
          if (idx % step !== 0) return;
          L.circleMarker([w.lat, w.lon], {
            renderer: canvasRenderer,
            radius: 3.2,
            color: "#0f172a",
            weight: 1,
            fillColor: "#38bdf8",
            fillOpacity: 0.85,
          })
            .bindTooltip(`${w.ident} (${w.alt_ft} ft)`, { direction: "top", opacity: 0.9 })
            .addTo(wptLayerGroup);
        });
      }
    }

    // Dashed Great-Circle Line Ahead of Aircraft
    const showGc = cfg.show_great_circle !== false;
    const gcLat = ac.has_position ? ac.lat : (rt.origin ? rt.origin.lat : null);
    const gcLon = ac.has_position ? ac.lon : (rt.origin ? rt.origin.lon : null);
    const gcKey = showGc && rt.destination && gcLat != null
      ? `${gcLat.toFixed(2)},${gcLon.toFixed(2)}->${rt.destination.icao}`
      : "none";
    if (gcKey !== lastGcKey) {
      lastGcKey = gcKey;
      routeLayerGroup.clearLayers();
      if (gcKey !== "none") {
        const segs = greatCircleSegments(gcLat, gcLon, rt.destination.lat, rt.destination.lon, 40);
        segs.forEach((line) => {
          L.polyline(line, {
            renderer: canvasRenderer,
            color: "#2b3642",
            weight: 2.0,
            opacity: 0.72,
            dashArray: "6, 7",
          }).addTo(routeLayerGroup);
        });
      }
    }

    // Altitude-Colored Flown Trail (fast single canvas, zero dots!)
    const lastPt = trail.length ? trail[trail.length - 1] : null;
    const tKey = `${trail.length}|${lastPt ? lastPt.lat + "," + lastPt.lon + "," + lastPt.alt : ""}`;
    if (tKey !== lastRenderedTrailCount) {
      lastRenderedTrailCount = tKey;
      trailLayer.setPoints(trail);
    }

    // User Aircraft Marker
    if (ac.has_position || (rt.origin && !hasInitialCenter)) {
      const pos = [ac.lat, ac.lon];
      const hdg = ac.track || ac.hdg_true || 0;
      const isHeavy = ac.heavy || ["A388", "B748", "B744", "A35K", "B77W"].includes(ac.icao_type);
      const pmKey = `${isHeavy}|${ac.callsign || ""}`;
      if (!planeMarker) {
        planeMarker = L.marker(pos, { icon: makePlaneIcon(hdg, ac.callsign, true, isHeavy), zIndexOffset: 500 }).addTo(map);
        planeMarker.on("click", () => toggleFlightPanel(true));
        planeMarkerKey = pmKey;
      } else {
        planeMarker.setLatLng(pos);
        if (pmKey !== planeMarkerKey) {
          planeMarker.setIcon(makePlaneIcon(hdg, ac.callsign, true, isHeavy));
          planeMarkerKey = pmKey;
        } else {
          const el = planeMarker.getElement();
          const svg = el ? el.querySelector(".plane-svg-rot") : null;
          if (svg) svg.style.transform = `rotate(${hdg.toFixed(1)}deg)`;
        }
      }

      if (!hasInitialCenter) {
        hasInitialCenter = true;
        map.setView(pos, ac.on_ground ? 13 : 7, { animate: false });
      } else if (autoFollow && !isUserZooming && !map._animatingZoom) {
        map.panTo(pos, { animate: true, duration: 0.45 });
      }
    } else if (!st.is_replay && planeMarker) {
      map.removeLayer(planeMarker);
      planeMarker = null;
      planeMarkerKey = "";
    }

    // Nearby MSFS / FSLTL AI Traffic
    aiTrafficGroup.clearLayers();
    if (cfg.show_ai_traffic === true && Array.isArray(st.ai_aircraft)) {
      st.ai_aircraft.forEach((ai) => {
        const m = L.marker([ai.lat, ai.lon], {
          icon: makePlaneIcon(ai.hdg || 0, ai.callsign, false, false),
          zIndexOffset: 280,
        }).addTo(aiTrafficGroup);
        m.bindTooltip(
          `<b>${escapeHtml(ai.callsign)}</b> (${escapeHtml(ai.model || "AI")})<br>${fmtNum(ai.alt_ft)} ft • ${ai.gs_kt} kt`,
          { direction: "top" }
        );
      });
    }
  }

  // ==================== SPEED & ALTITUDE CANVAS CHART ====================
  let lastChartDrawSig = "";
  function drawTelemetryChart(points, metric, cursorFrac = null) {
    const cvs = document.getElementById("telemetryChart");
    if (!cvs) return;
    const len = points ? points.length : 0;
    const cSig = `${len}|${metric ? 1 : 0}|${cursorFrac != null ? cursorFrac.toFixed(3) : ""}|${len ? points[len - 1].alt : ""}`;
    if (cSig === lastChartDrawSig) return;
    lastChartDrawSig = cSig;
    const ctx = cvs.getContext("2d");
    const w = cvs.width, h = cvs.height;
    ctx.clearRect(0, 0, w, h);

    document.getElementById("lblAltUnit").textContent = metric ? "m" : "ft";
    document.getElementById("lblSpdUnit").textContent = metric ? "km/h" : "kt";

    if (!points || points.length < 2) {
      ctx.fillStyle = "#64748b";
      ctx.font = "11px Segoe UI";
      ctx.fillText("En attente de points de vol...", 16, h / 2);
      return;
    }

    const padL = 34, padR = 30, padT = 10, padB = 18;
    const pw = w - padL - padR;
    const ph = h - padT - padB;

    const alts = points.map((p) => metric ? p.alt * 0.3048 : p.alt);
    const spds = points.map((p) => metric ? p.gs * 1.852 : p.gs);
    const maxAlt = Math.max(metric ? 1500 : 5000, Math.ceil(Math.max(...alts) / 1000) * 1000);
    const maxSpd = Math.max(metric ? 600 : 350, Math.ceil(Math.max(...spds) / 50) * 50);

    // Subtle horizontal grid
    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 1;
    for (let i = 0; i <= 3; i++) {
      const y = padT + (ph * i) / 3;
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(padL + pw, y);
      ctx.stroke();

      const lblAlt = Math.round(maxAlt * (1 - i / 3));
      ctx.fillStyle = "#0284c7";
      ctx.font = "9px Segoe UI";
      ctx.fillText(lblAlt >= 1000 ? `${Math.round(lblAlt / 1000)}k` : `${lblAlt}`, 3, y + 3);

      const lblSpd = Math.round(maxSpd * (1 - i / 3));
      ctx.fillStyle = "#d97706";
      ctx.fillText(`${lblSpd}`, padL + pw + 4, y + 3);
    }

    // Altitude filled curve
    ctx.beginPath();
    points.forEach((_, idx) => {
      const x = padL + (idx / (points.length - 1)) * pw;
      const y = padT + ph - (alts[idx] / maxAlt) * ph;
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.lineTo(padL + pw, padT + ph);
    ctx.lineTo(padL, padT + ph);
    ctx.closePath();
    const grad = ctx.createLinearGradient(0, padT, 0, padT + ph);
    grad.addColorStop(0, "rgba(14, 165, 233, 0.30)");
    grad.addColorStop(1, "rgba(14, 165, 233, 0.03)");
    ctx.fillStyle = grad;
    ctx.fill();

    // Altitude stroke
    ctx.beginPath();
    points.forEach((_, idx) => {
      const x = padL + (idx / (points.length - 1)) * pw;
      const y = padT + ph - (alts[idx] / maxAlt) * ph;
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = "#0284c7";
    ctx.lineWidth = 2;
    ctx.stroke();

    // Speed stroke
    ctx.beginPath();
    points.forEach((_, idx) => {
      const x = padL + (idx / (points.length - 1)) * pw;
      const y = padT + ph - (spds[idx] / maxSpd) * ph;
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = "#f59e0b";
    ctx.lineWidth = 1.7;
    ctx.stroke();

    if (cursorFrac != null) {
      const cx = padL + Math.max(0, Math.min(1, cursorFrac)) * pw;
      ctx.save();
      ctx.strokeStyle = "#9333ea";
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(cx, padT);
      ctx.lineTo(cx, padT + ph);
      ctx.stroke();
      ctx.restore();
    }
  }

  document.getElementById("telemetryChart").addEventListener("mousemove", (e) => {
    if (!lastChartPointsRef || lastChartPointsRef.length < 2) return;
    const rect = e.target.getBoundingClientRect();
    const relX = Math.max(0, Math.min(1, (e.clientX - rect.left - 34) / Math.max(1, rect.width - 64)));
    const idx = Math.round(relX * (lastChartPointsRef.length - 1));
    const pt = lastChartPointsRef[idx];
    if (pt) {
      document.getElementById("chartHoverReadout").textContent = `${fmtNum(pt.alt)} ft • ${pt.gs} kt`;
    }
  });

  // ==================== AIRPORT WEATHER PANEL ====================
  function openAirportWeather(icao, panToIt = true, forceRefresh = false) {
    if (!icao) return;
    currentAirportCode = icao.toUpperCase();
    document.getElementById("flightPanel").classList.add("hidden");
    document.getElementById("airportPanel").classList.remove("hidden");
    document.getElementById("reopenFlightChip").classList.add("hidden");

    document.getElementById("apTitleName").textContent = `Chargement ${currentAirportCode}...`;
    document.getElementById("apBannerCode").textContent = currentAirportCode;
    document.getElementById("apPhotoImg").classList.add("hidden");
    document.getElementById("apBannerFallback").classList.remove("hidden");
    document.getElementById("metarRaw").textContent = "Récupération METAR en cours...";
    document.getElementById("tafBlocks").innerHTML = `<div class="taf-empty">Récupération TAF en cours...</div>`;

    fetch(`/api/airport/${encodeURIComponent(currentAirportCode)}?refresh=${forceRefresh ? 1 : 0}`)
      .then((r) => r.json())
      .then((data) => renderAirportWeather(data, panToIt))
      .catch(() => {
        document.getElementById("metarRaw").textContent = "Erreur lors du chargement météo.";
      });
  }

  function renderAirportWeather(data, panToIt) {
    const ap = data.airport || {};
    const m = data.metar || {};
    const t = data.taf || {};

    currentAirportCode = ap.icao || currentAirportCode;
    document.getElementById("apTitleName").textContent = ap.name || currentAirportCode;
    document.getElementById("apCountry").textContent = ap.country || "--";
    document.getElementById("apIataIcao").textContent = ap.iata ? `${ap.iata} / ${ap.icao}` : ap.icao;

    const catEl = document.getElementById("apFltCat");
    const cat = m.flight_category || "N/D";
    catEl.textContent = cat;
    catEl.className = `flt-cat-badge cat-${cat}`;

    document.getElementById("apTimeElev").textContent = `${data.local_time || "--:-- LT"} | ${data.local_date || ""} | Élév. ${fmtNum(ap.elev)} ft (${data.tz_offset_str || "UTC"})`;

    const img = document.getElementById("apPhotoImg");
    const fb = document.getElementById("apBannerFallback");
    document.getElementById("apBannerCode").textContent = ap.iata ? `${ap.iata} • ${ap.icao}` : ap.icao;
    if (data.photo_url) {
      img.src = data.photo_url;
      img.classList.remove("hidden");
      fb.classList.add("hidden");
    } else {
      img.classList.add("hidden");
      fb.classList.remove("hidden");
    }

    document.getElementById("wxCondIcon").innerHTML = getWeatherSvg(m.condition_icon);
    document.getElementById("wxCondLabel").textContent = m.conditions || "---";
    document.getElementById("wxTemp").textContent = m.temp_c != null ? `${m.temp_c} °C` : "-- °C";

    const wArrow = document.getElementById("wxWindArrow");
    // SVG points downward (from 0/360° North toward South); clockwise rotation by wind_dir aligns flow accurately
    if (m.wind_dir != null) {
      wArrow.style.transform = `rotate(${m.wind_dir % 360}deg)`;
      wArrow.style.opacity = "1";
    } else {
      wArrow.style.opacity = "0.25";
    }
    document.getElementById("wxWindText").textContent = m.wind_text || "---";

    document.getElementById("wxQnh").textContent = m.pressure_hpa != null ? `${fmtNum(m.pressure_hpa)} hPa` : "-- hPa";
    document.getElementById("wxDewp").textContent = m.dewp_c != null ? `${m.dewp_c} °C` : "-- °C";
    document.getElementById("wxHum").textContent = m.humidity_pct != null ? `${m.humidity_pct}%` : "--%";
    document.getElementById("wxVis").textContent = m.visibility || "N/D";

    document.getElementById("metarAge").textContent = m.age_min != null ? `il y a ${m.age_min} min • ${data.metar_source}` : (data.metar_source || "");
    document.getElementById("metarRaw").textContent = m.raw || "Aucun METAR publié pour cette station.";
    document.getElementById("metarDecoded").textContent = m.decoded_fr || "";

    document.getElementById("tafSource").textContent = t.source || "";
    const tafContainer = document.getElementById("tafBlocks");
    if (t.blocks && t.blocks.length) {
      tafContainer.innerHTML = t.blocks
        .map((blk) => `<div class="taf-line taf-${escapeHtml(blk.tag.replace(/\d+/g, ""))}">${escapeHtml(blk.text)}</div>`)
        .join("");
    } else {
      tafContainer.innerHTML = `<div class="taf-empty">Aucun TAF disponible pour cet aéroport.</div>`;
    }

    if (panToIt && ap.lat && ap.lon) {
      setAutoFollow(false);
      map.flyTo([ap.lat, ap.lon], 12, { duration: 0.7 });
    }
  }

  function toggleFlightPanel(show) {
    document.getElementById("airportPanel").classList.add("hidden");
    document.getElementById("flightPanel").classList.toggle("hidden", !show);
    document.getElementById("reopenFlightChip").classList.toggle("hidden", show);
    saveConfigPatch({ panel_open: Boolean(show) });
  }

  // ==================== API ACTIONS ====================
  function saveConfigPatch(patch) {
    if (isRemoteClient) {
      Object.assign(localPrefs, patch);
      try { localStorage.setItem("skyradar_prefs", JSON.stringify(localPrefs)); } catch (_) {}
      if (appState) {
        appState.config = { ...(appState.config || {}), ...localPrefs };
        updateMapObjects(appState, appState.config);
      }
      return Promise.resolve();
    }
    return fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }).catch(() => {});
  }

  function pollState() {
    if (document.hidden || replay.active) {
      setTimeout(pollState, 1500);
      return;
    }
    const qs = `trail_from=${clientTrail.length}&chart_from=${clientChart.length}&wp_sig=${encodeURIComponent(cachedWpSig)}`;
    fetch(`/api/state?${qs}`)
      .then((r) => r.json())
      .then((st) => {
        if (!replay.active) mergeDeltaAndRender(st);
      })
      .catch(() => {})
      .finally(() => setTimeout(pollState, 1000));
  }
  window.skyForceSync = () => {
    map.invalidateSize(false);
    lastRenderedTrailCount = "";
    clientTrail = [];
    clientChart = [];
    cachedWpSig = "";
    if (replay.active) {
      renderReplayFrame();
      return;
    }
    fetch("/api/state").then((r) => r.json()).then((st) => {
      if (!replay.active) mergeDeltaAndRender(st);
    }).catch(() => {});
  };
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && window.skyForceSync) {
      window.skyForceSync();
    }
  });
  pollState();

  // ==================== FR24 REPLAY ENGINE & HISTORY ====================
  function formatUtcTime(tsSec) {
    const d = new Date(tsSec * 1000);
    return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}:${String(d.getUTCSeconds()).padStart(2, "0")} UTC`;
  }

  function formatHmsLocal(sec) {
    const s = Math.max(0, Math.round(sec));
    const hh = Math.floor(s / 3600);
    const mm = Math.floor((s % 3600) / 60);
    const ss = s % 60;
    return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}`;
  }

  function haversineNmJs(la1, lo1, la2, lo2) {
    const R = 3440.065;
    const rad = Math.PI / 180;
    const dLat = (la2 - la1) * rad;
    const dLon = (lo2 - lo1) * rad;
    const a = Math.sin(dLat / 2) ** 2 + Math.cos(la1 * rad) * Math.cos(la2 * rad) * Math.sin(dLon / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(Math.max(0, a))));
  }

  function lerpAngleDeg(a, b, t) {
    const da = ((((b - a) % 360) + 540) % 360) - 180;
    return (a + da * t + 360) % 360;
  }

  function startReplay(record) {
    const trail = record?.trail || [];
    if (trail.length < 2) {
      alert("Ce vol ne contient pas assez de points enregistrés pour un replay.");
      return;
    }
    replay.active = true;
    replay.playing = true;
    replay.scrubbing = false;
    replay.record = record;
    replay.startTs = trail[0].ts;
    replay.endTs = trail[trail.length - 1].ts;
    if (replay.endTs <= replay.startTs) replay.endTs = replay.startTs + trail.length;
    replay.simTimeSec = replay.startTs;
    replay.lastRafMs = performance.now();

    // Precompute exact cumulative flown distance along full recorded track
    const cum = [0];
    let acc = 0;
    for (let i = 1; i < trail.length; i++) {
      acc += haversineNmJs(trail[i - 1].lat, trail[i - 1].lon, trail[i].lat, trail[i].lon);
      cum.push(acc);
    }
    replay.cumNm = cum;

    document.getElementById("historyModal").classList.add("hidden");
    document.getElementById("replayBar").classList.remove("hidden");
    document.getElementById("btnReplayPlayPause").textContent = "⏸";
    if (window.innerWidth <= 768) {
      const fp = document.getElementById("flightPanel");
      const tog = document.getElementById("btnMobileSheetToggle");
      if (fp) fp.classList.add("mobile-collapsed");
      if (tog) tog.textContent = "▲";
    }

    lastOrigKey = "";
    lastDestKey = "";
    lastWptKey = "";
    lastGcKey = "";
    lastRenderedTrailCount = "";
    planeMarkerKey = "";
    hasInitialCenter = false;
    setAutoFollow(false);

    // Fit entire recorded flight track (+ origin/dest if present) cleanly in view
    const latLngs = trail.map((p) => [p.lat, p.lon]);
    if (record.origin) latLngs.push([record.origin.lat, record.origin.lon]);
    if (record.destination) latLngs.push([record.destination.lat, record.destination.lon]);
    if (latLngs.length >= 2) {
      const isMob = window.innerWidth <= 768;
      map.fitBounds(L.latLngBounds(latLngs), {
        paddingTopLeft: isMob ? [25, 65] : [385, 65],
        paddingBottomRight: isMob ? [25, 165] : [90, 95],
        maxZoom: 11,
      });
      hasInitialCenter = true;
    }

    renderReplayFrame();
    if (replay.rafId) cancelAnimationFrame(replay.rafId);
    replayLoop(performance.now());
  }

  function stopReplay() {
    replay.active = false;
    replay.playing = false;
    replay.scrubbing = false;
    if (replay.rafId) {
      cancelAnimationFrame(replay.rafId);
      replay.rafId = null;
    }
    document.getElementById("replayBar").classList.add("hidden");
    document.getElementById("btnExitReplay").classList.add("hidden");
    lastOrigKey = "";
    lastDestKey = "";
    lastWptKey = "";
    lastGcKey = "";
    lastRenderedTrailCount = "";
    planeMarkerKey = "";
    lastChartDrawSig = "";
    window.skyForceSync();
  }

  function replayLoop(nowMs) {
    if (!replay.active) return;
    const dt = Math.min(0.1, Math.max(0, (nowMs - replay.lastRafMs) / 1000));
    replay.lastRafMs = nowMs;

    if (replay.playing && !replay.scrubbing) {
      replay.simTimeSec += dt * replay.speed;
      if (replay.simTimeSec >= replay.endTs) {
        replay.simTimeSec = replay.endTs;
        replay.playing = false;
        document.getElementById("btnReplayPlayPause").textContent = "▶";
      }
      if (nowMs - (replay.lastDrawMs || 0) >= 32) {
        replay.lastDrawMs = nowMs;
        renderReplayFrame();
      }
    }
    replay.rafId = requestAnimationFrame(replayLoop);
  }

  function renderReplayFrame() {
    const rec = replay.record;
    if (!rec) return;
    const trail = rec.trail;
    const tTarget = replay.simTimeSec;

    // O(log N) binary search across recorded timestamps
    let lo = 0, hi = Math.max(0, trail.length - 2);
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (trail[mid].ts <= tTarget) lo = mid;
      else hi = mid - 1;
    }
    const idx = lo;
    const p0 = trail[idx];
    const p1 = trail[Math.min(trail.length - 1, idx + 1)];
    const span = Math.max(0.001, p1.ts - p0.ts);
    const f = p1 === p0 ? 0 : Math.max(0, Math.min(1, (tTarget - p0.ts) / span));

    const curPt = {
      lat: p0.lat + (p1.lat - p0.lat) * f,
      lon: p0.lon + (p1.lon - p0.lon) * f,
      alt: Math.round(p0.alt + (p1.alt - p0.alt) * f),
      gs: Math.round(p0.gs + (p1.gs - p0.gs) * f),
      vs: Math.round(p0.vs + (p1.vs - p0.vs) * f),
      hdg: lerpAngleDeg(p0.hdg || 0, p1.hdg || p0.hdg || 0, f),
      gnd: f < 0.5 ? p0.gnd : p1.gnd,
      ts: Math.round(tTarget),
    };

    const orig = rec.origin;
    const dest = rec.destination;
    const totalTrackNm = replay.cumNm.length ? replay.cumNm[replay.cumNm.length - 1] : (rec.dist_nm || 0);
    const segStepNm = (replay.cumNm[Math.min(idx + 1, replay.cumNm.length - 1)] || 0) - (replay.cumNm[idx] || 0);
    const flownNm = (replay.cumNm[idx] || 0) + segStepNm * f;
    const remNm = dest ? haversineNmJs(curPt.lat, curPt.lon, dest.lat, dest.lon) : Math.max(0, totalTrackNm - flownNm);
    const totalNm = orig && dest ? haversineNmJs(orig.lat, orig.lon, dest.lat, dest.lon) : totalTrackNm;
    const prog = (flownNm + remNm) > 1 ? Math.max(0, Math.min(100, (flownNm / (flownNm + remNm)) * 100)) : ((idx / Math.max(1, trail.length - 1)) * 100);

    const elapsedS = Math.max(0, tTarget - replay.startTs);
    const remS = Math.max(0, replay.endTs - tTarget);
    const pctSlider = ((tTarget - replay.startTs) / Math.max(1, replay.endTs - replay.startTs)) * 1000;
    if (!replay.scrubbing) {
      document.getElementById("replaySlider").value = String(Math.round(pctSlider));
    }
    document.getElementById("replayTimeUtc").textContent = formatUtcTime(Math.round(tTarget));
    document.getElementById("replayElapsed").textContent = `+${formatHmsLocal(elapsedS)}`;

    const baseCfg = appState?.config || { units: "aviation", show_waypoints: true, show_ai_traffic: false };
    const syntheticState = {
      is_replay: true,
      utc_str: `${formatUtcTime(Math.round(tTarget))} (REPLAY)`,
      sim: { connected: false, paused: !replay.playing, flight_ready_to_close: false, landed: false },
      config: { ...baseCfg, show_great_circle: false },
      aircraft: {
        has_position: true,
        lat: curPt.lat,
        lon: curPt.lon,
        callsign: rec.callsign,
        flight_number: rec.flight_number || rec.callsign,
        airline: rec.airline || "Flight Simulator",
        icao_type: rec.aircraft_icao || "JET",
        type_name: rec.aircraft_name || "Aircraft",
        reg: rec.reg || "---",
        heavy: false,
        xpdr: "2000",
        phase: curPt.gnd ? "SOL" : (curPt.vs > 300 ? "MONTÉE" : curPt.vs < -300 ? "DESCENTE" : "CROISIÈRE"),
        on_ground: curPt.gnd,
        alt_baro_ft: curPt.alt,
        alt_gps_ft: curPt.alt,
        alt_agl_ft: curPt.gnd ? 0 : curPt.alt,
        flight_level: curPt.alt >= 5000 ? `FL${String(Math.round(curPt.alt / 100)).padStart(3, "0")}` : `${curPt.alt} ft`,
        vs_fpm: curPt.vs,
        gs_kt: curPt.gs,
        gs_kmh: Math.round(curPt.gs * 1.852),
        ias_kt: curPt.gs,
        tas_kt: curPt.gs,
        mach: 0,
        hdg_true: curPt.hdg,
        hdg_mag: curPt.hdg,
        track: curPt.hdg,
        wind_dir: 0,
        wind_kt: 0,
        oat_c: null,
        qnh_hpa: 1013,
        fuel_kg: null,
        ap_master: false,
      },
      route: {
        origin: orig,
        destination: dest,
        origin_rwy: rec.origin_rwy || "",
        dest_rwy: rec.dest_rwy || "",
        dist_total_nm: Math.round(totalNm),
        dist_flown_nm: Math.round(flownNm),
        dist_rem_nm: Math.round(remNm),
        progress_pct: prog,
        elapsed_str: formatHmsLocal(elapsedS),
        rem_str: formatHmsLocal(remS),
        times: rec.times || {},
        waypoints: rec.waypoints || [],
        meta: { source: "Archive Replay", route_str: rec.route_str || "" },
        simbrief_ready: Boolean(rec.route_str),
      },
      trail: trail,
      chart: rec.chart || [],
      ai_aircraft: [],
    };
    renderState(syntheticState);
  }

  function closeCurrentFlight(archive = true) {
    fetch("/api/flight/close", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ archive }),
    })
      .then((r) => r.json())
      .then((res) => {
        lastOrigKey = "";
        lastDestKey = "";
        lastWptKey = "";
        lastGcKey = "";
        lastRenderedTrailCount = "";
        clientTrail = [];
        clientChart = [];
        cachedWpSig = "";
        cachedWaypoints = null;
        trailLayer.setPoints([]);
        if (planeMarker) {
          map.removeLayer(planeMarker);
          planeMarker = null;
        }
        hasInitialCenter = false;
        document.getElementById("historyModal").classList.add("hidden");
        window.skyForceSync();
        if (res.archived) {
          alert(`Vol ${res.archived.callsign} (${res.archived.origin_icao} → ${res.archived.dest_icao}) clôturé et archivé ! SkyRadar24 est prêt pour votre prochain vol.`);
        }
      });
  }

  function openHistoryModal() {
    const modal = document.getElementById("historyModal");
    modal.classList.remove("hidden");
    const listEl = document.getElementById("historyList");
    listEl.innerHTML = `<div class="taf-empty">Chargement de l'historique...</div>`;

    fetch("/api/history")
      .then((r) => r.json())
      .then((data) => {
        const curBox = document.getElementById("currentFlightReplayCard");
        const ptsCount = data.current_points || 0;
        if (ptsCount >= 2 && appState?.aircraft) {
          curBox.classList.remove("hidden");
          const origI = appState.route?.origin?.icao || "---";
          const destI = appState.route?.destination?.icao || "---";
          document.getElementById("histCurTitle").textContent = `${appState.aircraft.callsign} • ${origI} ✈ ${destI}`;
          document.getElementById("histCurSub").textContent = `${ptsCount} points enregistrés • ${appState.route?.elapsed_str || "00:00:00"}`;
        } else {
          curBox.classList.add("hidden");
        }

        const flights = data.flights || [];
        if (!flights.length) {
          listEl.innerHTML = `<div class="taf-empty">Aucun vol archivé pour le moment. Cliquez sur ✓ Clôturer à la fin d'un vol pour l'archiver et le rejouer ici.</div>`;
          return;
        }
        listEl.innerHTML = flights.map((f) => `
          <div class="hist-item">
            <div>
              <div class="hist-title">${escapeHtml(f.callsign)} • ${escapeHtml(f.origin_iata || f.origin_icao)} ✈ ${escapeHtml(f.dest_iata || f.dest_icao)}</div>
              <div class="hist-sub">${escapeHtml(f.aircraft_name || f.aircraft_icao)} (${escapeHtml(f.reg || "---")}) • ${escapeHtml(f.ended_utc)}</div>
              <div class="hist-sub">${formatHmsLocal(f.duration_sec)} • ${fmtNum(f.dist_nm)} NM • Max ${fmtNum(f.max_alt_ft)} ft • ${f.points_count} pts</div>
            </div>
            <div class="hist-actions">
              <button class="btn-primary btn-hist-play" data-id="${escapeHtml(f.id)}">▶ Replay</button>
              <button class="btn-icon-del btn-hist-del" data-id="${escapeHtml(f.id)}" title="Supprimer">🗑</button>
            </div>
          </div>
        `).join("");

        listEl.querySelectorAll(".btn-hist-play").forEach((btn) => {
          btn.addEventListener("click", () => {
            fetch(`/api/history/${encodeURIComponent(btn.dataset.id)}`)
              .then((r) => r.json())
              .then((rec) => startReplay(rec));
          });
        });
        listEl.querySelectorAll(".btn-hist-del").forEach((btn) => {
          btn.addEventListener("click", () => {
            fetch("/api/history/delete", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ id: btn.dataset.id }),
            }).then(() => openHistoryModal());
          });
        });
      });
  }

  // ==================== UI EVENT WIRING ====================
  document.getElementById("btnShowPanel").addEventListener("click", () => {
    const isHidden = document.getElementById("flightPanel").classList.contains("hidden");
    toggleFlightPanel(isHidden);
  });
  document.getElementById("btnMinimizePanel").addEventListener("click", () => toggleFlightPanel(false));
  document.getElementById("reopenFlightChip").addEventListener("click", () => toggleFlightPanel(true));

  // Click Departure / Arrival in Flight Card -> Zoom + Open Weather!
  document.getElementById("btnOrigAirport").addEventListener("click", () => {
    const o = appState?.route?.origin?.icao;
    if (o) openAirportWeather(o, true);
    else openRouteModal();
  });
  document.getElementById("btnDestAirport").addEventListener("click", () => {
    const d = appState?.route?.destination?.icao;
    if (d) openAirportWeather(d, true);
    else openRouteModal();
  });

  document.getElementById("btnBackToFlight").addEventListener("click", () => toggleFlightPanel(true));
  document.getElementById("btnCloseAirport").addEventListener("click", () => toggleFlightPanel(true));
  document.getElementById("btnRefreshAirport").addEventListener("click", () => openAirportWeather(currentAirportCode, false, true));
  document.getElementById("btnCenterAirport").addEventListener("click", () => {
    fetch(`/api/airport/${encodeURIComponent(currentAirportCode)}`)
      .then((r) => r.json())
      .then((d) => {
        if (d.airport && d.airport.lat) {
          setAutoFollow(false);
          map.flyTo([d.airport.lat, d.airport.lon], 13, { duration: 0.65 });
        }
      });
  });
  document.getElementById("btnSetAsOrig").addEventListener("click", () => {
    if (!currentAirportCode) return;
    fetch("/api/override", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        origin: currentAirportCode,
        dest: appState?.route?.destination?.icao || "",
        callsign: appState?.aircraft?.callsign || "",
      }),
    }).then(() => toggleFlightPanel(true));
  });
  document.getElementById("btnSetAsDest").addEventListener("click", () => {
    if (!currentAirportCode) return;
    fetch("/api/override", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        origin: appState?.route?.origin?.icao || "",
        dest: currentAirportCode,
        callsign: appState?.aircraft?.callsign || "",
      }),
    }).then(() => toggleFlightPanel(true));
  });

  // Accordions
  document.querySelectorAll(".acc-header").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = document.getElementById(btn.dataset.acc);
      btn.classList.toggle("collapsed");
      target.classList.toggle("collapsed");
    });
  });

  // Dock Camera & Layer Controls
  document.getElementById("btnRecenter").addEventListener("click", () => {
    const ac = appState?.aircraft;
    setAutoFollow(true);
    if (ac && ac.has_position) {
      map.flyTo([ac.lat, ac.lon], Math.max(map.getZoom(), ac.on_ground ? 14 : 7), { duration: 0.55 });
    }
  });

  document.getElementById("btnFitRoute").addEventListener("click", () => {
    const rt = appState?.route || {};
    const ac = appState?.aircraft || {};
    const pts = [];
    if (ac.has_position) pts.push([ac.lat, ac.lon]);
    if (rt.origin) pts.push([rt.origin.lat, rt.origin.lon]);
    if (rt.destination) pts.push([rt.destination.lat, rt.destination.lon]);
    if (pts.length >= 2) {
      setAutoFollow(false);
      const panelVisible = !document.getElementById("flightPanel").classList.contains("hidden")
        || !document.getElementById("airportPanel").classList.contains("hidden");
      map.fitBounds(pts, {
        paddingTopLeft: [panelVisible ? 385 : 55, 65],
        paddingBottomRight: [80, 65],
        maxZoom: 11,
      });
    } else if (pts.length === 1) {
      map.flyTo(pts[0], 10);
    }
  });

  document.getElementById("btnZoomIn").addEventListener("click", () => map.zoomIn());
  document.getElementById("btnZoomOut").addEventListener("click", () => map.zoomOut());

  const layersPop = document.getElementById("layersPopover");
  document.getElementById("btnToggleLayers").addEventListener("click", (e) => {
    e.stopPropagation();
    layersPop.classList.toggle("hidden");
  });
  document.addEventListener("click", (e) => {
    if (!layersPop.contains(e.target) && e.target.id !== "btnToggleLayers") {
      layersPop.classList.add("hidden");
    }
  });

  document.querySelectorAll("#mapStyleButtons .style-opt").forEach((btn) => {
    btn.addEventListener("click", () => {
      layersPop.dataset.dirty = "1";
      applyTileLayer(btn.dataset.style);
      saveConfigPatch({ map_style: btn.dataset.style });
    });
  });

  document.getElementById("chkWaypoints").addEventListener("change", (e) => {
    saveConfigPatch({ show_waypoints: e.target.checked });
  });
  document.getElementById("chkGreatCircle").addEventListener("change", (e) => {
    saveConfigPatch({ show_great_circle: e.target.checked });
  });
  document.getElementById("chkAiTraffic").addEventListener("change", (e) => {
    saveConfigPatch({ show_ai_traffic: e.target.checked });
  });
  document.getElementById("btnClearTrail").addEventListener("click", () => {
    fetch("/api/trail/clear", { method: "POST" }).then(() => {
      trailLayer.setPoints([]);
      lastRenderedTrailCount = "";
    });
  });

  // Flight Closure, History & Replay Controls
  function handleManualCloseFlight() {
    if (replay.active) return;
    const ptsCount = Array.isArray(clientTrail) ? clientTrail.length : 0;
    if (ptsCount >= 2) {
      if (confirm("Clôturer et archiver ce vol dans votre historique (la carte passera en attente de MSFS) ?")) {
        closeCurrentFlight(true);
      }
    } else if (confirm("Clôturer ce vol et passer la carte en attente de MSFS ?")) {
      closeCurrentFlight(false);
    }
  }
  document.getElementById("btnCloseFlight").addEventListener("click", handleManualCloseFlight);
  document.getElementById("btnCloseFlightTop").addEventListener("click", handleManualCloseFlight);
  document.getElementById("btnCloseFlightFooter").addEventListener("click", handleManualCloseFlight);
  document.getElementById("btnBannerCloseFlight").addEventListener("click", () => closeCurrentFlight(true));
  document.getElementById("btnArchiveCurrentModal").addEventListener("click", () => closeCurrentFlight(true));
  document.getElementById("btnHistory").addEventListener("click", openHistoryModal);
  document.getElementById("btnCloseHistory").addEventListener("click", () => document.getElementById("historyModal").classList.add("hidden"));
  document.getElementById("btnReplayCurrent").addEventListener("click", () => {
    fetch("/api/history/current").then((r) => r.json()).then((rec) => startReplay(rec));
  });
  document.getElementById("btnExitReplay").addEventListener("click", stopReplay);
  document.getElementById("btnReplayLive").addEventListener("click", stopReplay);
  document.getElementById("btnReplayPlayPause").addEventListener("click", () => {
    if (!replay.active) return;
    if (!replay.playing && replay.simTimeSec >= replay.endTs) replay.simTimeSec = replay.startTs;
    replay.playing = !replay.playing;
    replay.lastRafMs = performance.now();
    document.getElementById("btnReplayPlayPause").textContent = replay.playing ? "⏸" : "▶";
  });
  document.querySelectorAll("#replaySpeeds .spd-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      replay.speed = Number(btn.dataset.spd || 20);
      document.querySelectorAll("#replaySpeeds .spd-btn").forEach((b) => b.classList.toggle("active", b === btn));
    });
  });
  const replaySliderEl = document.getElementById("replaySlider");
  replaySliderEl.addEventListener("pointerdown", () => { replay.scrubbing = true; });
  replaySliderEl.addEventListener("pointerup", () => { replay.scrubbing = false; });
  replaySliderEl.addEventListener("change", () => { replay.scrubbing = false; });
  replaySliderEl.addEventListener("input", (e) => {
    if (!replay.active) return;
    const frac = Number(e.target.value) / 1000;
    replay.simTimeSec = replay.startTs + frac * (replay.endTs - replay.startTs);
    renderReplayFrame();
  });

  document.getElementById("btnSimBriefSync").addEventListener("click", () => {
    const btn = document.getElementById("btnSimBriefSync");
    btn.style.opacity = "0.6";
    fetch("/api/simbrief/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
      .finally(() => { btn.style.opacity = "1"; });
  });

  // Search Bar
  const srchInput = document.getElementById("airportSearchInput");
  const srchDrop = document.getElementById("searchDropdown");
  let srchTimer = null;
  srchInput.addEventListener("input", () => {
    clearTimeout(srchTimer);
    const q = srchInput.value.trim();
    if (!q) {
      srchDrop.classList.add("hidden");
      return;
    }
    srchTimer = setTimeout(() => {
      fetch(`/api/airports/search?q=${encodeURIComponent(q)}`)
        .then((r) => r.json())
        .then((res) => {
          const list = res.results || [];
          if (!list.length) {
            srchDrop.innerHTML = `<div class="srch-item"><span class="srch-sub">Aucun aéroport trouvé</span></div>`;
          } else {
            srchDrop.innerHTML = list.map((a) => `
              <div class="srch-item" data-icao="${escapeHtml(a.icao)}">
                <div class="srch-top">
                  <span>${escapeHtml(a.icao)}${a.iata ? " / " + escapeHtml(a.iata) : ""}</span>
                  <span>${escapeHtml(a.country)}</span>
                </div>
                <div class="srch-sub">${escapeHtml(a.name)}${a.city ? " — " + escapeHtml(a.city) : ""}</div>
              </div>
            `).join("");
            srchDrop.querySelectorAll(".srch-item[data-icao]").forEach((row) => {
              row.addEventListener("click", () => {
                srchDrop.classList.add("hidden");
                srchInput.value = "";
                openAirportWeather(row.dataset.icao, true);
              });
            });
          }
          srchDrop.classList.remove("hidden");
        });
    }, 150);
  });
  document.addEventListener("click", (e) => {
    if (!srchDrop.contains(e.target) && e.target !== srchInput) {
      srchDrop.classList.add("hidden");
    }
  });

  // Mobile Bottom Sheet Collapse/Expand
  document.getElementById("btnMobileSheetToggle").addEventListener("click", (e) => {
    e.stopPropagation();
    const fp = document.getElementById("flightPanel");
    const col = fp.classList.toggle("mobile-collapsed");
    e.target.textContent = col ? "▴" : "▾";
  });

  // Settings Modal
  const settingsModal = document.getElementById("settingsModal");
  document.getElementById("btnSettings").addEventListener("click", () => {
    const c = appState?.config || {};
    document.getElementById("inpSimbriefId").value = c.simbrief_id || "";
    document.getElementById("selUnits").value = c.units || "aviation";
    document.getElementById("chkAutostartMsfs").checked = c.autostart_msfs !== false;
    document.getElementById("chkAutoExitMsfs").checked = c.auto_exit_with_msfs !== false;
    document.getElementById("chkCloseToTray").checked = c.close_to_tray !== false;
    document.getElementById("chkLowVram").checked = c.low_vram_mode !== false;
    document.getElementById("chkLanAccess").checked = c.lan_access !== false;
    const lanUrl = appState?.lan_url || "";
    document.getElementById("inpLanUrl").value = lanUrl || "Désactivé (localhost uniquement)";
    document.getElementById("lanUrlBox").classList.toggle("hidden", !lanUrl);
    settingsModal.classList.remove("hidden");
  });
  document.getElementById("btnCopyLanUrl").addEventListener("click", () => {
    const inp = document.getElementById("inpLanUrl");
    if (!inp.value) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(inp.value).catch(() => { inp.select(); document.execCommand("copy"); });
    } else {
      inp.select();
      document.execCommand("copy");
    }
    const b = document.getElementById("btnCopyLanUrl");
    b.textContent = "Copié ✓";
    setTimeout(() => { b.textContent = "Copier"; }, 1500);
  });
  document.getElementById("btnCloseSettings").addEventListener("click", () => settingsModal.classList.add("hidden"));
  document.getElementById("btnSaveSettings").addEventListener("click", () => {
    saveConfigPatch({
      simbrief_id: document.getElementById("inpSimbriefId").value.trim(),
      units: document.getElementById("selUnits").value,
      autostart_msfs: document.getElementById("chkAutostartMsfs").checked,
      auto_exit_with_msfs: document.getElementById("chkAutoExitMsfs").checked,
      close_to_tray: document.getElementById("chkCloseToTray").checked,
      low_vram_mode: document.getElementById("chkLowVram").checked,
      lan_access: document.getElementById("chkLanAccess").checked,
    }).then(() => settingsModal.classList.add("hidden"));
  });

  // Route Override Modal
  const routeModal = document.getElementById("routeModal");
  function openRouteModal() {
    document.getElementById("inpOvrCallsign").value = appState?.aircraft?.callsign || "";
    document.getElementById("inpOvrOrig").value = appState?.route?.origin?.icao || "";
    document.getElementById("inpOvrDest").value = appState?.route?.destination?.icao || "";
    routeModal.classList.remove("hidden");
  }
  document.getElementById("btnEditRoute").addEventListener("click", openRouteModal);
  document.getElementById("btnCloseRouteModal").addEventListener("click", () => routeModal.classList.add("hidden"));
  document.getElementById("btnApplyOverride").addEventListener("click", () => {
    fetch("/api/override", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        callsign: document.getElementById("inpOvrCallsign").value.trim().toUpperCase(),
        origin: document.getElementById("inpOvrOrig").value.trim().toUpperCase(),
        dest: document.getElementById("inpOvrDest").value.trim().toUpperCase(),
      }),
    }).then(() => routeModal.classList.add("hidden"));
  });
  document.getElementById("btnClearOverride").addEventListener("click", () => {
    fetch("/api/override", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ clear: true }),
    }).then(() => routeModal.classList.add("hidden"));
  });

  // Cleanly notify backend when user closes app window (reload re-cancels via /api/state!)
  window.addEventListener("beforeunload", () => {
    try {
      navigator.sendBeacon("/api/window-closed", "{}");
    } catch (_) {}
  });

  // Fallback safe-area offset when pinned as iOS Home Screen WebApp on notched / Dynamic Island iPhones
  function syncIosSafeAreaFallback() {
    const root = document.documentElement;
    const tb = document.querySelector(".topbar");
    const isStandalone = window.navigator.standalone === true ||
      (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches);
    const isIos = /iPhone|iPod/i.test(navigator.userAgent || "") ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    if (!isStandalone || !isIos || !tb) {
      root.style.removeProperty("--sat-fallback");
      root.style.removeProperty("--sab-fallback");
      return;
    }
    const portrait = window.innerHeight >= window.innerWidth;
    const curPadTop = parseFloat(getComputedStyle(tb).paddingTop) || 0;
    const fullScreenCover = Math.abs((portrait ? window.screen.height : window.screen.width) - window.innerHeight) < 25;
    if (portrait && fullScreenCover && curPadTop < 40 && window.screen.height >= 812) {
      root.style.setProperty("--sat-fallback", "62px");
      root.style.setProperty("--sab-fallback", "28px");
    } else {
      root.style.removeProperty("--sat-fallback");
      root.style.removeProperty("--sab-fallback");
    }
    if (typeof map !== "undefined" && map && map.invalidateSize) {
      setTimeout(() => map.invalidateSize(), 80);
    }
  }
  syncIosSafeAreaFallback();
  window.addEventListener("resize", syncIosSafeAreaFallback);
  window.addEventListener("orientationchange", syncIosSafeAreaFallback);
})();
