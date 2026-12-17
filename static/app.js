/* Modbus TCP Test Bench - front-end logic (vanilla JS, no dependencies) */
"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  serverType: "hr",
  clientPollTimer: null,
  clientPollBusy: false,
};

// ------------------------------------------------------------------ helpers
async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(path, init);
  let data = null;
  try { data = await resp.json(); } catch (e) { data = null; }
  if (!resp.ok) {
    const raw = data && (data.error || data.message);
    const text = typeof raw === "string" ? raw : (raw ? JSON.stringify(raw) : `HTTP ${resp.status}`);
    const err = new Error(text);
    err.data = data;
    err.status = resp.status;
    throw err;
  }
  return data;
}

function setMsg(el, text, kind) {
  if (typeof el === "string") el = $(el);
  if (!el) return;
  el.textContent = text || "";
  el.className = "msg" + (kind ? " " + kind : "");
}

function setGlobalMsg(text, kind) {
  const el = $("global-msg");
  el.textContent = text || "";
  el.className = kind || "";
}

function parseRegInput(text) {
  const s = String(text).trim();
  if (!s) return null;
  let v;
  if (/^[+-]?0x[0-9a-f]+$/i.test(s)) v = parseInt(s, 16);
  else if (/^[+-]?\d+$/.test(s)) v = parseInt(s, 10);
  else return null;
  if (!Number.isFinite(v) || v < -32768 || v > 65535) return null;
  return v & 0xFFFF;
}

function hex16(v) {
  return "0x" + (Number(v) & 0xFFFF).toString(16).toUpperCase().padStart(4, "0");
}

function makeTbodyMessage(tbody, colspan, text) {
  tbody.innerHTML = "";
  const tr = document.createElement("tr");
  const td = document.createElement("td");
  td.colSpan = colspan;
  td.className = "empty";
  td.textContent = text;
  tr.appendChild(td);
  tbody.appendChild(tr);
}

// ================================================================== SERVER
function renderServerStatus(st) {
  if (!st) return;
  const pill = $("srv-state");
  pill.textContent = st.running ? "running" : "stopped";
  pill.className = "pill " + (st.running ? "running" : "stopped");
  $("srv-start").disabled = !!st.running;
  $("srv-stop").disabled = !st.running;
  $("srv-pending").textContent = st.pending ? `${st.pending} queued write(s)` : "";
}

function fillServerForm(st) {
  if (!st) return;
  if (st.bind !== undefined) $("srv-bind").value = st.bind;
  if (st.port !== undefined) $("srv-port").value = st.port;
  if (st.sizes) {
    for (const t of ["hr", "ir", "co", "di"]) {
      if (st.sizes[t] !== undefined) $("srv-size-" + t).value = st.sizes[t];
    }
  }
}

async function refreshServerStatus() {
  try {
    const st = await api("/api/server/status");
    renderServerStatus(st);
    return st;
  } catch (e) {
    setMsg("srv-msg", e.message, "err");
    return null;
  }
}

function readSizes() {
  return {
    hr: Number($("srv-size-hr").value),
    ir: Number($("srv-size-ir").value),
    co: Number($("srv-size-co").value),
    di: Number($("srv-size-di").value),
  };
}

async function startServer() {
  const body = {
    bind: $("srv-bind").value.trim() || "0.0.0.0",
    port: Number($("srv-port").value),
    sizes: readSizes(),
  };
  setMsg("srv-msg", "Starting...", "");
  try {
    const st = await api("/api/server/start", { method: "POST", body });
    renderServerStatus(st);
    if (st.running) {
      setMsg("srv-msg", `Listening on ${st.bind}:${st.port}`, "ok");
      loadServerValues();
    } else {
      setMsg("srv-msg", st.error || "Failed to start", "err");
    }
  } catch (e) {
    setMsg("srv-msg", e.message, "err");
    if (e.data) renderServerStatus(e.data);
    refreshServerStatus();
  }
}

async function stopServer() {
  try {
    const st = await api("/api/server/stop", { method: "POST" });
    renderServerStatus(st);
    setMsg("srv-msg", "Server stopped", "");
  } catch (e) {
    setMsg("srv-msg", e.message, "err");
  }
}

function selectServerTab(type) {
  state.serverType = type;
  for (const btn of $("srv-tabs").querySelectorAll(".tab")) {
    btn.classList.toggle("active", btn.dataset.type === type);
  }
}

async function loadServerValues() {
  const type = state.serverType;
  const start = Number($("srv-startaddr").value);
  const count = Number($("srv-count").value);
  const tbody = $("srv-tbody");
  setMsg("srv-grid-msg", "", "");
  try {
    const data = await api(`/api/server/values?type=${encodeURIComponent(type)}&start=${start}&count=${count}`);
    renderServerGrid(data);
  } catch (e) {
    makeTbodyMessage(tbody, 3, e.message);
  }
}

function renderServerGrid(data) {
  const tbody = $("srv-tbody");
  tbody.innerHTML = "";
  const isBit = data.type === "co" || data.type === "di";
  const head = document.querySelector("#srv-table thead tr");
  head.children[1].textContent = isBit ? "Value (checkbox)" : "Value (dec / 0x hex)";

  const frag = document.createDocumentFragment();
  data.values.forEach((val, i) => {
    const addr = data.start + i;
    const tr = document.createElement("tr");

    const tdAddr = document.createElement("td");
    tdAddr.className = "addr";
    tdAddr.textContent = addr;
    tr.appendChild(tdAddr);

    if (isBit) {
      const td = document.createElement("td");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.className = "srv-bit";
      cb.dataset.addr = String(addr);
      cb.checked = !!val;
      td.appendChild(cb);
      tr.appendChild(td);

      const tdHex = document.createElement("td");
      tdHex.className = "mono";
      tdHex.textContent = val ? "1" : "0";
      cb.addEventListener("change", () => { tdHex.textContent = cb.checked ? "1" : "0"; });
      tr.appendChild(tdHex);
    } else {
      const tdVal = document.createElement("td");
      const inp = document.createElement("input");
      inp.type = "text";
      inp.className = "srv-val";
      inp.dataset.addr = String(addr);
      inp.value = String(val);
      tdVal.appendChild(inp);
      tr.appendChild(tdVal);

      const tdHex = document.createElement("td");
      tdHex.className = "mono";
      tdHex.textContent = hex16(val);
      inp.addEventListener("input", () => {
        const parsed = parseRegInput(inp.value);
        tdHex.textContent = parsed === null ? "?" : hex16(parsed);
      });
      tr.appendChild(tdHex);
    }
    frag.appendChild(tr);
  });
  tbody.appendChild(frag);
}

async function writeServerChanges() {
  const type = state.serverType;
  const isBit = type === "co" || type === "di";
  const values = [];
  let addr = null;
  let bad = null;

  if (isBit) {
    for (const cb of $("srv-tbody").querySelectorAll(".srv-bit")) {
      if (addr === null) addr = Number(cb.dataset.addr);
      values.push(cb.checked ? 1 : 0);
    }
  } else {
    for (const inp of $("srv-tbody").querySelectorAll(".srv-val")) {
      if (addr === null) addr = Number(inp.dataset.addr);
      const parsed = parseRegInput(inp.value);
      if (parsed === null) {
        bad = `Invalid value at ${type}[${inp.dataset.addr}]: "${inp.value}" (use 0..65535, -32768..65535 or 0x hex)`;
        break;
      }
      values.push(parsed);
    }
  }
  if (bad) { setMsg("srv-grid-msg", bad, "err"); return; }
  if (!values.length || addr === null) { setMsg("srv-grid-msg", "No values loaded – click Load first", "err"); return; }

  try {
    const res = await api("/api/server/write", { method: "POST", body: { type, addr, values } });
    await loadServerValues();
    setMsg("srv-grid-msg", `Wrote ${values.length} value(s) to ${type}[${addr}..${addr + values.length - 1}] (${res.result})`, "ok");
  } catch (e) {
    setMsg("srv-grid-msg", e.message, "err");
  }
}

async function clearServer() {
  try {
    const res = await api("/api/server/clear", { method: "POST" });
    setMsg("srv-msg", res.message, "ok");
    const st = await refreshServerStatus();
    if (st && st.running) loadServerValues();
    else makeTbodyMessage($("srv-tbody"), 3, "Server stopped. Blocks start zeroed on next start.");
  } catch (e) {
    setMsg("srv-msg", e.message, "err");
  }
}

// ================================================================== CLIENT
function fillClientForm(cfg) {
  if (!cfg) return;
  if (cfg.host !== undefined) $("cli-host").value = cfg.host;
  if (cfg.port !== undefined) $("cli-port").value = cfg.port;
  if (cfg.unit !== undefined) $("cli-unit").value = cfg.unit;
  if (cfg.fc !== undefined) $("cli-fc").value = String(cfg.fc);
  if (cfg.address !== undefined) $("cli-address").value = cfg.address;
  if (cfg.count !== undefined) $("cli-count").value = cfg.count;
  if (cfg.interval_ms !== undefined) $("cli-interval").value = cfg.interval_ms;
  if (cfg.timeout !== undefined) $("cli-timeout").value = cfg.timeout;
}

function collectClientCfg() {
  return {
    host: $("cli-host").value.trim(),
    port: Number($("cli-port").value),
    unit: Number($("cli-unit").value),
    fc: Number($("cli-fc").value),
    address: Number($("cli-address").value),
    count: Number($("cli-count").value),
    interval_ms: Number($("cli-interval").value),
    timeout: Number($("cli-timeout").value),
  };
}

function renderClient(payload) {
  if (!payload) return;
  const running = !!payload.running;
  const pill = $("cli-state");
  pill.textContent = running ? "polling" : "stopped";
  pill.className = "pill " + (running ? "running" : "stopped");
  $("cli-start").disabled = running;
  $("cli-stop").disabled = !running;
  const s = payload.stats || { ok: 0, fail: 0 };
  $("cli-stats").textContent = `OK ${s.ok} / Fail ${s.fail}`;

  const res = payload.result;
  const meta = $("cli-result-meta");
  const rawTbody = $("cli-raw-tbody");

  if (!res) {
    meta.textContent = "";
    meta.className = "msg";
    makeTbodyMessage(rawTbody, 3, "No result yet.");
  } else if (!res.ok) {
    meta.textContent = `ERROR after ${res.elapsed_ms} ms: ${res.error}`;
    meta.className = "msg err";
    makeTbodyMessage(rawTbody, 3, res.error || "Request failed");
  } else {
    meta.textContent = `FC${res.fc} start ${res.start} count ${res.count} – ${res.elapsed_ms} ms – ${new Date(res.ts * 1000).toLocaleTimeString()}`;
    meta.className = "msg ok";
    rawTbody.innerHTML = "";
    const frag = document.createDocumentFragment();
    res.values.forEach((v, i) => {
      const tr = document.createElement("tr");
      const addr = Number(res.start) + i;

      const tdAddr = document.createElement("td");
      tdAddr.className = "addr";
      tdAddr.textContent = addr;
      tr.appendChild(tdAddr);

      const tdVal = document.createElement("td");
      tdVal.className = "num";
      tdVal.textContent = typeof v === "boolean" ? (v ? "TRUE" : "FALSE") : String(v);
      tr.appendChild(tdVal);

      const tdHex = document.createElement("td");
      tdHex.className = "mono";
      tdHex.textContent = typeof v === "boolean" ? (v ? "1" : "0") : hex16(v);
      tr.appendChild(tdHex);

      frag.appendChild(tr);
    });
    rawTbody.appendChild(frag);
  }
}

function stopClientPolling() {
  if (state.clientPollTimer) {
    clearInterval(state.clientPollTimer);
    state.clientPollTimer = null;
  }
}

function startClientPolling() {
  stopClientPolling();
  state.clientPollTimer = setInterval(async () => {
    if (state.clientPollBusy) return;
    state.clientPollBusy = true;
    try {
      const data = await api("/api/client/status");
      renderClient(data);
      if (!data.running) stopClientPolling();
    } catch (e) {
      // ignore transient status poll errors
    } finally {
      state.clientPollBusy = false;
    }
  }, 500);
}

async function clientReadOnce() {
  setMsg("cli-msg", "Reading...", "");
  try {
    const data = await api("/api/client/read", { method: "POST", body: collectClientCfg() });
    renderClient(data);
    setMsg("cli-msg", data.result && data.result.ok ? "" : (data.result ? data.result.error : ""), data.result && data.result.ok ? "" : "err");
  } catch (e) {
    setMsg("cli-msg", e.message, "err");
  }
}

async function clientStart() {
  try {
    const data = await api("/api/client/start", { method: "POST", body: collectClientCfg() });
    renderClient(data);
    startClientPolling();
    setMsg("cli-msg", "Polling started", "ok");
  } catch (e) {
    setMsg("cli-msg", e.message, "err");
  }
}

async function clientStop() {
  try {
    const data = await api("/api/client/stop", { method: "POST" });
    renderClient(data);
    stopClientPolling();
    setMsg("cli-msg", "Polling stopped", "");
  } catch (e) {
    setMsg("cli-msg", e.message, "err");
  }
}

async function clientWrite() {
  const fc = Number($("cli-wfc").value);
  const address = Number($("cli-waddr").value);
  const raw = $("cli-wvalues").value.trim();
  if (!raw) { setMsg("cli-wmsg", "Enter at least one value", "err"); return; }
  const parts = raw.split(",").map((s) => s.trim()).filter((s) => s.length);
  let values;
  if (fc === 5 || fc === 15) {
    values = [];
    for (const p of parts) {
      const l = p.toLowerCase();
      if (l === "1" || l === "true" || l === "on") values.push(true);
      else if (l === "0" || l === "false" || l === "off") values.push(false);
      else { setMsg("cli-wmsg", `Invalid coil value "${p}" (use 0/1)`, "err"); return; }
    }
  } else {
    values = [];
    for (const p of parts) {
      let v;
      if (/^[+-]?0x[0-9a-f]+$/i.test(p)) v = parseInt(p, 16);
      else if (/^[+-]?\d+$/.test(p)) v = parseInt(p, 10);
      else { setMsg("cli-wmsg", `Invalid register value "${p}"`, "err"); return; }
      if (v < 0 || v > 65535) { setMsg("cli-wmsg", `Register value out of range: ${p}`, "err"); return; }
      values.push(v);
    }
  }
  if ((fc === 5 || fc === 6) && values.length !== 1) { setMsg("cli-wmsg", `FC${fc} needs exactly one value`, "err"); return; }
  if (fc === 16 && values.length > 123) { setMsg("cli-wmsg", "FC16 allows at most 123 registers", "err"); return; }
  if (fc === 15 && values.length > 1968) { setMsg("cli-wmsg", "FC15 allows at most 1968 coils", "err"); return; }

  setMsg("cli-wmsg", "Writing...", "");
  try {
    const body = {
      fc,
      address,
      values,
      host: $("cli-host").value.trim(),
      port: Number($("cli-port").value),
      unit: Number($("cli-unit").value),
      timeout: Number($("cli-timeout").value),
    };
    const res = await api("/api/client/write", { method: "POST", body });
    setMsg("cli-wmsg", `${res.message || "OK"} (${res.elapsed_ms} ms)`, "ok");
  } catch (e) {
    setMsg("cli-wmsg", e.message, "err");
  }
}

// ================================================================== INIT
function bindEvents() {
  $("srv-start").addEventListener("click", startServer);
  $("srv-stop").addEventListener("click", stopServer);
  $("srv-load").addEventListener("click", loadServerValues);
  $("srv-write").addEventListener("click", writeServerChanges);
  $("srv-clear").addEventListener("click", clearServer);
  $("srv-tabs").addEventListener("click", (ev) => {
    const btn = ev.target.closest(".tab");
    if (!btn) return;
    selectServerTab(btn.dataset.type);
    loadServerValues();
  });

  $("cli-read").addEventListener("click", clientReadOnce);
  $("cli-start").addEventListener("click", clientStart);
  $("cli-stop").addEventListener("click", clientStop);
  $("cli-write").addEventListener("click", clientWrite);
  $("cli-fc").addEventListener("change", () => {
    const fc = Number($("cli-fc").value);
    $("cli-count").max = fc === 3 || fc === 4 ? "125" : "2000";
  });
}

async function init() {
  bindEvents();

  const st = await refreshServerStatus();
  fillServerForm(st);
  if (st && st.running) loadServerValues();

  try {
    const cst = await api("/api/client/status");
    fillClientForm(cst.config);
    $("cli-fc").dispatchEvent(new Event("change"));
    renderClient(cst);
    if (cst.running) startClientPolling();
  } catch (e) {
    setGlobalMsg(e.message, "err");
  }
}

document.addEventListener("DOMContentLoaded", init);
