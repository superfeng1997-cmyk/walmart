"""Local single-host launcher."""

import argparse
import os
import socket
import threading
import time
import webbrowser
from getpass import getpass
from pathlib import Path

import uvicorn

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Harbor | Walmart US")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--connect",
        type=int,
        action="append",
        default=[],
        metavar="STORE_ID",
        help="Ask for this store's credentials in this terminal for this run only",
    )
    args = parser.parse_args()
    if os.name == "posix":
        os.umask(0o077)
    os.chdir(Path(__file__).resolve().parent)
    url = f"http://127.0.0.1:{args.port}"
    if args.connect:
        import sys

        from harbor import db

        if not sys.stdin.isatty() or not db.database_path().exists():
            parser.error("Run in a private terminal after creating a store.")
        for sid in args.connect:
            with db.connect() as conn:
                store = conn.execute(
                    "SELECT name FROM stores WHERE id=? AND demo=0", (sid,)
                ).fetchone()
                if not store:
                    parser.error(f"Store {sid} unavailable. Choose a non-demo store.")
            print(f"Marketplace US / {sid} / {store[0]}")
            for field in ("CLIENT_ID", "CLIENT_SECRET"):
                credential = getpass(field + " (hidden): ").strip()
                if not credential:
                    parser.error("A value is required.")
                os.environ[f"WM_{sid}_{field}"] = credential
                del credential

    def launch():
        for _ in range(60):
            time.sleep(0.25)
            try:
                with socket.create_connection(("127.0.0.1", args.port), 0.5):
                    webbrowser.open(url)
                    return
            except OSError:
                continue

    if not args.no_browser and not args.connect:
        threading.Thread(target=launch, daemon=True).start()
    print(f"Harbor · {url} · Ctrl+C to stop")
    uvicorn.run(
        "harbor.app:app",
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=False,
    )
