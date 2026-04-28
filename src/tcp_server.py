"""
Raw TCP command server for NVConsole Remote mode.

Protocol: line-delimited text (UTF-8).  Each response is a JSON object on a
single line followed by \\n.

Supported commands (case-insensitive):
  HELP
  LIST
  STATS
  MEMORY
  GET <gpu_index> <field>
  SET <gpu_index> POWER_LIMIT <watts>
  SET <gpu_index> LOCK_GPU_CLOCKS <min_mhz> <max_mhz>
  SET <gpu_index> LOCK_MEM_CLOCKS <min_mhz> <max_mhz>
  SET <gpu_index> RESET_CLOCKS
  QUIT / EXIT / BYE

Response envelope:
  {"ok": true,  "data": <payload>}
  {"ok": false, "error": "<message>"}
"""

from __future__ import annotations

import json
import logging
import socket
import socketserver
import threading
from typing import Any

from . import smi

logger = logging.getLogger(__name__)

_HELP_TEXT = """\
NVConsole TCP Command Server
Commands:
  HELP                                  – show this help
  LIST                                  – list all GPUs (index, name, uuid)
  STATS                                 – full stats for all GPUs
  MEMORY                                – VRAM usage for all GPUs
  GET <index> <field>                   – get a single field from a GPU
  SET <index> POWER_LIMIT <watts>       – set power limit in watts
  SET <index> LOCK_GPU_CLOCKS <min> <max> – lock GPU clocks (MHz)
  SET <index> LOCK_MEM_CLOCKS <min> <max> – lock memory clocks (MHz)
  SET <index> RESET_CLOCKS              – reset GPU/memory clock locks
  QUIT / EXIT / BYE                     – close connection
"""


def _ok(data: Any = None) -> bytes:
    payload: dict[str, Any] = {"ok": True}
    if data is not None:
        payload["data"] = data
    return (json.dumps(payload, separators=(",", ":")) + "\n").encode()


def _err(message: str) -> bytes:
    return (json.dumps({"ok": False, "error": message}, separators=(",", ":")) + "\n").encode()


def _handle_command(line: str) -> bytes:
    """Parse and execute one command line; return the JSON response bytes."""
    parts = line.strip().split()
    if not parts:
        return _err("Empty command – send HELP for usage")

    cmd = parts[0].upper()

    if cmd == "HELP":
        return _ok({"help": _HELP_TEXT})

    if cmd == "LIST":
        try:
            return _ok(smi.list_gpus())
        except Exception as exc:
            return _err(str(exc))

    if cmd == "STATS":
        try:
            return _ok(smi.get_stats())
        except Exception as exc:
            return _err(str(exc))

    if cmd == "MEMORY":
        try:
            return _ok(smi.get_memory())
        except Exception as exc:
            return _err(str(exc))

    if cmd == "GET":
        if len(parts) < 3:
            return _err("Usage: GET <gpu_index> <field>")
        try:
            idx = int(parts[1])
        except ValueError:
            return _err("gpu_index must be an integer")
        field = parts[2].lower()
        try:
            val = smi.get_field(idx, field)
            return _ok({"index": idx, "field": field, "value": val})
        except Exception as exc:
            return _err(str(exc))

    if cmd == "SET":
        if len(parts) < 3:
            return _err("Usage: SET <gpu_index> <PARAM> [args…]")
        try:
            idx = int(parts[1])
        except ValueError:
            return _err("gpu_index must be an integer")
        param = parts[2].upper()

        if param == "POWER_LIMIT":
            if len(parts) < 4:
                return _err("Usage: SET <index> POWER_LIMIT <watts>")
            try:
                watts = float(parts[3])
            except ValueError:
                return _err("watts must be a number")
            try:
                out = smi.set_power_limit(idx, watts)
                return _ok({"message": out})
            except Exception as exc:
                return _err(str(exc))

        if param == "LOCK_GPU_CLOCKS":
            if len(parts) < 5:
                return _err("Usage: SET <index> LOCK_GPU_CLOCKS <min_mhz> <max_mhz>")
            try:
                min_mhz, max_mhz = int(parts[3]), int(parts[4])
            except ValueError:
                return _err("min_mhz and max_mhz must be integers")
            try:
                out = smi.lock_gpu_clocks(idx, min_mhz, max_mhz)
                return _ok({"message": out})
            except Exception as exc:
                return _err(str(exc))

        if param == "LOCK_MEM_CLOCKS":
            if len(parts) < 5:
                return _err("Usage: SET <index> LOCK_MEM_CLOCKS <min_mhz> <max_mhz>")
            try:
                min_mhz, max_mhz = int(parts[3]), int(parts[4])
            except ValueError:
                return _err("min_mhz and max_mhz must be integers")
            try:
                out = smi.lock_mem_clocks(idx, min_mhz, max_mhz)
                return _ok({"message": out})
            except Exception as exc:
                return _err(str(exc))

        if param == "RESET_CLOCKS":
            try:
                out = smi.reset_clocks(idx)
                return _ok({"message": out})
            except Exception as exc:
                return _err(str(exc))

        return _err(f"Unknown SET parameter: {param}. Valid: POWER_LIMIT, LOCK_GPU_CLOCKS, LOCK_MEM_CLOCKS, RESET_CLOCKS")

    return _err(f"Unknown command: {cmd}. Send HELP for usage.")


class _Handler(socketserver.StreamRequestHandler):
    """Handler for one TCP client connection."""

    def handle(self) -> None:
        addr = self.client_address
        logger.info("TCP client connected: %s:%s", *addr)
        self.wfile.write(_ok({"message": "NVConsole TCP Server ready. Send HELP for usage."}).strip() + b"\n")
        self.wfile.flush()
        try:
            for raw in self.rfile:
                line = raw.decode(errors="replace").rstrip("\r\n")
                if not line:
                    continue
                if line.strip().upper() in ("QUIT", "EXIT", "BYE"):
                    self.wfile.write(_ok({"message": "Goodbye"}).strip() + b"\n")
                    self.wfile.flush()
                    break
                response = _handle_command(line)
                self.wfile.write(response)
                self.wfile.flush()
        except (ConnectionResetError, BrokenPipeError):
            pass
        except Exception as exc:
            logger.exception("Unexpected error in TCP handler: %s", exc)
        finally:
            logger.info("TCP client disconnected: %s:%s", *addr)


class _ReusableTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def start(host: str = "0.0.0.0", port: int = 5455) -> tuple[_ReusableTCPServer, threading.Thread]:
    """Start the TCP server in a daemon thread. Returns (server, thread)."""
    server = _ReusableTCPServer((host, port), _Handler)
    thread = threading.Thread(
        target=server.serve_forever,
        daemon=True,
        name="tcp-server",
    )
    thread.start()
    return server, thread
