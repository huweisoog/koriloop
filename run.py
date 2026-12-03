"""KoriLoop local & LAN server launcher."""

from __future__ import annotations

import argparse
import os
import socket
import threading
import webbrowser

import uvicorn
from dotenv import load_dotenv


def detect_lan_ip() -> str:
    """Detect primary local IPv4 address without sending network packets."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        return ip or "127.0.0.1"
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run KoriLoop Korean speaking coach server.")
    parser.add_argument(
        "--lan",
        action="store_true",
        help="Bind to 0.0.0.0 and print LAN URL for mobile access.",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Host interface to bind (overrides HOST in .env unless --lan is set).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port to listen on (overrides PORT in .env, default 8765).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the browser on startup.",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable Uvicorn auto-reload for development.",
    )
    return parser.parse_args()


def main() -> None:
    load_dotenv()
    args = parse_args()

    env_host = os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1"
    env_port_raw = os.getenv("PORT", "8765").strip() or "8765"
    try:
        env_port = int(env_port_raw)
    except ValueError:
        env_port = 8765

    host = "0.0.0.0" if args.lan else (args.host or env_host)
    port = args.port if args.port is not None else env_port

    local_url = f"http://127.0.0.1:{port}"
    print(f"KoriLoop starting on {local_url}")

    if args.lan or host == "0.0.0.0":
        lan_ip = detect_lan_ip()
        lan_url = f"http://{lan_ip}:{port}"
        print(f"LAN access URL: {lan_url}")
        print(
            "Note: Mobile browser microphone capture over plain HTTP LAN requires "
            "an HTTPS reverse proxy, Chrome's insecure-origin flag, or using "
            "Web Speech / manual text fallback."
        )

    if not args.no_browser:
        browser_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        timer = threading.Timer(1.0, webbrowser.open, args=[f"http://{browser_host}:{port}"])
        timer.daemon = True
        timer.start()

    uvicorn.run("backend.app:app", host=host, port=port, reload=args.reload)


if __name__ == "__main__":
    main()
