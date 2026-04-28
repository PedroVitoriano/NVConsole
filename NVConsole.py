#!/usr/bin/env python3
"""
NVConsole – NVIDIA GPU Console Application

Usage:
  python NVConsole.py Remote [OPTIONS]

Options (Remote mode):
  --http-host HOST   HTTP server bind address  (default: 0.0.0.0)
  --http-port PORT   HTTP server port          (default: 5454)
  --tcp-host  HOST   TCP  server bind address  (default: 0.0.0.0)
  --tcp-port  PORT   TCP  server port          (default: 5455)
  --log-level LEVEL  Logging level (DEBUG/INFO/WARNING/ERROR, default: INFO)
  -h, --help         Show this help message and exit

Examples:
  python NVConsole.py Remote
  python NVConsole.py Remote --http-port 8080 --tcp-port 8081
  python NVConsole.py Remote --http-host 127.0.0.1 --tcp-host 127.0.0.1
"""

from __future__ import annotations

import argparse
import logging
import sys


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="NVConsole",
        description="NVIDIA GPU Console – Remote mode",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = parser.add_subparsers(dest="mode", metavar="MODE")

    remote = sub.add_parser(
        "Remote",
        help="Start remote mode (HTTP web UI + raw TCP command server)",
        aliases=["remote"],
    )
    remote.add_argument("--http-host", default="0.0.0.0", metavar="HOST",
                        help="HTTP server bind address (default: 0.0.0.0)")
    remote.add_argument("--http-port", default=5454, type=int, metavar="PORT",
                        help="HTTP server port (default: 5454)")
    remote.add_argument("--tcp-host", default="0.0.0.0", metavar="HOST",
                        help="TCP server bind address (default: 0.0.0.0)")
    remote.add_argument("--tcp-port", default=5455, type=int, metavar="PORT",
                        help="TCP server port (default: 5455)")
    remote.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        metavar="LEVEL",
        help="Logging level (default: INFO)",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if not args.mode:
        parser.print_help()
        return 0

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    mode = args.mode.lower()

    if mode == "remote":
        from src.remote import run
        run(
            http_host=args.http_host,
            http_port=args.http_port,
            tcp_host=args.tcp_host,
            tcp_port=args.tcp_port,
        )
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
