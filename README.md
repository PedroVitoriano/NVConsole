# NVConsole

A Python Windows-focused console application for monitoring and controlling NVIDIA GPUs via `nvidia-smi`.

---

## Features

- **Remote mode** – starts two servers simultaneously:
  - **HTTP server** (default port `5454`): JSON REST API + live HTML Web UI
  - **Raw TCP command server** (default port `5455`): line-delimited text protocol
- Supports **all GPUs** present in the system
- Query and **set** GPU parameters (power limit, clock locks, resets)
- Auto-refreshing Web UI showing utilisation, temperature, power, clocks, VRAM

---

## Requirements

- Python 3.9+
- NVIDIA driver with `nvidia-smi` on `PATH` (or in `C:\Windows\System32\`)
- Install Python dependencies:

```bash
pip install -r requirements.txt
```

---

## Quick Start

### Start Remote Mode

```bash
python NVConsole.py Remote
```

With custom ports / addresses:

```bash
python NVConsole.py Remote --http-port 8080 --tcp-port 8081 --http-host 0.0.0.0
```

Output:

```
============================================================
  NVConsole – Remote Mode
  HTTP Web UI  →  http://0.0.0.0:5454/
  HTTP API     →  http://0.0.0.0:5454/api/gpus/stats
  TCP Server   →  0.0.0.0:5455
============================================================
  Press Ctrl+C to stop.
```

---

## HTTP API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET`  | `/` or `/ui` | HTML Web UI (auto-refreshes every 3 s) |
| `GET`  | `/health` | Health check – `{"ok": true, "data": {"status": "ok"}}` |
| `GET`  | `/api/gpus` | List all GPUs (index, name, uuid, driver, vbios) |
| `GET`  | `/api/gpus/stats` | Full stats for all GPUs |
| `GET`  | `/api/gpus/memory` | VRAM usage per GPU |
| `POST` | `/api/gpus/<index>/power-limit` | Set power limit in watts |
| `POST` | `/api/gpus/<index>/lock-gpu-clocks` | Lock GPU clocks (MHz) |
| `POST` | `/api/gpus/<index>/lock-mem-clocks` | Lock memory clocks (MHz) |
| `POST` | `/api/gpus/<index>/reset-clocks` | Reset GPU/memory clock locks |

### Examples using `curl`

```bash
# Health check
curl http://localhost:5454/health

# List GPUs
curl http://localhost:5454/api/gpus

# Full stats (utilisation, temp, power, clocks, VRAM, pstate…)
curl http://localhost:5454/api/gpus/stats

# VRAM usage only
curl http://localhost:5454/api/gpus/memory

# Set power limit on GPU 0 to 300 W
curl -X POST http://localhost:5454/api/gpus/0/power-limit \
     -H "Content-Type: application/json" \
     -d '{"watts": 300}'

# Lock GPU core clocks on GPU 0 to 1000–2000 MHz
curl -X POST http://localhost:5454/api/gpus/0/lock-gpu-clocks \
     -H "Content-Type: application/json" \
     -d '{"min": 1000, "max": 2000}'

# Lock memory clocks on GPU 0 to 5000–10000 MHz
curl -X POST http://localhost:5454/api/gpus/0/lock-mem-clocks \
     -H "Content-Type: application/json" \
     -d '{"min": 5000, "max": 10000}'

# Reset clocks on GPU 0
curl -X POST http://localhost:5454/api/gpus/0/reset-clocks
```

---

## TCP Command Protocol

Connect with `telnet`, `nc`, or any TCP client.

```bash
# Using netcat (Linux/macOS)
nc localhost 5455

# Using telnet (Windows)
telnet localhost 5455
```

### Supported Commands

| Command | Description |
|---------|-------------|
| `HELP` | Show help text |
| `LIST` | List all GPUs (index, name, uuid, …) |
| `STATS` | Full stats for all GPUs |
| `MEMORY` | VRAM usage for all GPUs |
| `GET <index> <field>` | Get a single nvidia-smi field for a GPU |
| `SET <index> POWER_LIMIT <watts>` | Set power limit |
| `SET <index> LOCK_GPU_CLOCKS <min> <max>` | Lock GPU clocks (MHz) |
| `SET <index> LOCK_MEM_CLOCKS <min> <max>` | Lock memory clocks (MHz) |
| `SET <index> RESET_CLOCKS` | Reset GPU/memory clock locks |
| `QUIT` / `EXIT` / `BYE` | Close connection |

All responses are a single JSON object per line:

```
{"ok": true, "data": {...}}
{"ok": false, "error": "message"}
```

### TCP Session Example

```
$ nc localhost 5455
{"ok":true,"data":{"message":"NVConsole TCP Server ready. Send HELP for usage."}}
LIST
{"ok":true,"data":[{"index":0,"name":"NVIDIA GeForce RTX 4090","uuid":"GPU-abc123","driver_version":"536.23","vbios_version":"96.00.4e.00.01"}]}
STATS
{"ok":true,"data":[{"index":0,"name":"NVIDIA GeForce RTX 4090","utilization.gpu":45,...}]}
GET 0 temperature.gpu
{"ok":true,"data":{"index":0,"field":"temperature.gpu","value":65}}
SET 0 POWER_LIMIT 300
{"ok":true,"data":{"message":"Power limit set to 300 W for GPU 0."}}
SET 0 LOCK_GPU_CLOCKS 1500 2000
{"ok":true,"data":{"message":"GPU clocks locked."}}
SET 0 RESET_CLOCKS
{"ok":true,"data":{"message":"GPU clocks reset."}}
QUIT
{"ok":true,"data":{"message":"Goodbye"}}
```

---

## GPU Fields Available (via `nvidia-smi`)

| Field | Description |
|-------|-------------|
| `index` | GPU index (0-based) |
| `name` | GPU model name |
| `uuid` | Unique GPU identifier |
| `driver_version` | Installed driver version |
| `vbios_version` | VBIOS version |
| `pstate` | Performance state (P0 = max) |
| `compute_mode` | Compute mode |
| `fan.speed` | Fan speed (%) |
| `temperature.gpu` | GPU temperature (°C) |
| `utilization.gpu` | GPU core utilisation (%) |
| `utilization.memory` | Memory bandwidth utilisation (%) |
| `power.draw` | Current power draw (W) |
| `power.limit` | Current power limit (W) |
| `power.min_limit` | Minimum power limit (W) |
| `power.max_limit` | Maximum power limit (W) |
| `clocks.current.graphics` | Current graphics clock (MHz) |
| `clocks.current.sm` | Current SM clock (MHz) |
| `clocks.current.memory` | Current memory clock (MHz) |
| `clocks.max.graphics` | Maximum graphics clock (MHz) |
| `clocks.max.sm` | Maximum SM clock (MHz) |
| `clocks.max.memory` | Maximum memory clock (MHz) |
| `memory.total` | Total VRAM (MiB) |
| `memory.used` | Used VRAM (MiB) |
| `memory.free` | Free VRAM (MiB) |

---

## Running Tests

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests/ -v
```

---

## CLI Reference

```
python NVConsole.py Remote [OPTIONS]

Options:
  --http-host HOST   HTTP bind address  (default: 0.0.0.0)
  --http-port PORT   HTTP port          (default: 5454)
  --tcp-host  HOST   TCP bind address   (default: 0.0.0.0)
  --tcp-port  PORT   TCP port           (default: 5455)
  --log-level LEVEL  DEBUG/INFO/WARNING/ERROR (default: INFO)
  -h, --help         Show this message and exit
```

---

## Notes

- Requires **administrator / elevated privileges** on Windows to set power limits and clock locks (`nvidia-smi` requires admin for control operations).
- If `nvidia-smi` is not found, the API returns a clear JSON error (`"ok": false`).
- The HTTP server uses Flask; the TCP server uses the Python standard library only.
