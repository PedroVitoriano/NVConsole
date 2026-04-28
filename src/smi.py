"""
nvidia-smi wrapper: query and control NVIDIA GPUs on Windows (and Linux).

All public functions raise RuntimeError when nvidia-smi is not found or
returns a non-zero exit code for set operations.
"""

from __future__ import annotations

import csv
import io
import shutil
import subprocess
import sys
from typing import Any

# ---------------------------------------------------------------------------
# Fields fetched for every GPU
# ---------------------------------------------------------------------------
_QUERY_FIELDS: list[str] = [
    "index",
    "name",
    "uuid",
    "driver_version",
    "vbios_version",
    "pstate",
    "compute_mode",
    "fan.speed",
    "temperature.gpu",
    "utilization.gpu",
    "utilization.memory",
    "power.draw",
    "power.limit",
    "power.min_limit",
    "power.max_limit",
    "clocks.current.graphics",
    "clocks.current.sm",
    "clocks.current.memory",
    "clocks.max.graphics",
    "clocks.max.sm",
    "clocks.max.memory",
    "memory.total",
    "memory.used",
    "memory.free",
]

# Human-readable units for each field (for display purposes)
_FIELD_UNITS: dict[str, str] = {
    "fan.speed": "%",
    "temperature.gpu": "°C",
    "utilization.gpu": "%",
    "utilization.memory": "%",
    "power.draw": "W",
    "power.limit": "W",
    "power.min_limit": "W",
    "power.max_limit": "W",
    "clocks.current.graphics": "MHz",
    "clocks.current.sm": "MHz",
    "clocks.current.memory": "MHz",
    "clocks.max.graphics": "MHz",
    "clocks.max.sm": "MHz",
    "clocks.max.memory": "MHz",
    "memory.total": "MiB",
    "memory.used": "MiB",
    "memory.free": "MiB",
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _smi_exe() -> str:
    """Return the nvidia-smi executable path, or raise RuntimeError."""
    exe = shutil.which("nvidia-smi")
    if exe:
        return exe
    # Common Windows installation path
    win_path = r"C:\Windows\System32\nvidia-smi.exe"
    if sys.platform == "win32":
        import os
        if os.path.isfile(win_path):
            return win_path
    raise RuntimeError(
        "nvidia-smi not found. Make sure the NVIDIA driver is installed "
        "and nvidia-smi is on your PATH."
    )


def _run(*args: str) -> subprocess.CompletedProcess:
    """Run nvidia-smi with the given arguments and return the completed process."""
    exe = _smi_exe()
    cmd = [exe, *args]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"nvidia-smi not found: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("nvidia-smi timed out after 30 seconds") from exc
    return result


def _run_query(**kwargs: Any) -> list[dict[str, Any]]:
    """
    Run nvidia-smi --query-gpu with the given field names and return a list
    of dicts (one per GPU), casting numeric values automatically.
    """
    fields = kwargs.get("fields", _QUERY_FIELDS)
    query = ",".join(fields)
    result = _run("--query-gpu=" + query, "--format=csv,noheader,nounits")
    if result.returncode != 0:
        raise RuntimeError(
            f"nvidia-smi query failed (exit {result.returncode}): {result.stderr.strip()}"
        )
    reader = csv.reader(io.StringIO(result.stdout))
    gpus: list[dict[str, Any]] = []
    for row in reader:
        if not row:
            continue
        entry: dict[str, Any] = {}
        for key, raw_val in zip(fields, row):
            val: Any = raw_val.strip()
            # Try to convert to int, then float
            if val in ("[N/A]", "N/A", ""):
                val = None
            else:
                try:
                    val = int(val)
                except ValueError:
                    try:
                        val = float(val)
                    except ValueError:
                        pass  # keep as string
            entry[key] = val
        gpus.append(entry)
    return gpus


# ---------------------------------------------------------------------------
# Public query API
# ---------------------------------------------------------------------------

def list_gpus() -> list[dict[str, Any]]:
    """Return a list of basic GPU identifiers."""
    fields = ["index", "name", "uuid", "driver_version", "vbios_version"]
    return _run_query(fields=fields)


def get_stats() -> list[dict[str, Any]]:
    """Return full stats for all GPUs."""
    gpus = _run_query(fields=_QUERY_FIELDS)
    # Attach human-readable units
    for gpu in gpus:
        units: dict[str, str] = {}
        for field, unit in _FIELD_UNITS.items():
            if field in gpu:
                units[field] = unit
        gpu["_units"] = units
    return gpus


def get_memory() -> list[dict[str, Any]]:
    """Return memory info for all GPUs."""
    fields = ["index", "name", "memory.total", "memory.used", "memory.free"]
    return _run_query(fields=fields)


def get_field(gpu_index: int, field: str) -> Any:
    """Return a single field value for a specific GPU."""
    safe_fields = ["index", field] if field != "index" else ["index"]
    gpus = _run_query(fields=safe_fields)
    for gpu in gpus:
        if gpu.get("index") == gpu_index:
            return gpu.get(field)
    raise ValueError(f"GPU index {gpu_index} not found")


# ---------------------------------------------------------------------------
# Public control (set) API
# ---------------------------------------------------------------------------

def set_power_limit(gpu_index: int, watts: float) -> str:
    """Set the power limit for a GPU. Returns nvidia-smi stdout."""
    result = _run("-i", str(gpu_index), "-pl", str(watts))
    if result.returncode != 0:
        raise RuntimeError(
            f"Failed to set power limit (exit {result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def lock_gpu_clocks(gpu_index: int, min_mhz: int, max_mhz: int) -> str:
    """Lock GPU clocks to a [min, max] MHz range. Returns nvidia-smi stdout."""
    result = _run(
        "-i", str(gpu_index),
        f"--lock-gpu-clocks={min_mhz},{max_mhz}",
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Failed to lock GPU clocks (exit {result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def lock_mem_clocks(gpu_index: int, min_mhz: int, max_mhz: int) -> str:
    """Lock memory clocks to a [min, max] MHz range. Returns nvidia-smi stdout."""
    result = _run(
        "-i", str(gpu_index),
        f"--lock-memory-clocks={min_mhz},{max_mhz}",
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Failed to lock memory clocks (exit {result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def reset_clocks(gpu_index: int) -> str:
    """Reset GPU and memory clock locks. Returns nvidia-smi stdout."""
    result = _run("-i", str(gpu_index), "--reset-gpu-clocks")
    if result.returncode != 0:
        # Fallback: try reset-app-clocks
        result2 = _run("-i", str(gpu_index), "--reset-app-clocks")
        if result2.returncode != 0:
            raise RuntimeError(
                f"Failed to reset clocks (exit {result.returncode}): "
                f"{result.stderr.strip() or result.stdout.strip()}"
            )
        return result2.stdout.strip()
    return result.stdout.strip()
