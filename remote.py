# -*- coding: utf-8 -*-
"""Revit Remote launcher.

Serves the phone app and its API on the workstation that runs Revit:

    uv run remote.py                      # LAN access on port 8787
    uv run remote.py --host 127.0.0.1     # workstation only (use with a tunnel)
    uv run remote.py --demo               # fake Revit, for trying the UI

Then open the printed pairing URL on the phone, or scan the QR code at
http://localhost:8787/pair on the workstation.
"""

import argparse
import os
import socket
import sys
from typing import List

# The pairing token must never be guessable; it is created on first run and
# persisted under ~/.revit_remote/token (override with REVIT_REMOTE_TOKEN).
from revit_remote.auth import load_or_create_token, token_path


def lan_addresses() -> List[str]:
    """Best-effort list of this machine's LAN IPv4 addresses."""
    addresses: List[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127.") and ip not in addresses:
                addresses.append(ip)
    except socket.gaierror:
        pass
    # Route trick: the address used to reach the outside world (Tailscale,
    # Wi-Fi, Ethernet) without sending any packets.
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("10.255.255.255", 1))
        ip = probe.getsockname()[0]
        probe.close()
        if ip and not ip.startswith("127.") and ip not in addresses:
            addresses.insert(0, ip)
    except OSError:
        pass
    return addresses


def _port_is_free(host: str, port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def print_banner(host: str, port: int, token: str, urls: List[str], demo: bool) -> None:
    print("=" * 64)
    print("  Spatial BIM Remote" + ("  (DEMO MODE - fake Revit data)" if demo else ""))
    print("=" * 64)
    print("  Pairing token: {}".format(token))
    print("  Token file:    {}".format(token_path()))
    print()
    print("  Open on your phone (same Wi-Fi, VPN or Tailscale network):")
    for url in urls:
        print("    {}/?token={}".format(url, token))
    print()
    print("  Scan a QR code instead: http://127.0.0.1:{}/pair".format(port))
    try:
        import segno

        if urls:
            print()
            segno.make("{}/?token={}".format(urls[0], token), error="m").terminal(compact=True)
    except ImportError:
        pass
    print("=" * 64)
    sys.stdout.flush()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Serve the Revit Remote phone app.")
    parser.add_argument("--host", default=os.environ.get("REVIT_REMOTE_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("REVIT_REMOTE_PORT", "8787")))
    parser.add_argument("--token", default=None, help="Use this pairing token instead of the stored one.")
    parser.add_argument("--demo", action="store_true", help="Run against a built-in fake Revit (no Revit needed).")
    parser.add_argument("--demo-elements", type=int, default=None, metavar="N",
                        help="With --demo: pad the fake model out to N elements (stress testing).")
    parser.add_argument("--public-url", action="append", default=[],
                        help="Extra URL the phone can use (e.g. a Tailscale or tunnel address). Repeatable.")
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args(argv)

    token = load_or_create_token(explicit=args.token)
    if len(token) < 12:
        print("WARNING: the pairing token is short ({} characters). Anyone who can reach this port can guess it; "
              "use a longer --token or let the app generate one.".format(len(token)), flush=True)
    if not _port_is_free(args.host, args.port):
        print("ERROR: port {} on {} is already in use. Is another copy of Spatial BIM Remote running? "
              "Stop it, or start this one with --port <other>.".format(args.port, args.host), flush=True)
        return 2

    if args.demo_elements is not None:
        if args.demo_elements < 1:
            parser.error("--demo-elements must be a positive number")
        if not args.demo:
            parser.error("--demo-elements only makes sense together with --demo")

    import uvicorn

    demo_server = None
    if args.demo:
        if args.demo_elements:
            os.environ["REVIT_REMOTE_DEMO_ELEMENTS"] = str(args.demo_elements)
        from revit_remote.demo import start_demo_revit

        demo_port = start_demo_revit()
        os.environ["REVIT_PORT"] = str(demo_port)
        os.environ["REVIT_HOST"] = "127.0.0.1"
        demo_server = demo_port

    # Import after REVIT_PORT is set so main.py pins to the demo instance.
    from revit_remote.app import create_app

    urls = list(args.public_url)
    if args.host in ("0.0.0.0", "::", ""):
        urls.extend("http://{}:{}".format(ip, args.port) for ip in lan_addresses())
    else:
        urls.append("http://{}:{}".format(args.host, args.port))
    urls = list(dict.fromkeys(urls))  # de-duplicate, keep order

    assistant = None
    if demo_server is not None:
        import main
        from revit_remote.demo import DemoAssistant

        assistant = DemoAssistant(main.mcp)

    app = create_app(token=token, pairing_urls=urls, assistant=assistant)
    print_banner(args.host, args.port, token, urls, demo=demo_server is not None)
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


if __name__ == "__main__":
    sys.exit(main())
