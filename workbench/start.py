"""Local single-host launcher."""

import argparse
import errno
import os
import socket
import sys
import threading
import time
import webbrowser
from getpass import getpass
from http.client import HTTPConnection, HTTPException

from harbor import desktop
from harbor.instance import launch_lock

HOST = "127.0.0.1"


def options(argv):
    parser = argparse.ArgumentParser(description="Harbor | Walmart US")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--background", action="store_true", help="Show startup errors on the desktop"
    )
    mode.add_argument("--foreground", action="store_true", help="Keep the launch terminal open")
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
    if args.background and (args.connect or args.no_browser or args.create_shortcut):
        parser.error("--background requires normal desktop startup")
    return parser, args


def connect_stores(parser, store_ids):
    from harbor import db

    if not sys.stdin or not sys.stdin.isatty() or not db.database_path().exists():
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


class LaunchError(Exception):
    """User-facing message with no paths, environment variables or credentials."""


def running(port):
    """Never open a browser against an unrelated service on the requested port."""
    connection = HTTPConnection(HOST, port, timeout=0.6)
    try:
        connection.connect()
        connection.request("HEAD", "/")
        response = connection.getresponse()
        identity = response.getheader("X-Harbor-Instance")
        if response.status == 204 and identity:
            if identity == desktop.instance_id():
                return True
            if not response.getheader("X-Harbor-Launcher"):
                # Older releases took no data lock, so they may be writing to our database.
                raise LaunchError(
                    "检测到另一份旧版 Harbor。请在旧版窗口按 Ctrl+C 退出后再打开新版。"
                )
    except (HTTPException, OSError):
        pass
    finally:
        connection.close()
    return False


def notify(args, message):
    if args.background:
        desktop.alert(message)
    else:
        print(message, file=sys.stderr, flush=True)


def open_workbench(args, url):
    if not args.no_shortcut and "HARBOR_DATA" not in os.environ:
        desktop.install(args.port, background=args.background)
    try:
        if webbrowser.open(url):
            return
    except (webbrowser.Error, OSError):
        pass
    notify(args, f"工作台已启动，请在浏览器打开 {url}")


def reuse(args, port):
    url = f"http://{HOST}:{port}"
    print(f"Harbor 已在运行 · {url}", flush=True)
    open_workbench(args, url)
    return 0


def launch(parser, args):
    interactive = not args.no_browser and not args.connect
    with launch_lock() as lock:
        deadline = time.monotonic() + 10
        while not lock.acquire():
            port = lock.port()
            if interactive and port and running(port):
                return reuse(args, port)
            if not interactive or time.monotonic() >= deadline:
                raise LaunchError("此数据目录已有工作台在使用。请先退出原工作台，再重新打开。")
            time.sleep(0.15)

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((HOST, args.port))
            except OSError as exc:
                if exc.errno not in {errno.EADDRINUSE, errno.EACCES}:
                    raise
                if not interactive:
                    raise LaunchError(
                        f"端口 {args.port} 不可用，请用 --port 指定其他端口。"
                    ) from None
                if running(args.port):
                    return reuse(args, args.port)
                # Keep the alternate socket reserved until Uvicorn takes it over.
                sock.bind((HOST, 0))

            if args.connect:
                connect_stores(parser, args.connect)
            return serve(args, sock, lock, interactive)


def serve(args, sock, lock, interactive):
    import uvicorn

    from harbor.app import app

    port = sock.getsockname()[1]
    url = f"http://{HOST}:{port}"

    class LocalServer(uvicorn.Server):
        def stop(self):
            self.should_exit = True

        async def startup(self, sockets=None):
            await super().startup(sockets)
            if self.started:
                lock.publish(port)
                print(f"Harbor · {url} · Ctrl+C to stop", flush=True)
                if interactive:
                    threading.Thread(target=open_workbench, args=(args, url), daemon=True).start()

    config = uvicorn.Config(
        app,
        host=HOST,
        port=port,
        access_log=False,
        proxy_headers=False,
        use_colors=False,
    )
    server = LocalServer(config)
    app.state.request_shutdown = server.stop
    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        pass
    finally:
        del app.state.request_shutdown
    return 0 if server.started else 1


def main(argv=None):
    parser, args = options(argv)
    if args.create_shortcut:
        return 0 if desktop.install(args.port, force=True) else 1

    try:
        return launch(parser, args)
    except LaunchError as exc:
        notify(args, str(exc))
    except (Exception, SystemExit):
        if not args.background:
            raise
        notify(
            args,
            "工作台启动失败。请在程序目录的终端运行 launch.bat --foreground（Mac 使用 sh launch.command --foreground）查看原因。",
        )
    return 1


if __name__ == "__main__":
    # pythonw.exe provides no standard streams. Uvicorn and libraries may write to them.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    if os.name == "posix":
        os.umask(0o077)
    os.chdir(desktop.ROOT)
    sys.exit(main())
