"""Local single-host launcher."""

import argparse
import os
import sys
import threading
import webbrowser
from getpass import getpass
from http.client import HTTPConnection, HTTPException

import uvicorn

from harbor import desktop

HOST = "127.0.0.1"


def options(argv):
    parser = argparse.ArgumentParser(description="Harbor | Walmart US")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    shortcuts = parser.add_mutually_exclusive_group()
    shortcuts.add_argument("--no-shortcut", action="store_true", help="Skip desktop setup")
    shortcuts.add_argument(
        "--create-shortcut", action="store_true", help="Create or repair the shortcut and exit"
    )
    parser.add_argument(
        "--connect",
        type=int,
        action="append",
        default=[],
        metavar="STORE_ID",
        help="Ask for this store's credentials in this terminal for this run only",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.create_shortcut and args.connect:
        parser.error("--create-shortcut cannot be combined with --connect")
    return parser, args


def connect_stores(parser, store_ids):
    from harbor import db

    if not sys.stdin.isatty() or not db.database_path().exists():
        parser.error("Run in a private terminal after creating a store.")
    for sid in store_ids:
        with db.connect() as conn:
            store = conn.execute("SELECT name FROM stores WHERE id=? AND demo=0", (sid,)).fetchone()
            if not store:
                parser.error(f"Store {sid} unavailable. Choose a non-demo store.")
        print(f"Marketplace US / {sid} / {store[0]}")
        for field in ("CLIENT_ID", "CLIENT_SECRET"):
            credential = getpass(field + " (hidden): ").strip()
            if not credential:
                parser.error("A value is required.")
            os.environ[f"WM_{sid}_{field}"] = credential
            del credential


def running(port):
    """Never open a browser against an unrelated service on the requested port."""
    connection = HTTPConnection(HOST, port, timeout=2)
    try:
        connection.connect()
        connection.request("HEAD", "/")
        response = connection.getresponse()
        if (
            response.status == 204
            and response.getheader("X-Harbor-Instance") == desktop.instance_id()
        ):
            return True
    except ConnectionRefusedError:
        return False
    except (HTTPException, OSError):
        pass
    finally:
        connection.close()
    raise OSError(f"端口 {port} 已占用。请检查正在运行的程序，或用 --port 指定其他端口。")


def open_workbench(args, url):
    if not args.no_shortcut and "HARBOR_DATA" not in os.environ:
        desktop.install(args.port)
    try:
        if webbrowser.open(url):
            return
    except (webbrowser.Error, OSError):
        pass
    print(f"请在浏览器打开 {url}", flush=True)


def main(argv=None):
    parser, args = options(argv)
    if args.create_shortcut:
        return 0 if desktop.install(args.port, force=True) else 1

    url = f"http://{HOST}:{args.port}"
    interactive = not args.no_browser and not args.connect
    if interactive:
        try:
            if running(args.port):
                print(f"Harbor 已在运行 · {url}", flush=True)
                open_workbench(args, url)
                return 0
        except OSError as exc:
            print(exc, file=sys.stderr)
            return 1
    if args.connect:
        connect_stores(parser, args.connect)

    class LocalServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started:
                print(f"Harbor · {url} · Ctrl+C to stop", flush=True)
                if interactive:
                    threading.Thread(target=open_workbench, args=(args, url), daemon=True).start()

    config = uvicorn.Config(
        "harbor.app:app",
        host=HOST,
        port=args.port,
        access_log=False,
        proxy_headers=False,
    )
    server = LocalServer(config)
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    return 0 if server.started else 1


if __name__ == "__main__":
    if os.name == "posix":
        os.umask(0o077)
    os.chdir(desktop.ROOT)
    sys.exit(main())
