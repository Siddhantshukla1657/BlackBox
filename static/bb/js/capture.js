const DB_NAME = "blackbox_queue_v1";
const STORE_EVENTS = "events";
const DOUBLE_TAP_MS = 800;
const LONG_PRESS_MS = 500;

const appEl = document.getElementById("bb-capture-app");
const queueIndicator = document.getElementById("bb-queue-indicator");
const queueCountEl = document.getElementById("bb-queue-count");
const authWarning = document.getElementById("bb-auth-warning");
const authWarningText = document.getElementById("bb-auth-warning-text");

const valueRow = document.getElementById("bb-value-row");
const valueForm = document.getElementById("bb-value-form");
const valueLabel = document.getElementById("bb-value-label");
const valueInput = document.getElementById("bb-value-input");
const noteInput = document.getElementById("bb-note-input");
const valueError = document.getElementById("bb-value-error");
const valueCancel = document.getElementById("bb-value-cancel");

const lastTapByChannel = new Map();
let activeChannel = null;
let isReplaying = false;

function makeUuid() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID();
  }
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

function getCookie(name) {
  const prefix = `${name}=`;
  const parts = document.cookie.split(";");
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return "";
}

function getCsrfToken() {
  return getCookie("csrftoken") || (appEl ? appEl.dataset.csrf : "");
}

function openQueueDb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_EVENTS)) {
        db.createObjectStore(STORE_EVENTS, { keyPath: "client_uuid" });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function putQueuedEvent(item) {
  const db = await openQueueDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_EVENTS, "readwrite");
    tx.objectStore(STORE_EVENTS).put(item);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

async function getAllQueuedEvents() {
  const db = await openQueueDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_EVENTS, "readonly");
    const req = tx.objectStore(STORE_EVENTS).getAll();
    req.onsuccess = () => resolve(req.result || []);
    req.onerror = () => reject(req.error);
  });
}

async function deleteQueuedEvents(uuids) {
  if (!uuids.length) return;
  const db = await openQueueDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_EVENTS, "readwrite");
    const store = tx.objectStore(STORE_EVENTS);
    for (const id of uuids) {
      store.delete(id);
    }
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

async function refreshQueueIndicator(authExpired = false) {
  try {
    const queued = await getAllQueuedEvents();
    const n = queued.length;
    if (queueIndicator && queueCountEl) {
      queueCountEl.textContent = String(n);
      queueIndicator.hidden = n === 0;
    }
    if (authWarning && authWarningText) {
      if (authExpired && n > 0) {
        const noun = n === 1 ? "event" : "events";
        authWarningText.textContent = `Signed out. Sign in to send ${n} waiting ${noun}.`;
        authWarning.hidden = false;
      } else if (!authExpired) {
        authWarning.hidden = true;
      }
    }
  } catch {
    // IndexedDB unavailable in private mode fallback
  }
}

function animateKeyPress(btn) {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  if (typeof btn.animate === "function") {
    btn.animate(
      [
        { transform: "translateY(0) scaleY(1)" },
        { transform: "translateY(2px) scaleY(0.97)", offset: 0.45 },
        { transform: "translateY(0) scaleY(1)" },
      ],
      { duration: 110, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" }
    );
  }
}

function rejectDoubleTap(btn) {
  btn.classList.remove("is-rejected");
  void btn.offsetWidth;
  btn.classList.add("is-rejected");
  window.setTimeout(() => btn.classList.remove("is-rejected"), 120);
}

function setChannelFeedback(slug, text) {
  const el = document.querySelector(`[data-feedback-for="${CSS.escape(slug)}"]`);
  if (!el) return;
  el.textContent = text;
  window.setTimeout(() => {
    if (el.textContent === text) el.textContent = "";
  }, 2200);
}

function bumpTodayCount(slug) {
  const el = document.querySelector(`[data-count-for="${CSS.escape(slug)}"]`);
  if (!el) return;
  const current = parseInt(el.textContent || "0", 10);
  if (!Number.isNaN(current)) {
    el.textContent = String(current + 1);
  }
}

async function scheduleBackgroundSync() {
  if ("serviceWorker" in navigator && "SyncManager" in window) {
    try {
      const reg = await navigator.serviceWorker.ready;
      await reg.sync.register("bb-replay-queue");
    } catch {
      // Safari / unsupported browsers fall back to online + on-open replay
    }
  }
}

async function postSingleEvent(item) {
  const url = appEl ? appEl.dataset.eventsUrl : "/api/v1/events/";
  const res = await fetch(url, {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": getCsrfToken(),
    },
    body: JSON.stringify(item),
  });
  return res;
}

async function recordEvent(btn, payload) {
  const item = {
    client_uuid: makeUuid(),
    channel: payload.channel,
    occurred_at: new Date().toISOString(),
    source: "web",
  };
  if (payload.value !== undefined && payload.value !== "") {
    item.value = payload.value;
  }
  if (payload.note) {
    item.note = payload.note;
  }

  animateKeyPress(btn);
  bumpTodayCount(item.channel);
  await putQueuedEvent(item);
  await refreshQueueIndicator();

  if (!navigator.onLine) {
    setChannelFeedback(item.channel, "Queued");
    await scheduleBackgroundSync();
    return;
  }

  try {
    const res = await postSingleEvent(item);
    if (res.status === 200 || res.status === 201) {
      await deleteQueuedEvents([item.client_uuid]);
      await refreshQueueIndicator(false);
      setChannelFeedback(item.channel, "Logged");
      // Drain any older queued events opportunistically
      replayQueue();
    } else if (res.status === 401 || res.status === 403) {
      await refreshQueueIndicator(true);
      setChannelFeedback(item.channel, "Sign in needed");
    } else if (res.status === 400 || res.status === 422) {
      const body = await res.json().catch(() => ({}));
      await deleteQueuedEvents([item.client_uuid]);
      await refreshQueueIndicator();
      setChannelFeedback(item.channel, body.detail || "Rejected");
    } else {
      setChannelFeedback(item.channel, "Queued");
      await scheduleBackgroundSync();
    }
  } catch {
    setChannelFeedback(item.channel, "Queued");
    await scheduleBackgroundSync();
  }
}

async function replayQueue() {
  if (isReplaying || !navigator.onLine || !appEl) return;
  isReplaying = true;
  try {
    const queued = await getAllQueuedEvents();
    if (!queued.length) {
      await refreshQueueIndicator(false);
      return;
    }

    const batchUrl = appEl.dataset.batchUrl || "/api/v1/events/batch/";
    const chunk = queued.slice(0, 200);
    const res = await fetch(batchUrl, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken(),
      },
      body: JSON.stringify({ events: chunk }),
    });

    if (res.status === 401 || res.status === 403) {
      await refreshQueueIndicator(true);
      return;
    }

    if (res.ok || res.status === 207) {
      const data = await res.json();
      const acknowledged = [];
      for (const item of data.results || []) {
        if (item.client_uuid && [200, 201, 400, 422].includes(item.status)) {
          acknowledged.push(item.client_uuid);
        }
      }
      await deleteQueuedEvents(acknowledged);
      await refreshQueueIndicator(false);
    }
  } catch {
    // Keep queued offline
  } finally {
    isReplaying = false;
  }
}

function openValueRow(btn, forceNote = false) {
  const slug = btn.dataset.channel;
  const name = btn.dataset.name;
  const kind = btn.dataset.kind;
  const unit = btn.dataset.unit;
  const minVal = btn.dataset.min;
  const maxVal = btn.dataset.max;

  document.querySelectorAll(".bb-key.is-active").forEach((el) => el.classList.remove("is-active"));
  btn.classList.add("is-active");

  activeChannel = { btn, slug, name, kind, unit, minVal, maxVal, forceNote };
  valueError.hidden = true;
  valueError.textContent = "";
  valueInput.value = "";
  noteInput.value = "";

  if (kind === "note") {
    valueLabel.textContent = name;
    valueInput.type = "text";
    valueInput.removeAttribute("min");
    valueInput.removeAttribute("max");
    valueInput.removeAttribute("step");
    valueInput.placeholder = "Write a short note";
    valueInput.required = true;
    noteInput.hidden = true;
  } else if (kind === "tap" && forceNote) {
    valueLabel.textContent = `${name} note`;
    valueInput.type = "text";
    valueInput.removeAttribute("min");
    valueInput.removeAttribute("max");
    valueInput.removeAttribute("step");
    valueInput.placeholder = "Optional note";
    valueInput.required = false;
    noteInput.hidden = true;
  } else {
    const unitLabel = unit ? ` (${unit})` : "";
    const rangeLabel = minVal !== "" && maxVal !== "" ? ` [${minVal}–${maxVal}]` : "";
    valueLabel.textContent = `${name}${unitLabel}${rangeLabel}`;
    valueInput.type = "number";
    valueInput.step = kind === "scale" ? "0.5" : "any";
    if (minVal !== "") valueInput.min = minVal;
    else valueInput.removeAttribute("min");
    if (maxVal !== "") valueInput.max = maxVal;
    else valueInput.removeAttribute("max");
    valueInput.placeholder = unit || "Value";
    valueInput.required = true;
    noteInput.hidden = !forceNote;
  }

  valueRow.hidden = false;
  valueInput.focus();
}

function closeValueRow() {
  if (activeChannel) {
    activeChannel.btn.classList.remove("is-active");
    activeChannel = null;
  }
  valueRow.hidden = true;
  valueError.hidden = true;
}

function handleChannelTrigger(btn, withNote = false) {
  const slug = btn.dataset.channel;
  const kind = btn.dataset.kind;
  const now = Date.now();
  const prev = lastTapByChannel.get(slug) || 0;

  if (kind === "tap" && !withNote) {
    if (now - prev < DOUBLE_TAP_MS) {
      rejectDoubleTap(btn);
      return;
    }
    lastTapByChannel.set(slug, now);
    closeValueRow();
    recordEvent(btn, { channel: slug });
    return;
  }

  openValueRow(btn, withNote);
}

if (appEl) {
  const keys = Array.from(document.querySelectorAll(".bb-key"));

  for (const btn of keys) {
    let pressTimer = null;
    let longPressed = false;

    btn.addEventListener("pointerdown", () => {
      longPressed = false;
      pressTimer = window.setTimeout(() => {
        longPressed = true;
        handleChannelTrigger(btn, true);
      }, LONG_PRESS_MS);
    });

    const cancelPressTimer = () => {
      if (pressTimer !== null) {
        window.clearTimeout(pressTimer);
        pressTimer = null;
      }
    };

    btn.addEventListener("pointerup", cancelPressTimer);
    btn.addEventListener("pointerleave", cancelPressTimer);
    btn.addEventListener("pointercancel", cancelPressTimer);

    btn.addEventListener("click", (e) => {
      if (longPressed) {
        e.preventDefault();
        longPressed = false;
        return;
      }
      handleChannelTrigger(btn, e.shiftKey);
    });
  }

  valueCancel.addEventListener("click", closeValueRow);

  valueForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!activeChannel) return;

    const { btn, slug, name, kind, minVal, maxVal, forceNote } = activeChannel;
    const raw = valueInput.value.trim();

    if (kind === "note") {
      if (!raw) {
        valueError.textContent = "Enter a short note before logging.";
        valueError.hidden = false;
        valueInput.focus();
        return;
      }
      closeValueRow();
      await recordEvent(btn, { channel: slug, note: raw });
      return;
    }

    if (kind === "tap" && forceNote) {
      closeValueRow();
      await recordEvent(btn, { channel: slug, note: raw });
      return;
    }

    const num = Number(raw);
    if (!raw || Number.isNaN(num) || !Number.isFinite(num)) {
      valueError.textContent = `${name} requires a valid number.`;
      valueError.hidden = false;
      valueInput.focus();
      return;
    }
    if (minVal !== "" && num < Number(minVal)) {
      valueError.textContent = `Allowed minimum is ${minVal}.`;
      valueError.hidden = false;
      valueInput.focus();
      return;
    }
    if (maxVal !== "" && num > Number(maxVal)) {
      valueError.textContent = `Allowed maximum is ${maxVal}.`;
      valueError.hidden = false;
      valueInput.focus();
      return;
    }

    const noteVal = noteInput.hidden ? "" : noteInput.value.trim();
    closeValueRow();
    await recordEvent(btn, { channel: slug, value: raw, note: noteVal });
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !valueRow.hidden) {
      closeValueRow();
      return;
    }
    const tag = document.activeElement ? document.activeElement.tagName : "";
    if (tag === "INPUT" || tag === "TEXTAREA" || e.metaKey || e.ctrlKey || e.altKey) {
      return;
    }
    if (e.key >= "1" && e.key <= "9") {
      const target = document.querySelector(`.bb-key[data-index="${e.key}"]`);
      if (target) {
        e.preventDefault();
        handleChannelTrigger(target, false);
      }
    }
  });

  window.addEventListener("online", replayQueue);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      replayQueue();
    }
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
    navigator.serviceWorker.addEventListener("message", (event) => {
      if (event.data && event.data.type === "BB_REPLAY_QUEUE") {
        replayQueue();
      }
    });
  }

  refreshQueueIndicator();
  replayQueue();
}
