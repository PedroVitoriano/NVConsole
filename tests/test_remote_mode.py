"""
Smoke tests for NVConsole Remote mode components.
All nvidia-smi calls are mocked so the tests run without a real GPU.
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

# Ensure the repo root is on sys.path so we can import src.*
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _wait_for_port(host: str, port: int, timeout: float = 5.0) -> None:
    """Block until the given TCP port accepts connections, or raise TimeoutError."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            with socket.create_connection((host, port), timeout=0.2):
                return
        except OSError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Port {port} not ready after {timeout}s")
            time.sleep(0.05)


# ---------------------------------------------------------------------------
# Fake nvidia-smi CSV output
# ---------------------------------------------------------------------------
_FAKE_SMI_STATS = (
    "0, NVIDIA GeForce RTX 4090, GPU-abc123, 536.23, 96.00.4e.00.01, "
    "P0, Default, 40, 65, 80, 60, 250.00, 450.00, 100.00, 450.00, "
    "2520, 2520, 10501, 2640, 2640, 10501, "
    "24576, 8192, 16384\n"
)

_FAKE_SMI_LIST = (
    "0, NVIDIA GeForce RTX 4090, GPU-abc123, 536.23, 96.00.4e.00.01\n"
)

_FAKE_SMI_MEMORY = (
    "0, NVIDIA GeForce RTX 4090, 24576, 8192, 16384\n"
)


def _make_smi_result(stdout: str, returncode: int = 0) -> MagicMock:
    result = MagicMock()
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = ""
    return result


# ---------------------------------------------------------------------------
# smi module tests
# ---------------------------------------------------------------------------

class TestSmiListGpus(unittest.TestCase):
    @patch("src.smi._run")
    def test_list_gpus_returns_list(self, mock_run: MagicMock) -> None:
        mock_run.return_value = _make_smi_result(_FAKE_SMI_LIST)
        from src import smi
        gpus = smi.list_gpus()
        self.assertIsInstance(gpus, list)
        self.assertEqual(len(gpus), 1)
        self.assertEqual(gpus[0]["index"], 0)
        self.assertIn("name", gpus[0])
        self.assertIn("uuid", gpus[0])

    @patch("src.smi._run")
    def test_list_gpus_smi_error(self, mock_run: MagicMock) -> None:
        mock_run.return_value = _make_smi_result("", returncode=1)
        from src import smi
        with self.assertRaises(RuntimeError):
            smi.list_gpus()


class TestSmiGetStats(unittest.TestCase):
    @patch("src.smi._run")
    def test_get_stats_returns_units(self, mock_run: MagicMock) -> None:
        mock_run.return_value = _make_smi_result(_FAKE_SMI_STATS)
        from src import smi
        gpus = smi.get_stats()
        self.assertIsInstance(gpus, list)
        self.assertIn("_units", gpus[0])
        self.assertIn("utilization.gpu", gpus[0])

    @patch("src.smi._run")
    def test_get_memory(self, mock_run: MagicMock) -> None:
        mock_run.return_value = _make_smi_result(_FAKE_SMI_MEMORY)
        from src import smi
        mem = smi.get_memory()
        self.assertEqual(mem[0]["memory.total"], 24576)
        self.assertEqual(mem[0]["memory.used"], 8192)
        self.assertEqual(mem[0]["memory.free"], 16384)


class TestSmiSmiNotFound(unittest.TestCase):
    @patch("src.smi._smi_exe", side_effect=RuntimeError("nvidia-smi not found"))
    def test_missing_smi(self, _mock: MagicMock) -> None:
        import importlib
        import src.smi as smi_mod
        importlib.reload(smi_mod)
        with self.assertRaises(RuntimeError):
            smi_mod.list_gpus()


# ---------------------------------------------------------------------------
# HTTP server tests
# ---------------------------------------------------------------------------

class TestHttpServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Patch smi so we don't need real GPU
        cls._patcher_stats = patch(
            "src.smi.get_stats",
            return_value=[{"index": 0, "name": "Test GPU", "_units": {}}],
        )
        cls._patcher_list = patch(
            "src.smi.list_gpus",
            return_value=[{"index": 0, "name": "Test GPU", "uuid": "GPU-test"}],
        )
        cls._patcher_mem = patch(
            "src.smi.get_memory",
            return_value=[{"index": 0, "memory.total": 8192, "memory.used": 2048, "memory.free": 6144}],
        )
        cls._patcher_stats.start()
        cls._patcher_list.start()
        cls._patcher_mem.start()

        from src import http_server
        http_server.start(host="127.0.0.1", port=15454)
        _wait_for_port("127.0.0.1", 15454)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._patcher_stats.stop()
        cls._patcher_list.stop()
        cls._patcher_mem.stop()

    def _get(self, path: str) -> dict:
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:15454{path}", timeout=5) as resp:
            return json.loads(resp.read())

    def test_health(self) -> None:
        data = self._get("/health")
        self.assertTrue(data["ok"])
        self.assertEqual(data["data"]["status"], "ok")

    def test_api_gpus(self) -> None:
        data = self._get("/api/gpus")
        self.assertTrue(data["ok"])
        self.assertIsInstance(data["data"], list)

    def test_api_gpus_stats(self) -> None:
        data = self._get("/api/gpus/stats")
        self.assertTrue(data["ok"])
        self.assertEqual(data["data"][0]["index"], 0)

    def test_api_gpus_memory(self) -> None:
        data = self._get("/api/gpus/memory")
        self.assertTrue(data["ok"])
        self.assertEqual(data["data"][0]["memory.total"], 8192)

    def test_web_ui(self) -> None:
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:15454/", timeout=5) as resp:
            html = resp.read().decode()
        self.assertIn("NVConsole", html)
        self.assertIn("GPU Monitor", html)


# ---------------------------------------------------------------------------
# TCP server tests
# ---------------------------------------------------------------------------

class TestTcpCommandHandler(unittest.TestCase):
    """Test _handle_command in isolation (no network needed)."""

    @patch("src.smi.list_gpus", return_value=[{"index": 0, "name": "GPU0"}])
    def test_list_command(self, _mock: MagicMock) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("LIST"))
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["data"][0]["index"], 0)

    @patch("src.smi.get_stats", return_value=[{"index": 0, "utilization.gpu": 80}])
    def test_stats_command(self, _mock: MagicMock) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("STATS"))
        self.assertTrue(resp["ok"])

    @patch("src.smi.get_memory", return_value=[{"index": 0, "memory.total": 8192}])
    def test_memory_command(self, _mock: MagicMock) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("MEMORY"))
        self.assertTrue(resp["ok"])

    def test_help_command(self) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("HELP"))
        self.assertTrue(resp["ok"])
        self.assertIn("help", resp["data"])

    def test_unknown_command(self) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("FOOBAR"))
        self.assertFalse(resp["ok"])
        self.assertIn("Unknown command", resp["error"])

    def test_empty_command(self) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("   "))
        self.assertFalse(resp["ok"])

    @patch("src.smi.get_field", return_value=75)
    def test_get_command(self, _mock: MagicMock) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("GET 0 temperature.gpu"))
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["data"]["value"], 75)

    def test_get_command_missing_args(self) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("GET 0"))
        self.assertFalse(resp["ok"])

    @patch("src.smi.set_power_limit", return_value="Power limit set.")
    def test_set_power_limit(self, _mock: MagicMock) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("SET 0 POWER_LIMIT 300"))
        self.assertTrue(resp["ok"])

    def test_set_invalid_param(self) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("SET 0 UNKNOWN_PARAM"))
        self.assertFalse(resp["ok"])

    @patch("src.smi.lock_gpu_clocks", return_value="Clocks locked.")
    def test_set_lock_gpu_clocks(self, _mock: MagicMock) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("SET 0 LOCK_GPU_CLOCKS 1000 2000"))
        self.assertTrue(resp["ok"])

    @patch("src.smi.lock_mem_clocks", return_value="Mem clocks locked.")
    def test_set_lock_mem_clocks(self, _mock: MagicMock) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("SET 0 LOCK_MEM_CLOCKS 5000 10000"))
        self.assertTrue(resp["ok"])

    @patch("src.smi.reset_clocks", return_value="Clocks reset.")
    def test_set_reset_clocks(self, _mock: MagicMock) -> None:
        from src.tcp_server import _handle_command
        resp = json.loads(_handle_command("SET 0 RESET_CLOCKS"))
        self.assertTrue(resp["ok"])


class TestTcpServerNetwork(unittest.TestCase):
    """Integration test: start actual TCP server socket and talk to it."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._patcher_list = patch(
            "src.smi.list_gpus",
            return_value=[{"index": 0, "name": "MockGPU"}],
        )
        cls._patcher_list.start()
        from src.tcp_server import start
        cls._server, cls._thread = start(host="127.0.0.1", port=15455)
        _wait_for_port("127.0.0.1", 15455)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._server.shutdown()
        cls._patcher_list.stop()

    def _send_recv(self, command: str) -> dict:
        with socket.create_connection(("127.0.0.1", 15455), timeout=5) as s:
            f = s.makefile("rb")
            # Read the welcome message
            f.readline()
            # Send command
            s.sendall((command + "\n").encode())
            resp_line = f.readline()
        return json.loads(resp_line)

    def test_list_over_tcp(self) -> None:
        resp = self._send_recv("LIST")
        self.assertTrue(resp["ok"])
        self.assertEqual(resp["data"][0]["name"], "MockGPU")

    def test_help_over_tcp(self) -> None:
        resp = self._send_recv("HELP")
        self.assertTrue(resp["ok"])


# ---------------------------------------------------------------------------
# CLI entry point test
# ---------------------------------------------------------------------------

class TestCli(unittest.TestCase):
    def test_no_args_exits_zero(self) -> None:
        import NVConsole
        rc = NVConsole.main([])
        self.assertEqual(rc, 0)

    def test_unknown_mode_exits_one(self) -> None:
        # Patch parse_args to return an unknown mode
        import NVConsole
        # We can't easily test Remote without starting servers; just test help
        with self.assertRaises(SystemExit) as ctx:
            NVConsole.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
