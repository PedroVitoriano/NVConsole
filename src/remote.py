"""
Remote mode orchestrator: starts both the HTTP server and the TCP command
server, then blocks until a keyboard interrupt (Ctrl+C) or SIGTERM.
"""

from __future__ import annotations

import logging
import signal
import sys
import time

logger = logging.getLogger(__name__)


def run(
    http_host: str = "0.0.0.0",
    http_port: int = 5454,
    tcp_host: str = "0.0.0.0",
    tcp_port: int = 5455,
) -> None:
    """
    Start the HTTP and TCP servers and block until interrupted.

    Args:
        http_host: Bind address for the HTTP (Flask) server.
        http_port: Port for the HTTP server (default 5454).
        tcp_host:  Bind address for the raw TCP command server.
        tcp_port:  Port for the TCP command server (default 5455).
    """
    # Lazy imports so the module loads even without Flask installed (for tests)
    from . import http_server, tcp_server

    print(
        f"\n{'='*60}\n"
        f"  NVConsole – Remote Mode\n"
        f"  HTTP Web UI  →  http://{http_host}:{http_port}/\n"
        f"  HTTP API     →  http://{http_host}:{http_port}/api/gpus/stats\n"
        f"  TCP Server   →  {tcp_host}:{tcp_port}\n"
        f"{'='*60}\n"
        f"  Press Ctrl+C to stop.\n"
    )

    # Start HTTP server in background thread
    http_thread = http_server.start(host=http_host, port=http_port)
    logger.info("HTTP server started on %s:%s", http_host, http_port)

    # Start TCP server in background thread
    tcp_srv, tcp_thread = tcp_server.start(host=tcp_host, port=tcp_port)
    logger.info("TCP server started on %s:%s", tcp_host, tcp_port)

    # Register SIGTERM handler (for process managers, Docker, etc.)
    def _shutdown(signum: int, frame: object) -> None:
        # signum and frame are required by the signal handler interface but unused here
        logger.info("Received signal %s, shutting down…", signum)
        _stop(tcp_srv)

    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _shutdown)

    # Block main thread until Ctrl+C
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nShutting down NVConsole Remote mode…")
    finally:
        _stop(tcp_srv)


def _stop(tcp_srv: object) -> None:
    """Gracefully shut down the TCP server."""
    try:
        tcp_srv.shutdown()  # type: ignore[attr-defined]
    except Exception:
        pass
