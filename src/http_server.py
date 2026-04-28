"""
Flask-based HTTP server for NVConsole Remote mode.

Endpoints:
  GET  /                         → HTML Web UI
  GET  /health                   → {"status": "ok"}
  GET  /api/gpus                 → list all GPUs (name, uuid, driver …)
  GET  /api/gpus/stats           → full stats for all GPUs
  GET  /api/gpus/memory          → VRAM usage for all GPUs
  POST /api/gpus/<index>/power-limit      body: {"watts": <float>}
  POST /api/gpus/<index>/lock-gpu-clocks  body: {"min": <int>, "max": <int>}
  POST /api/gpus/<index>/lock-mem-clocks  body: {"min": <int>, "max": <int>}
  POST /api/gpus/<index>/reset-clocks
"""

from __future__ import annotations

import json
import threading
from typing import Any

from flask import Flask, jsonify, request, Response

from . import smi

app = Flask(__name__)
_log = __import__("logging").getLogger(__name__)
app.config["JSON_SORT_KEYS"] = False

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ok(data: Any = None) -> Response:
    payload: dict[str, Any] = {"ok": True}
    if data is not None:
        payload["data"] = data
    return jsonify(payload)


def _err(message: str, status: int = 400) -> tuple[Response, int]:
    # Return only the plain message string – never a traceback – to the client.
    return jsonify({"ok": False, "error": str(message)}), status


def _smi_error(exc: Exception, status: int = 503) -> tuple[Response, int]:
    """Log the full exception server-side; return only the message to the client."""
    _log.error("nvidia-smi error: %s", exc, exc_info=True)
    return _err(str(exc), status)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/health")
def health() -> Response:
    return _ok({"status": "ok"})


@app.route("/api/gpus")
def api_gpus() -> Response:
    try:
        return _ok(smi.list_gpus())
    except Exception as exc:
        return _smi_error(exc)


@app.route("/api/gpus/stats")
def api_gpus_stats() -> Response:
    try:
        return _ok(smi.get_stats())
    except Exception as exc:
        return _smi_error(exc)


@app.route("/api/gpus/memory")
def api_gpus_memory() -> Response:
    try:
        return _ok(smi.get_memory())
    except Exception as exc:
        return _smi_error(exc)


@app.route("/api/gpus/<int:index>/power-limit", methods=["POST"])
def api_set_power_limit(index: int) -> Response:
    body = request.get_json(silent=True) or {}
    watts = body.get("watts")
    if watts is None:
        return _err("Missing 'watts' in request body")
    try:
        watts = float(watts)
    except (TypeError, ValueError):
        return _err("'watts' must be a number")
    try:
        out = smi.set_power_limit(index, watts)
        return _ok({"message": out})
    except Exception as exc:
        return _smi_error(exc)


@app.route("/api/gpus/<int:index>/lock-gpu-clocks", methods=["POST"])
def api_lock_gpu_clocks(index: int) -> Response:
    body = request.get_json(silent=True) or {}
    min_mhz = body.get("min")
    max_mhz = body.get("max")
    if min_mhz is None or max_mhz is None:
        return _err("Missing 'min' or 'max' in request body")
    try:
        min_mhz, max_mhz = int(min_mhz), int(max_mhz)
    except (TypeError, ValueError):
        return _err("'min' and 'max' must be integers")
    try:
        out = smi.lock_gpu_clocks(index, min_mhz, max_mhz)
        return _ok({"message": out})
    except Exception as exc:
        return _smi_error(exc)


@app.route("/api/gpus/<int:index>/lock-mem-clocks", methods=["POST"])
def api_lock_mem_clocks(index: int) -> Response:
    body = request.get_json(silent=True) or {}
    min_mhz = body.get("min")
    max_mhz = body.get("max")
    if min_mhz is None or max_mhz is None:
        return _err("Missing 'min' or 'max' in request body")
    try:
        min_mhz, max_mhz = int(min_mhz), int(max_mhz)
    except (TypeError, ValueError):
        return _err("'min' and 'max' must be integers")
    try:
        out = smi.lock_mem_clocks(index, min_mhz, max_mhz)
        return _ok({"message": out})
    except Exception as exc:
        return _smi_error(exc)


@app.route("/api/gpus/<int:index>/reset-clocks", methods=["POST"])
def api_reset_clocks(index: int) -> Response:
    try:
        out = smi.reset_clocks(index)
        return _ok({"message": out})
    except Exception as exc:
        return _smi_error(exc)


# ---------------------------------------------------------------------------
# Web UI
# ---------------------------------------------------------------------------

_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>NVConsole – GPU Monitor</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Segoe UI', Arial, sans-serif; background: #0d0d0d; color: #e0e0e0; }
  header { background: #1a1a2e; padding: 16px 24px; display: flex; align-items: center; gap: 12px; border-bottom: 2px solid #76b900; }
  header h1 { font-size: 1.4rem; color: #76b900; letter-spacing: 2px; }
  header .status { margin-left: auto; font-size: 0.8rem; color: #888; }
  header .status span { color: #76b900; }
  main { padding: 24px; }
  .gpu-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 20px; margin-top: 8px; }
  .card { background: #1a1a2e; border: 1px solid #2a2a4e; border-radius: 8px; padding: 18px; position: relative; }
  .card-title { font-size: 1rem; font-weight: 600; color: #76b900; margin-bottom: 12px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .stat-row { display: flex; justify-content: space-between; align-items: center; padding: 4px 0; border-bottom: 1px solid #2a2a4e; }
  .stat-row:last-child { border-bottom: none; }
  .stat-label { color: #aaa; font-size: 0.82rem; }
  .stat-value { font-size: 0.88rem; font-weight: 500; color: #e0e0e0; }
  .bar-wrap { width: 80px; height: 6px; background: #2a2a4e; border-radius: 3px; display: inline-block; vertical-align: middle; margin-right: 6px; }
  .bar { height: 100%; border-radius: 3px; background: #76b900; transition: width 0.4s; }
  .bar.hot { background: #ff6b35; }
  .bar.warm { background: #ffa500; }
  .section-title { font-size: 0.75rem; text-transform: uppercase; letter-spacing: 1px; color: #555; margin: 10px 0 4px; }
  .controls { margin-top: 12px; border-top: 1px solid #2a2a4e; padding-top: 12px; }
  .ctrl-row { display: flex; gap: 6px; align-items: center; margin-bottom: 8px; flex-wrap: wrap; }
  .ctrl-row label { font-size: 0.78rem; color: #aaa; min-width: 110px; }
  .ctrl-row input { flex: 1; min-width: 60px; background: #0d0d0d; border: 1px solid #3a3a5e; color: #e0e0e0; padding: 4px 6px; border-radius: 4px; font-size: 0.82rem; }
  .btn { padding: 5px 12px; border: none; border-radius: 4px; cursor: pointer; font-size: 0.8rem; font-weight: 600; background: #76b900; color: #000; transition: background 0.2s; }
  .btn:hover { background: #8fd900; }
  .btn.danger { background: #c0392b; color: #fff; }
  .btn.danger:hover { background: #e74c3c; }
  .msg { font-size: 0.75rem; color: #76b900; margin-top: 4px; min-height: 1rem; }
  .msg.error { color: #e74c3c; }
  #error-banner { display: none; background: #3a0a0a; border: 1px solid #c0392b; color: #e74c3c; padding: 12px 20px; border-radius: 6px; margin-bottom: 16px; }
  .refresh-info { font-size: 0.75rem; color: #555; margin-bottom: 12px; }
</style>
</head>
<body>
<header>
  <h1>&#9646;&#9646; NVConsole</h1>
  <span style="color:#aaa;font-size:0.85rem;">GPU Remote Monitor</span>
  <div class="status">Last update: <span id="last-update">–</span></div>
</header>
<main>
  <div id="error-banner"></div>
  <p class="refresh-info">Auto-refreshes every 3 seconds. All values from nvidia-smi.</p>
  <div class="gpu-grid" id="gpu-grid">
    <div class="card" style="color:#555;text-align:center;padding:40px;">Loading GPU data…</div>
  </div>
</main>

<script>
const REFRESH_MS = 3000;

function pct(val) {
  const v = parseFloat(val);
  return isNaN(v) ? 0 : Math.min(100, Math.max(0, v));
}

function barColor(val, field) {
  if (field === 'temperature.gpu') {
    if (val >= 85) return 'hot';
    if (val >= 70) return 'warm';
    return '';
  }
  if (val >= 90) return 'hot';
  if (val >= 75) return 'warm';
  return '';
}

function mkBar(val, field) {
  const p = pct(val);
  const cls = barColor(p, field);
  return `<span class="bar-wrap"><span class="bar ${cls}" style="width:${p}%"></span></span>`;
}

function fmtVal(val, unit) {
  if (val === null || val === undefined) return '<span style="color:#555">N/A</span>';
  return `${val}${unit ? ' ' + unit : ''}`;
}

function statRow(label, val, unit, showBar, field) {
  const bar = showBar ? mkBar(val, field) : '';
  return `<div class="stat-row">
    <span class="stat-label">${label}</span>
    <span class="stat-value">${bar}${fmtVal(val, unit)}</span>
  </div>`;
}

function buildCard(gpu) {
  const idx = gpu['index'] ?? '?';
  const name = gpu['name'] ?? 'Unknown GPU';
  const u = gpu['_units'] || {};

  const rows = [
    ['PState', gpu['pstate'], '', false],
    ['Compute Mode', gpu['compute_mode'], '', false],
  ];

  const utilizationSection = `
    <div class="section-title">Utilization</div>
    ${statRow('GPU Core', gpu['utilization.gpu'], '%', true, 'utilization.gpu')}
    ${statRow('Memory BW', gpu['utilization.memory'], '%', true, 'utilization.memory')}
    ${statRow('Fan Speed', gpu['fan.speed'], '%', true, 'fan.speed')}
    ${statRow('Temperature', gpu['temperature.gpu'], '°C', true, 'temperature.gpu')}
  `;

  const powerSection = `
    <div class="section-title">Power</div>
    ${statRow('Draw', gpu['power.draw'], 'W', false)}
    ${statRow('Limit', gpu['power.limit'], 'W', false)}
    ${statRow('Min Limit', gpu['power.min_limit'], 'W', false)}
    ${statRow('Max Limit', gpu['power.max_limit'], 'W', false)}
  `;

  const clocksSection = `
    <div class="section-title">Clocks (MHz)</div>
    ${statRow('Core (SM)', gpu['clocks.current.sm'], 'MHz', false)}
    ${statRow('Graphics', gpu['clocks.current.graphics'], 'MHz', false)}
    ${statRow('Memory', gpu['clocks.current.memory'], 'MHz', false)}
    ${statRow('Max Graphics', gpu['clocks.max.graphics'], 'MHz', false)}
    ${statRow('Max Memory', gpu['clocks.max.memory'], 'MHz', false)}
  `;

  const memTotal = gpu['memory.total'];
  const memUsed  = gpu['memory.used'];
  const memFree  = gpu['memory.free'];
  const memPct   = memTotal ? Math.round(memUsed / memTotal * 100) : 0;
  const memSection = `
    <div class="section-title">VRAM</div>
    <div class="stat-row">
      <span class="stat-label">Used / Total</span>
      <span class="stat-value">${mkBar(memPct, 'vram')}${fmtVal(memUsed, 'MiB')} / ${fmtVal(memTotal, 'MiB')}</span>
    </div>
    ${statRow('Free', memFree, 'MiB', false)}
  `;

  const infoRows = rows.map(([lbl, val, unit, bar]) => statRow(lbl, val, unit, bar)).join('');

  return `
  <div class="card" id="card-${idx}">
    <div class="card-title">GPU ${idx}: ${name}</div>
    <div class="section-title">Info</div>
    ${infoRows}
    ${utilizationSection}
    ${powerSection}
    ${clocksSection}
    ${memSection}
    <div class="controls">
      <div class="section-title">Controls</div>
      <div class="ctrl-row">
        <label>Power Limit (W)</label>
        <input type="number" id="pl-${idx}" placeholder="${gpu['power.limit'] ?? 'watts'}" step="1">
        <button class="btn" onclick="setPowerLimit(${idx})">Set</button>
      </div>
      <div class="ctrl-row">
        <label>Lock GPU Clocks</label>
        <input type="number" id="gc-min-${idx}" placeholder="min MHz" step="1">
        <input type="number" id="gc-max-${idx}" placeholder="max MHz" step="1">
        <button class="btn" onclick="lockGpuClocks(${idx})">Lock</button>
      </div>
      <div class="ctrl-row">
        <label>Lock Mem Clocks</label>
        <input type="number" id="mc-min-${idx}" placeholder="min MHz" step="1">
        <input type="number" id="mc-max-${idx}" placeholder="max MHz" step="1">
        <button class="btn" onclick="lockMemClocks(${idx})">Lock</button>
      </div>
      <div class="ctrl-row">
        <button class="btn danger" onclick="resetClocks(${idx})">Reset Clocks</button>
      </div>
      <div class="msg" id="msg-${idx}"></div>
    </div>
  </div>`;
}

function showMsg(idx, text, isError) {
  const el = document.getElementById('msg-' + idx);
  if (!el) return;
  el.textContent = text;
  el.className = 'msg' + (isError ? ' error' : '');
  setTimeout(() => { if (el.textContent === text) el.textContent = ''; }, 5000);
}

async function apiPost(path, body) {
  const res = await fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body),
  });
  return res.json();
}

async function setPowerLimit(idx) {
  const watts = parseFloat(document.getElementById('pl-' + idx).value);
  if (isNaN(watts)) { showMsg(idx, 'Enter a valid watt value', true); return; }
  const r = await apiPost('/api/gpus/' + idx + '/power-limit', {watts});
  showMsg(idx, r.ok ? (r.data?.message || 'Done') : r.error, !r.ok);
}

async function lockGpuClocks(idx) {
  const min = parseInt(document.getElementById('gc-min-' + idx).value);
  const max = parseInt(document.getElementById('gc-max-' + idx).value);
  if (isNaN(min) || isNaN(max)) { showMsg(idx, 'Enter valid min/max MHz', true); return; }
  const r = await apiPost('/api/gpus/' + idx + '/lock-gpu-clocks', {min, max});
  showMsg(idx, r.ok ? (r.data?.message || 'Locked') : r.error, !r.ok);
}

async function lockMemClocks(idx) {
  const min = parseInt(document.getElementById('mc-min-' + idx).value);
  const max = parseInt(document.getElementById('mc-max-' + idx).value);
  if (isNaN(min) || isNaN(max)) { showMsg(idx, 'Enter valid min/max MHz', true); return; }
  const r = await apiPost('/api/gpus/' + idx + '/lock-mem-clocks', {min, max});
  showMsg(idx, r.ok ? (r.data?.message || 'Locked') : r.error, !r.ok);
}

async function resetClocks(idx) {
  const r = await apiPost('/api/gpus/' + idx + '/reset-clocks', {});
  showMsg(idx, r.ok ? (r.data?.message || 'Reset') : r.error, !r.ok);
}

async function refresh() {
  try {
    const res = await fetch('/api/gpus/stats');
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || 'API error');
    document.getElementById('error-banner').style.display = 'none';
    const grid = document.getElementById('gpu-grid');
    grid.innerHTML = data.data.map(buildCard).join('');
    document.getElementById('last-update').textContent = new Date().toLocaleTimeString();
  } catch (e) {
    const banner = document.getElementById('error-banner');
    banner.textContent = 'Error fetching GPU data: ' + e.message;
    banner.style.display = 'block';
  }
}

refresh();
setInterval(refresh, REFRESH_MS);
</script>
</body>
</html>
"""


@app.route("/")
@app.route("/ui")
def web_ui() -> Response:
    return Response(_HTML, mimetype="text/html")


# ---------------------------------------------------------------------------
# Server launcher (called from remote.py)
# ---------------------------------------------------------------------------

def start(host: str = "0.0.0.0", port: int = 5454) -> threading.Thread:
    """Start the Flask HTTP server in a daemon thread."""
    import logging
    log = logging.getLogger("werkzeug")
    log.setLevel(logging.WARNING)

    thread = threading.Thread(
        target=lambda: app.run(host=host, port=port, threaded=True, use_reloader=False),
        daemon=True,
        name="http-server",
    )
    thread.start()
    return thread
