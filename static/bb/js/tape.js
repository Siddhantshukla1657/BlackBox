const COLORS = {
  foil: "#E3E5E3",
  foilBurnish: "#ECEEEC",
  casing: "#C4C8C8",
  graphite: "#26292C",
  pencil: "#4D5258",
  orange: "#E8480C",
  docket: "#F5F6F6",
};

const ZOOM_MS = {
  "6h": 6 * 3600 * 1000,
  "24h": 24 * 3600 * 1000,
  "72h": 72 * 3600 * 1000,
  "7d": 7 * 24 * 3600 * 1000,
  "30d": 30 * 24 * 3600 * 1000,
  "90d": 90 * 24 * 3600 * 1000,
};

const ZOOM_KEYS = ["6h", "24h", "72h", "7d", "30d", "90d"];
const AXIS_H = 32;
const STRIP_H = 56;
const GRIP_H = 14;

const app = document.getElementById("bb-tape-app");
if (app) {
  const canvas = document.getElementById("bb-tape-canvas");
  const ctx = canvas.getContext("2d");
  const viewport = document.getElementById("bb-tape-viewport");
  const emptyEl = document.getElementById("bb-tape-empty");
  const errorEl = document.getElementById("bb-tape-error");
  const retryBtn = document.getElementById("bb-tape-retry");
  const shellEl = document.getElementById("bb-tape-shell");

  const readoutTimeEl = document.getElementById("bb-readout-time");
  const readoutWindowEl = document.getElementById("bb-readout-window");
  const readoutGridEl = document.getElementById("bb-readout-grid");
  const readoutLiveEl = document.getElementById("bb-readout-live");
  const a11yTableWrap = document.getElementById("bb-a11y-table-wrap");

  const drawer = document.getElementById("bb-markers-drawer");
  const toggleMarkersBtn = document.getElementById("bb-toggle-markers-btn");
  const closeMarkersBtn = document.getElementById("bb-close-markers-btn");
  const addMarkerBtn = document.getElementById("bb-add-marker-btn");
  const markersListEl = document.getElementById("bb-marker-list");
  const markersEmptyEl = document.getElementById("bb-markers-empty");

  const markerDialog = document.getElementById("bb-marker-dialog");
  const markerDialogTitle = document.getElementById("bb-marker-dialog-title");
  const markerForm = document.getElementById("bb-marker-form");
  const markerIdInput = document.getElementById("bb-marker-id");
  const markerTitleInput = document.getElementById("bb-marker-title");
  const markerAtInput = document.getElementById("bb-marker-at");
  const markerSeverityInput = document.getElementById("bb-marker-severity");
  const markerErrorEl = document.getElementById("bb-marker-error");
  const markerCancelBtn = document.getElementById("bb-marker-cancel");

  const eventDialog = document.getElementById("bb-event-dialog");
  const eventForm = document.getElementById("bb-event-form");
  const eventIdInput = document.getElementById("bb-event-id");
  const eventKindInput = document.getElementById("bb-event-kind");
  const eventValueField = document.getElementById("bb-event-value-field");
  const eventValueInput = document.getElementById("bb-event-value");
  const eventAtInput = document.getElementById("bb-event-at");
  const eventNoteInput = document.getElementById("bb-event-note");
  const eventReasonInput = document.getElementById("bb-event-reason");
  const eventErrorEl = document.getElementById("bb-event-error");
  const eventVoidBtn = document.getElementById("bb-event-void");
  const eventCancelBtn = document.getElementById("bb-event-cancel");

  const shortcutsBtn = document.getElementById("bb-shortcuts-btn");
  const shortcutsDialog = document.getElementById("bb-shortcuts-dialog");
  const shortcutsCloseBtn = document.getElementById("bb-shortcuts-close");
  const toastEl = document.getElementById("bb-toast");

  const isDemo = app.dataset.demo === "true";
  const csrfToken = app.dataset.csrf || "";
  const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const state = {
    zoom: "72h",
    fromMs: Date.now() - ZOOM_MS["72h"],
    toMs: Date.now(),
    playheadMs: Date.now() - ZOOM_MS["72h"] * 0.15,
    tape: null,
    allMarkers: [],
    loading: false,
    drawProgress: 1,
    sweepPhase: 0,
    burnishMinMs: null,
    burnishMaxMs: null,
    burnishTimer: null,
    liveTimer: null,
    dragging: false,
    pinchStartDist: null,
  };

  function getCookie(name) {
    const prefix = `${name}=`;
    for (const part of document.cookie.split(";")) {
      const trimmed = part.trim();
      if (trimmed.startsWith(prefix)) return decodeURIComponent(trimmed.slice(prefix.length));
    }
    return "";
  }

  function currentCsrf() {
    return getCookie("csrftoken") || csrfToken;
  }

  function showToast(msg) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.hidden = false;
    window.clearTimeout(showToast._timer);
    showToast._timer = window.setTimeout(() => {
      toastEl.hidden = true;
    }, 3000);
  }

  function parseHash() {
    const raw = window.location.hash.replace(/^#/, "");
    if (!raw) return;
    if (raw === "markers") {
      openDrawer(true);
      return;
    }
    const params = new URLSearchParams(raw);
    const z = params.get("zoom");
    const at = params.get("at");
    if (z && ZOOM_MS[z]) state.zoom = z;
    if (at) {
      const parsed = Date.parse(at);
      if (!Number.isNaN(parsed)) {
        state.playheadMs = parsed;
      }
    }
    if (params.get("markers") === "1") {
      openDrawer(true);
    }
  }

  function syncHash() {
    const params = new URLSearchParams();
    params.set("zoom", state.zoom);
    params.set("at", new Date(state.playheadMs).toISOString());
    if (!drawer.hidden) params.set("markers", "1");
    window.history.replaceState(null, "", `#${params.toString()}`);
  }

  function setWindowFromZoom(zoomKey, centerMs) {
    const span = ZOOM_MS[zoomKey] || ZOOM_MS["72h"];
    state.zoom = zoomKey;
    const now = Date.now();
    let end = centerMs + span * 0.5;
    if (end > now) end = now;
    const start = end - span;
    state.fromMs = start;
    state.toMs = end;
    state.playheadMs = Math.max(start, Math.min(end, centerMs));

    document.querySelectorAll(".bb-zoom-btn").forEach((btn) => {
      btn.setAttribute("aria-pressed", btn.dataset.zoom === zoomKey ? "true" : "false");
    });
    syncHash();
  }

  // Deterministic pseudo-random stylus width in [0.9, 1.6] px seeded by timestamp
  function seededWidth(tsMs) {
    const x = Math.sin(tsMs * 0.000173 + 1.37) * 43758.5453;
    const frac = x - Math.floor(x);
    return 0.9 + frac * 0.7;
  }

  function formatLocalDateTime(ms) {
    return new Intl.DateTimeFormat(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).format(new Date(ms));
  }

  function toDatetimeLocalValue(ms) {
    const d = new Date(ms);
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function gutterWidth(canvasW) {
    return canvasW < 520 ? 92 : 120;
  }

  function xToMs(x, canvasW) {
    const gw = gutterWidth(canvasW);
    const plotW = Math.max(1, canvasW - gw);
    const ratio = Math.max(0, Math.min(1, (x - gw) / plotW));
    return state.fromMs + ratio * (state.toMs - state.fromMs);
  }

  function msToX(ms, canvasW) {
    const gw = gutterWidth(canvasW);
    const plotW = Math.max(1, canvasW - gw);
    const ratio = (ms - state.fromMs) / Math.max(1, state.toMs - state.fromMs);
    return gw + ratio * plotW;
  }

  function drawHatching(x1, x2, y, h) {
    if (x2 <= x1) return;
    ctx.save();
    ctx.beginPath();
    ctx.rect(x1, y + 1, x2 - x1, h - 2);
    ctx.clip();
    ctx.strokeStyle = COLORS.casing;
    ctx.lineWidth = 1;
    const step = 7;
    for (let hx = x1 - h; hx < x2 + h; hx += step) {
      ctx.beginPath();
      ctx.moveTo(hx, y + h);
      ctx.lineTo(hx + h, y);
      ctx.stroke();
    }
    ctx.restore();
  }

  function yForValue(val, minV, maxV, stripY) {
    const top = stripY + 9;
    const bot = stripY + STRIP_H - 9;
    if (maxV <= minV) return (top + bot) / 2;
    const norm = Math.max(0, Math.min(1, (val - minV) / (maxV - minV)));
    return bot - norm * (bot - top);
  }

  function drawChannelTrace(ch, stripY, canvasW) {
    const gw = gutterWidth(canvasW);
    const plotW = canvasW - gw;

    // Burnish band behind recent playhead movement
    if (state.burnishMinMs !== null && state.burnishMaxMs !== null && !reducedMotion()) {
      const bx1 = Math.max(gw, msToX(state.burnishMinMs, canvasW));
      const bx2 = Math.min(canvasW, msToX(state.burnishMaxMs, canvasW));
      if (bx2 > bx1) {
        ctx.fillStyle = COLORS.foilBurnish;
        ctx.fillRect(bx1, stripY + 1, bx2 - bx1, STRIP_H - 2);
      }
    }

    // Gaps drawn as Casing diagonal hatching
    for (const gap of ch.gaps || []) {
      const gx1 = Math.max(gw, msToX(Date.parse(gap.from), canvasW));
      const gx2 = Math.min(canvasW, msToX(Date.parse(gap.to), canvasW));
      drawHatching(gx1, gx2, stripY, STRIP_H);
    }

    const buckets = ch.buckets || [];
    const minV = ch.min_val !== null && ch.min_val !== undefined ? ch.min_val : 0;
    const maxV = ch.max_val !== null && ch.max_val !== undefined ? ch.max_val : 1;

    // Etched usual baseline
    if (ch.usual !== null && ch.usual !== undefined) {
      const uy = yForValue(ch.usual, minV, maxV, stripY);
      ctx.save();
      ctx.strokeStyle = COLORS.pencil;
      ctx.globalAlpha = 0.45;
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(gw, uy);
      ctx.lineTo(canvasW, uy);
      ctx.stroke();
      ctx.restore();
    }

    if (!buckets.length) return;

    ctx.save();
    // Clip for left-to-right session draw-in animation
    const revealW = gw + plotW * state.drawProgress;
    ctx.beginPath();
    ctx.rect(gw, stripY, Math.max(0, revealW - gw), STRIP_H);
    ctx.clip();

    ctx.strokeStyle = COLORS.graphite;
    ctx.fillStyle = COLORS.graphite;

    if (ch.line_style === "pulse" || ch.kind === "tap") {
      const baseLineY = stripY + STRIP_H - 9;
      for (const b of buckets) {
        const bx = msToX(Date.parse(b.t), canvasW);
        const topY = yForValue(b.max, 0, Math.max(1, maxV), stripY);
        ctx.lineWidth = b.count > 10 ? 2 : seededWidth(Date.parse(b.t));
        ctx.beginPath();
        ctx.moveTo(bx, baseLineY);
        ctx.lineTo(bx, topY);
        ctx.stroke();
        if (b.skew) {
          ctx.fillRect(bx - 2, stripY + 3, 4, 4);
        }
      }
    } else if (ch.line_style === "dot" || ch.kind === "note") {
      for (const b of buckets) {
        const bx = msToX(Date.parse(b.t), canvasW);
        const by =
          ch.kind === "note"
            ? stripY + STRIP_H / 2
            : yForValue(b.val, minV, maxV, stripY);
        const r = Math.min(4.5, 2 + Math.log2(b.count + 1));
        ctx.beginPath();
        ctx.arc(bx, by, r, 0, Math.PI * 2);
        ctx.fill();
        if (b.skew) {
          ctx.fillRect(bx - 2, stripY + 3, 4, 4);
        }
      }
    } else if (ch.line_style === "stepped") {
      const baseLineY = stripY + STRIP_H - 9;
      for (const b of buckets) {
        const bx = msToX(Date.parse(b.t), canvasW);
        const topY = yForValue(b.val, minV, maxV, stripY);
        const w = Math.max(3, (plotW / Math.max(1, state.tape.px)) * 1.8);
        ctx.fillRect(bx - w / 2, topY, w, baseLineY - topY);
        if (b.skew) {
          ctx.fillRect(bx - 2, stripY + 3, 4, 4);
        }
      }
    } else {
      // Stylus line with deterministic pressure variation; breaks across gaps > 6h
      for (let i = 0; i < buckets.length; i++) {
        const curr = buckets[i];
        const cx = msToX(Date.parse(curr.t), canvasW);
        const cy = yForValue(curr.val, minV, maxV, stripY);

        if (curr.max > curr.min) {
          const yHi = yForValue(curr.max, minV, maxV, stripY);
          const yLo = yForValue(curr.min, minV, maxV, stripY);
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(cx, yHi);
          ctx.lineTo(cx, yLo);
          ctx.stroke();
        }

        if (i > 0) {
          const prev = buckets[i - 1];
          const dtGap = (Date.parse(curr.t) - Date.parse(prev.t)) / 1000;
          if (dtGap <= Math.max(6 * 3600, state.tape.bucket_seconds * 2.5)) {
            const pxX = msToX(Date.parse(prev.t), canvasW);
            const pyY = yForValue(prev.val, minV, maxV, stripY);
            ctx.lineWidth = seededWidth(Date.parse(curr.t));
            ctx.beginPath();
            ctx.moveTo(pxX, pyY);
            ctx.lineTo(cx, cy);
            ctx.stroke();
          }
        }
        ctx.beginPath();
        ctx.arc(cx, cy, 1.5, 0, Math.PI * 2);
        ctx.fill();

        if (curr.skew) {
          ctx.fillRect(cx - 2, stripY + 3, 4, 4);
        }
      }
    }

    ctx.restore();
  }

  function render() {
    if (!state.tape) return;
    const channels = state.tape.channels || [];
    const showEmpty = !state.tape.has_any_events;
    emptyEl.hidden = !showEmpty;

    const dpr = window.devicePixelRatio || 1;
    const cssW = Math.max(320, viewport.clientWidth || 720);
    const totalH = AXIS_H + channels.length * STRIP_H + GRIP_H;

    if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(totalH * dpr)) {
      canvas.width = Math.round(cssW * dpr);
      canvas.height = Math.round(totalH * dpr);
      canvas.style.height = `${totalH}px`;
    }

    ctx.save();
    ctx.scale(dpr, dpr);

    const gw = gutterWidth(cssW);
    ctx.fillStyle = COLORS.foil;
    ctx.fillRect(0, 0, cssW, totalH);

    // Axis header in Casing
    ctx.fillStyle = COLORS.casing;
    ctx.fillRect(0, 0, cssW, AXIS_H);
    ctx.fillStyle = COLORS.graphite;
    ctx.fillRect(0, AXIS_H - 1, cssW, 1);

    // Gutter background
    ctx.fillStyle = COLORS.casing;
    ctx.fillRect(0, AXIS_H, gw, channels.length * STRIP_H);
    ctx.fillStyle = COLORS.graphite;
    ctx.fillRect(gw - 1, 0, 1, totalH - GRIP_H);

    ctx.font = '600 12px "Archivo", sans-serif';
    ctx.fillStyle = COLORS.pencil;
    ctx.textBaseline = "middle";
    ctx.fillText("Channel", 10, AXIS_H / 2);

    // Day boundaries & time ticks
    const startDay = new Date(state.fromMs);
    startDay.setHours(0, 0, 0, 0);
    let tickMs = startDay.getTime() + 24 * 3600 * 1000;
    const stepDays = state.toMs - state.fromMs > 35 * 86400000 ? 7 : state.toMs - state.fromMs > 12 * 86400000 ? 3 : 1;
    const labelFmt = new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short" });

    while (tickMs < state.toMs) {
      const tx = msToX(tickMs, cssW);
      if (tx > gw + 4 && tx < cssW - 4) {
        ctx.fillStyle = COLORS.pencil;
        ctx.fillRect(tx, AXIS_H - 6, 1, 6);
        ctx.save();
        ctx.globalAlpha = 0.22;
        ctx.fillRect(tx, AXIS_H, 1, channels.length * STRIP_H);
        ctx.restore();
        ctx.fillStyle = COLORS.pencil;
        ctx.fillText(labelFmt.format(new Date(tickMs)), tx + 4, AXIS_H / 2);
      }
      tickMs += stepDays * 24 * 3600 * 1000;
    }

    // Strips
    channels.forEach((ch, idx) => {
      const sy = AXIS_H + idx * STRIP_H;
      // Gutter label
      ctx.fillStyle = COLORS.graphite;
      ctx.font = '600 13px "Archivo", sans-serif';
      ctx.fillText(ch.name, 10, sy + STRIP_H / 2 - (ch.unit ? 7 : 0));
      if (ch.unit) {
        ctx.fillStyle = COLORS.pencil;
        ctx.font = '500 11px "Archivo", sans-serif';
        ctx.fillText(ch.unit, 10, sy + STRIP_H / 2 + 10);
      }

      drawChannelTrace(ch, sy, cssW);

      // Strip divider
      ctx.fillStyle = COLORS.casing;
      ctx.fillRect(gw, sy + STRIP_H - 1, cssW - gw, 1);
      ctx.fillStyle = COLORS.graphite;
      ctx.fillRect(0, sy + STRIP_H - 1, gw, 1);
    });

    // Markers (orange triangle on axis + 1px orange line across all strips)
    for (const m of state.tape.markers || []) {
      const mx = msToX(Date.parse(m.at), cssW);
      if (mx >= gw && mx <= cssW) {
        ctx.fillStyle = COLORS.orange;
        ctx.fillRect(mx, AXIS_H, 1, channels.length * STRIP_H);
        ctx.beginPath();
        ctx.moveTo(mx, AXIS_H - 1);
        ctx.lineTo(mx - 5, AXIS_H - 9);
        ctx.lineTo(mx + 5, AXIS_H - 9);
        ctx.closePath();
        ctx.fill();
      }
    }

    // Bottom grip rail
    const gripRailY = AXIS_H + channels.length * STRIP_H;
    ctx.fillStyle = COLORS.casing;
    ctx.fillRect(0, gripRailY, cssW, GRIP_H);
    ctx.fillStyle = COLORS.graphite;
    ctx.fillRect(0, gripRailY, cssW, 1);

    // Orange playhead + Graphite grip
    const pxX = Math.max(gw, Math.min(cssW - 1, msToX(state.playheadMs, cssW)));
    ctx.fillStyle = COLORS.orange;
    ctx.fillRect(pxX - 1, 0, 2, gripRailY);
    ctx.fillStyle = COLORS.graphite;
    ctx.fillRect(pxX - 6, gripRailY + 2, 12, GRIP_H - 4);

    // Loading stylus sweep along top edge
    if (state.loading) {
      ctx.fillStyle = COLORS.graphite;
      const barW = 70;
      const sx = ((state.sweepPhase % 1) * (cssW + barW)) - barW;
      ctx.fillRect(sx, 0, barW, 2);
    }

    ctx.restore();
  }

  function findBucketAtPlayhead(ch) {
    const target = state.playheadMs;
    const tolMs = Math.max(30 * 60 * 1000, state.tape.bucket_seconds * 4000);
    let best = null;
    let bestDist = Infinity;
    for (const b of ch.buckets || []) {
      const mid = Date.parse(b.t);
      const d = Math.abs(mid - target);
      if (d <= tolMs && d < bestDist) {
        bestDist = d;
        best = b;
      }
    }
    return best;
  }

  function findGapAtPlayhead(ch) {
    for (const g of ch.gaps || []) {
      const f = Date.parse(g.from);
      const t = Date.parse(g.to);
      if (state.playheadMs >= f && state.playheadMs <= t) return g;
    }
    return null;
  }

  function updateReadout() {
    if (!state.tape) return;
    readoutTimeEl.textContent = formatLocalDateTime(state.playheadMs);
    readoutWindowEl.textContent = `${state.zoom} window`;

    const partsForLive = [`At ${readoutTimeEl.textContent}`];
    readoutGridEl.innerHTML = "";

    for (const ch of state.tape.channels || []) {
      const item = document.createElement("div");
      item.className = "bb-readout-item";

      const nameEl = document.createElement("span");
      nameEl.className = "bb-readout-ch";
      nameEl.textContent = ch.name;

      const valWrap = document.createElement("span");
      valWrap.className = "bb-readout-val bb-figures";

      const bucket = findBucketAtPlayhead(ch);
      const gap = !bucket ? findGapAtPlayhead(ch) : null;

      if (bucket) {
        let txt = "";
        if (ch.kind === "note") {
          txt = bucket.sample && bucket.sample.note ? bucket.sample.note : `${bucket.count} note`;
        } else if (ch.kind === "tap") {
          txt = `${bucket.max}${ch.unit ? " " + ch.unit : ""}`;
        } else {
          txt = `${bucket.val}${ch.unit ? " " + ch.unit : ""}`;
        }
        if (bucket.skew) txt += " (clock skew)";
        valWrap.textContent = txt;
        partsForLive.push(`${ch.name} ${txt}`);

        if (bucket.sample && !isDemo) {
          const editBtn = document.createElement("button");
          editBtn.type = "button";
          editBtn.className = "bb-readout-edit-btn";
          editBtn.textContent = "Edit";
          editBtn.addEventListener("click", () => openEventDialog(ch, bucket.sample));
          valWrap.appendChild(editBtn);
        }
      } else if (gap) {
        valWrap.classList.add("is-gap");
        const msg = `No data for ${gap.hours} h`;
        valWrap.textContent = msg;
        partsForLive.push(`${ch.name} ${msg}`);
      } else {
        valWrap.classList.add("is-gap");
        valWrap.textContent = "—";
      }

      item.appendChild(nameEl);
      item.appendChild(valWrap);
      readoutGridEl.appendChild(item);
    }

    window.clearTimeout(state.liveTimer);
    state.liveTimer = window.setTimeout(() => {
      readoutLiveEl.textContent = partsForLive.join(". ");
    }, 300);
  }

  function updateA11yTable() {
    if (!state.tape || !a11yTableWrap) return;
    const table = document.createElement("table");
    const caption = document.createElement("caption");
    caption.textContent = `Tape summary from ${formatLocalDateTime(state.fromMs)} to ${formatLocalDateTime(state.toMs)}`;
    table.appendChild(caption);

    const thead = document.createElement("thead");
    thead.innerHTML = "<tr><th>Channel</th><th>Events</th><th>Usual</th><th>Latest in window</th></tr>";
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    for (const ch of state.tape.channels || []) {
      const tr = document.createElement("tr");
      const lastB = ch.buckets && ch.buckets.length ? ch.buckets[ch.buckets.length - 1] : null;
      const usualTxt = ch.usual !== null && ch.usual !== undefined ? String(ch.usual) : "—";
      const latestTxt = lastB ? `${lastB.val} at ${formatLocalDateTime(Date.parse(lastB.t))}` : "No data";
      tr.innerHTML = `<td></td><td></td><td></td><td></td>`;
      tr.children[0].textContent = ch.name;
      tr.children[1].textContent = String(ch.total_events);
      tr.children[2].textContent = usualTxt;
      tr.children[3].textContent = latestTxt;
      tbody.appendChild(tr);
    }
    table.appendChild(tbody);
    a11yTableWrap.innerHTML = "";
    a11yTableWrap.appendChild(table);
  }

  function startLoadingSweep() {
    if (reducedMotion()) return;
    const step = () => {
      if (!state.loading) return;
      state.sweepPhase += 0.03;
      render();
      window.requestAnimationFrame(step);
    };
    window.requestAnimationFrame(step);
  }

  function runFirstLoadDrawIn() {
    const key = "bb_tape_drawn_v1";
    if (reducedMotion() || window.sessionStorage.getItem(key)) {
      state.drawProgress = 1;
      render();
      return;
    }
    window.sessionStorage.setItem(key, "1");
    state.drawProgress = 0;
    const startTs = performance.now();
    const duration = 600;
    const tick = (now) => {
      const p = Math.min(1, (now - startTs) / duration);
      state.drawProgress = p;
      render();
      if (p < 1) window.requestAnimationFrame(tick);
    };
    window.requestAnimationFrame(tick);
  }

  async function loadTape() {
    state.loading = true;
    startLoadingSweep();
    const cssW = Math.max(320, viewport.clientWidth || 720);
    const px = Math.max(200, Math.round(cssW - gutterWidth(cssW)));
    const url = `${app.dataset.tapeUrl}?from=${encodeURIComponent(new Date(state.fromMs).toISOString())}&to=${encodeURIComponent(new Date(state.toMs).toISOString())}&px=${px}`;

    try {
      const res = await fetch(url, { credentials: "same-origin" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      state.tape = data;
      errorEl.hidden = true;
      state.loading = false;
      runFirstLoadDrawIn();
      updateReadout();
      updateA11yTable();
    } catch {
      state.loading = false;
      errorEl.hidden = false;
      if (state.tape) render();
    }
  }

  function recordBurnish(ms) {
    if (reducedMotion()) return;
    if (state.burnishMinMs === null || ms < state.burnishMinMs) state.burnishMinMs = ms;
    if (state.burnishMaxMs === null || ms > state.burnishMaxMs) state.burnishMaxMs = ms;
    window.clearTimeout(state.burnishTimer);
    state.burnishTimer = window.setTimeout(() => {
      state.burnishMinMs = null;
      state.burnishMaxMs = null;
      render();
    }, 1000);
  }

  function movePlayheadTo(ms) {
    const clamped = Math.max(state.fromMs, Math.min(state.toMs, ms));
    recordBurnish(clamped);
    state.playheadMs = clamped;
    syncHash();
    render();
    updateReadout();
  }

  // Markers Drawer & CRUD
  function openDrawer(open) {
    drawer.hidden = !open;
    shellEl.classList.toggle("has-drawer", open);
    toggleMarkersBtn.setAttribute("aria-expanded", open ? "true" : "false");
    syncHash();
  }

  function renderMarkersList() {
    markersListEl.innerHTML = "";
    markersEmptyEl.hidden = state.allMarkers.length > 0;
    for (const m of state.allMarkers) {
      const li = document.createElement("li");
      li.className = "bb-marker-item";

      const top = document.createElement("div");
      top.className = "bb-marker-top";

      const jumpBtn = document.createElement("button");
      jumpBtn.type = "button";
      jumpBtn.className = "bb-marker-jump";
      jumpBtn.textContent = m.title;
      jumpBtn.addEventListener("click", () => {
        const ms = Date.parse(m.at);
        setWindowFromZoom(state.zoom, ms);
        loadTape();
      });

      const sev = document.createElement("span");
      sev.className = "bb-marker-sev";
      sev.setAttribute("aria-label", `Severity ${m.severity}`);
      for (let i = 0; i < m.severity; i++) {
        const sq = document.createElement("span");
        sq.className = "bb-sev-sq";
        sev.appendChild(sq);
      }

      top.appendChild(jumpBtn);
      top.appendChild(sev);

      const meta = document.createElement("div");
      meta.className = "bb-marker-meta bb-figures";
      meta.textContent = formatLocalDateTime(Date.parse(m.at));

      const actions = document.createElement("div");
      actions.className = "bb-marker-actions";

      const invBtn = document.createElement("button");
      invBtn.type = "button";
      invBtn.className = "bb-mini-btn";
      invBtn.textContent = "Investigate";
      invBtn.addEventListener("click", () => investigateMarker(m));
      actions.appendChild(invBtn);

      if (!isDemo) {
        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "bb-mini-btn";
        editBtn.textContent = "Edit";
        editBtn.addEventListener("click", () => openMarkerDialog(m));

        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "bb-mini-btn";
        delBtn.textContent = "Delete";
        delBtn.addEventListener("click", () => deleteMarker(m.id));

        actions.appendChild(editBtn);
        actions.appendChild(delBtn);
      }

      li.appendChild(top);
      li.appendChild(meta);
      if (actions.children.length) li.appendChild(actions);
      markersListEl.appendChild(li);
    }
  }

  async function loadMarkers() {
    try {
      const res = await fetch(app.dataset.markersUrl, { credentials: "same-origin" });
      if (!res.ok) return;
      const data = await res.json();
      state.allMarkers = data.markers || [];
      renderMarkersList();
    } catch {
      // Ignore quietly
    }
  }

  function openMarkerDialog(existing = null) {
    if (isDemo) return;
    markerErrorEl.hidden = true;
    if (existing) {
      markerDialogTitle.textContent = "Edit marker";
      markerIdInput.value = String(existing.id);
      markerTitleInput.value = existing.title;
      markerAtInput.value = toDatetimeLocalValue(Date.parse(existing.at));
      markerSeverityInput.value = String(existing.severity);
    } else {
      markerDialogTitle.textContent = "Add marker";
      markerIdInput.value = "";
      markerTitleInput.value = "";
      markerAtInput.value = toDatetimeLocalValue(state.playheadMs);
      markerSeverityInput.value = "2";
    }
    markerDialog.showModal();
    markerTitleInput.focus();
  }

  async function deleteMarker(id) {
    const res = await fetch(`${app.dataset.markersUrl}${id}/`, {
      method: "DELETE",
      credentials: "same-origin",
      headers: { "X-CSRFToken": currentCsrf() },
    });
    if (res.ok) {
      showToast("Marker deleted");
      await Promise.all([loadMarkers(), loadTape()]);
    }
  }

  function animateRunBack(targetMs) {
    if (reducedMotion()) return Promise.resolve();
    const startMs = Math.max(state.fromMs, targetMs);
    const endMs = Math.max(state.fromMs, targetMs - 72 * 3600 * 1000);
    const t0 = performance.now();
    const dur = 700;
    return new Promise((resolve) => {
      const frame = (now) => {
        const p = Math.min(1, (now - t0) / dur);
        movePlayheadTo(startMs + (endMs - startMs) * p);
        if (p < 1) {
          window.requestAnimationFrame(frame);
        } else {
          resolve();
        }
      };
      window.requestAnimationFrame(frame);
    });
  }

  async function investigateMarker(marker) {
    const markerMs = Date.parse(marker.at);
    if (markerMs < state.fromMs || markerMs > state.toMs) {
      setWindowFromZoom("72h", markerMs);
      await loadTape();
    }
    const animPromise = animateRunBack(markerMs);
    const fetchPromise = fetch(`${app.dataset.markersUrl}${marker.id}/investigate/`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRFToken": currentCsrf() },
    });
    const [, res] = await Promise.all([animPromise, fetchPromise]);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast(err.detail || "Could not create report");
      return;
    }
    const data = await res.json();
    window.location.assign(`${data.url}?reveal=1`);
  }

  markerCancelBtn.addEventListener("click", () => markerDialog.close());

  markerForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    markerErrorEl.hidden = true;
    const id = markerIdInput.value;
    const title = markerTitleInput.value.trim();
    const localAt = markerAtInput.value;
    if (!title || !localAt) {
      markerErrorEl.textContent = "Title and time are required.";
      markerErrorEl.hidden = false;
      return;
    }
    const isoAt = new Date(localAt).toISOString();
    const body = {
      title,
      at: isoAt,
      severity: Number(markerSeverityInput.value),
    };
    const url = id ? `${app.dataset.markersUrl}${id}/` : app.dataset.markersUrl;
    const method = id ? "PATCH" : "POST";
    const res = await fetch(url, {
      method,
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": currentCsrf(),
      },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      markerErrorEl.textContent = err.detail || "Could not save marker.";
      markerErrorEl.hidden = false;
      return;
    }
    markerDialog.close();
    showToast(id ? "Marker updated" : "Marker added");
    openDrawer(true);
    await Promise.all([loadMarkers(), loadTape()]);
  });

  // Event Edit / Void Dialog
  function openEventDialog(ch, sample) {
    eventErrorEl.hidden = true;
    eventIdInput.value = String(sample.id);
    eventKindInput.value = ch.kind;
    eventValueField.hidden = ch.kind === "note";
    eventValueInput.value = sample.value !== null && sample.value !== undefined ? String(sample.value) : "";
    eventAtInput.value = toDatetimeLocalValue(Date.parse(sample.occurred_at));
    eventNoteInput.value = sample.note || "";
    eventReasonInput.value = "";
    eventDialog.showModal();
  }

  eventCancelBtn.addEventListener("click", () => eventDialog.close());

  eventForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    eventErrorEl.hidden = true;
    const id = eventIdInput.value;
    const kind = eventKindInput.value;
    const payload = {
      occurred_at: new Date(eventAtInput.value).toISOString(),
      note: eventNoteInput.value.trim(),
      reason: eventReasonInput.value.trim(),
    };
    if (kind !== "note") payload.value = eventValueInput.value;

    const res = await fetch(`${app.dataset.eventsUrl}${id}/`, {
      method: "PATCH",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": currentCsrf(),
      },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      eventErrorEl.textContent = err.detail || "Could not save revision.";
      eventErrorEl.hidden = false;
      return;
    }
    eventDialog.close();
    showToast("Revision saved");
    await loadTape();
  });

  eventVoidBtn.addEventListener("click", async () => {
    const id = eventIdInput.value;
    const res = await fetch(`${app.dataset.eventsUrl}${id}/void/`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRFToken": currentCsrf() },
    });
    if (res.ok) {
      eventDialog.close();
      showToast("Event voided");
      await loadTape();
    }
  });

  // Pointer & Touch Scrubbing / Pinch-Zoom / Long-press
  let longPressTimer = null;

  canvas.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "touch") {
      longPressTimer = window.setTimeout(() => {
        const rect = canvas.getBoundingClientRect();
        movePlayheadTo(xToMs(e.clientX - rect.left, rect.width));
        openMarkerDialog();
      }, 550);
    }
    state.dragging = true;
    canvas.setPointerCapture(e.pointerId);
    const rect = canvas.getBoundingClientRect();
    movePlayheadTo(xToMs(e.clientX - rect.left, rect.width));
  });

  canvas.addEventListener("pointermove", (e) => {
    if (longPressTimer) {
      window.clearTimeout(longPressTimer);
      longPressTimer = null;
    }
    if (!state.dragging) return;
    const rect = canvas.getBoundingClientRect();
    movePlayheadTo(xToMs(e.clientX - rect.left, rect.width));
  });

  const endDrag = () => {
    if (longPressTimer) {
      window.clearTimeout(longPressTimer);
      longPressTimer = null;
    }
    state.dragging = false;
  };
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);

  canvas.addEventListener(
    "touchstart",
    (e) => {
      if (e.touches.length === 2) {
        const dx = e.touches[0].clientX - e.touches[1].clientX;
        const dy = e.touches[0].clientY - e.touches[1].clientY;
        state.pinchStartDist = Math.hypot(dx, dy);
      }
    },
    { passive: true }
  );

  canvas.addEventListener(
    "touchmove",
    (e) => {
      if (e.touches.length === 2 && state.pinchStartDist) {
        const dx = e.touches[0].clientX - e.touches[1].clientX;
        const dy = e.touches[0].clientY - e.touches[1].clientY;
        const dist = Math.hypot(dx, dy);
        const ratio = dist / state.pinchStartDist;
        const idx = ZOOM_KEYS.indexOf(state.zoom);
        if (ratio > 1.25 && idx > 0) {
          state.pinchStartDist = dist;
          setWindowFromZoom(ZOOM_KEYS[idx - 1], state.playheadMs);
          loadTape();
        } else if (ratio < 0.78 && idx < ZOOM_KEYS.length - 1) {
          state.pinchStartDist = dist;
          setWindowFromZoom(ZOOM_KEYS[idx + 1], state.playheadMs);
          loadTape();
        }
      }
    },
    { passive: true }
  );

  // Toolbar & Shortcuts
  document.querySelectorAll(".bb-zoom-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      setWindowFromZoom(btn.dataset.zoom, state.playheadMs);
      loadTape();
    });
  });

  addMarkerBtn.addEventListener("click", () => openMarkerDialog());
  toggleMarkersBtn.addEventListener("click", () => openDrawer(drawer.hidden));
  closeMarkersBtn.addEventListener("click", () => openDrawer(false));
  retryBtn.addEventListener("click", loadTape);
  shortcutsBtn.addEventListener("click", () => shortcutsDialog.showModal());
  shortcutsCloseBtn.addEventListener("click", () => shortcutsDialog.close());

  document.addEventListener("keydown", (e) => {
    const tag = document.activeElement ? document.activeElement.tagName : "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || markerDialog.open || eventDialog.open) {
      return;
    }
    if (e.key === "?") {
      e.preventDefault();
      if (shortcutsDialog.open) shortcutsDialog.close();
      else shortcutsDialog.showModal();
      return;
    }
    if (e.key >= "1" && e.key <= "6") {
      const z = ZOOM_KEYS[Number(e.key) - 1];
      if (z) {
        e.preventDefault();
        setWindowFromZoom(z, state.playheadMs);
        loadTape();
      }
      return;
    }
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      const dir = e.key === "ArrowLeft" ? -1 : 1;
      const stepMs = e.shiftKey ? 24 * 3600 * 1000 : Math.max(60 * 1000, (state.toMs - state.fromMs) / 48);
      const next = state.playheadMs + dir * stepMs;
      if (next < state.fromMs || next > state.toMs) {
        setWindowFromZoom(state.zoom, next);
        loadTape();
      } else {
        movePlayheadTo(next);
      }
      return;
    }
    if (e.key === "m" || e.key === "M") {
      e.preventDefault();
      openMarkerDialog();
      return;
    }
    if ((e.key === "i" || e.key === "I") && state.allMarkers.length) {
      e.preventDefault();
      let nearest = state.allMarkers[0];
      let best = Infinity;
      for (const m of state.allMarkers) {
        const d = Math.abs(Date.parse(m.at) - state.playheadMs);
        if (d < best) {
          best = d;
          nearest = m;
        }
      }
      investigateMarker(nearest);
    }
  });

  window.addEventListener("resize", render);
  window.addEventListener("hashchange", () => {
    parseHash();
    setWindowFromZoom(state.zoom, state.playheadMs);
    loadTape();
  });

  // Initialize
  parseHash();
  setWindowFromZoom(state.zoom, state.playheadMs);
  loadTape();
  loadMarkers();
}
