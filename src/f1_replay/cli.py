"""Startbefehl ``f1-replay``."""

from __future__ import annotations

import argparse
import socket
import threading
import webbrowser

import uvicorn

from f1_replay.server import create_app
from f1_replay.sources.openf1 import OpenF1Source


def main() -> None:
    parser = argparse.ArgumentParser(prog="f1-replay", description="Startet die App im Browser.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true", help="Browser nicht öffnen")
    args = parser.parse_args()

    # Vor dem Öffnen des Browsers prüfen, sonst zeigt er eine fremde App.
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", args.port)) == 0:
            parser.error(f"Port {args.port} ist belegt. Nimm einen anderen: --port {args.port + 1}")

    url = f"http://127.0.0.1:{args.port}"
    print(f"F1 Replay läuft auf {url} (Beenden mit Strg+C)")
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, [url]).start()
    uvicorn.run(create_app(OpenF1Source()), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
