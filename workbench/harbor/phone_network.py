"""An opt-in, foreground Tailscale Serve proxy for a separate loopback ASGI app."""

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import uvicorn

from .imports import Invalid

# Deliberately outside Tailscale Funnel's public ports. Do not replace existing services.
PORT = 9443
NO_CLIENT = "未检测到 Tailscale。请在电脑安装并登录 Tailscale，然后重新检测。"
NO_SERVE = "未能启动私有 HTTPS。请更新 Tailscale，确认已启用 HTTPS 证书并允许本机使用 Serve。"
BUSY = f"Tailscale 的 {PORT} 端口已在使用。已保留原服务，请在电脑核对后再试。"


@dataclass(frozen=True)
class Network:
    cli: str
    hostname: str
    login: str

    @property
    def authority(self):
        return f"{self.hostname}:{PORT}"

    @property
    def url(self):
        return f"https://{self.authority}"

    @property
    def fingerprint(self):
        return hashlib.sha256((self.url + "\0" + self.login).encode()).hexdigest()


def executable():
    # Finder and desktop shortcuts may have very small or stale PATH values.
    if sys.platform == "win32":
        choices = [
            Path(os.environ[k]) / "Tailscale/tailscale.exe"
            for k in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)")
            if os.environ.get(k)
        ]
    else:
        choices = [
            Path("/usr/local/bin/tailscale"),
            Path("/opt/homebrew/bin/tailscale"),
            Path("/Applications/Tailscale.app/Contents/MacOS/Tailscale"),
            Path("/usr/bin/tailscale"),
        ]
    # Never search the current working directory on Windows.
    search = os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p))
    found = shutil.which("tailscale.exe" if os.name == "nt" else "tailscale", path=search)
    if found and Path(found).is_absolute() and Path(found).parent != Path.cwd():
        choices.append(Path(found))
    for path in choices:
        if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
            return str(path)
    raise Invalid(NO_CLIENT)


def process_options(stdin=subprocess.DEVNULL):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            ("WM_", "HARBOR_", "TS_", "TAILSCALE_", "CODEX_", "OPENAI_", "DEEPSEEK_", "OLLAMA_")
        )
    }
    env["TAILSCALE_BE_CLI"] = "1"
    return dict(env=env, stdin=stdin, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _json(cli, *args):
    try:
        result = subprocess.run(
            [cli, *args, "--json"], capture_output=True, timeout=6, check=True, **process_options()
        )
        data = json.loads(result.stdout)
        if data is None or isinstance(data, dict):
            return data or {}
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    raise Invalid(
        NO_SERVE
        if args[0] == "serve"
        else "无法读取 Tailscale 状态。请先打开客户端，确认已登录并连接。"
    )


def _object(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise Invalid(NO_SERVE)
    return value


def inspect():
    cli = executable()
    state = _json(cli, "status")
    if state.get("BackendState") != "Running":
        raise Invalid("请先在电脑登录 Tailscale 并开启连接，再重新检测。")
    node = _object(state.get("Self"))
    owner = _object(_object(state.get("User")).get(str(node.get("UserID"))))
    login = owner.get("LoginName")
    if not isinstance(login, str) or not login.strip() or node.get("Tags"):
        raise Invalid("请使用个人 Tailscale 账号登录电脑和手机，暂不支持带设备标签的账号。")
    hostname = str(node.get("DNSName") or "").lower().rstrip(".")
    if (
        not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.){2,}ts\.net", hostname)
        or len(hostname) > 253
    ):
        raise Invalid("请在 Tailscale 的 DNS 设置中启用 MagicDNS，并检查本机设备名称。")
    certs = state.get("CertDomains")
    if not isinstance(certs, list) or hostname not in certs:
        raise Invalid("请在 Tailscale 的 DNS 设置里启用 HTTPS Certificates，然后重新检测。")
    return Network(cli, hostname, login.casefold())


def _configured(net, target=None):
    """Validate the actual foreground mapping, never just parse the CLI success banner."""
    status = _json(net.cli, "serve", "status")
    foreground = _object(status.get("Foreground"))
    port = str(PORT)
    found = False
    for value in (status, *foreground.values()):
        conf = _object(value)
        if _object(conf.get("AllowFunnel")).get(net.authority):
            raise Invalid(BUSY)
        tcp = _object(conf.get("TCP")).get(port)
        web = _object(conf.get("Web")).get(net.authority)
        if tcp is None and web is None:
            continue
        if target is None or conf is status or found:
            raise Invalid(BUSY)
        handlers = _object(_object(web).get("Handlers"))
        proxy = _object(handlers.get("/")).get("Proxy", "")
        if (
            _object(tcp).get("HTTPS") is not True
            or set(handlers) != {"/"}
            or proxy not in (target, target + "/")
        ):
            raise Invalid(BUSY)
        found = True
    return found


class Gateway:
    """Keep both processes scoped to the current Harbor run. No system service or global reset."""

    def __init__(self, network):
        self.network = network
        self.child = None
        self.server = None
        self.socket = None
        self.thread = None
        self.enabled = False

    def alive(self):
        return self.enabled and self.child.poll() is None and self.thread.is_alive()

    def start(self, app):
        net = self.network
        _configured(net)
        try:
            self.socket = sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            target = f"http://127.0.0.1:{port}"
            self.server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=port,
                    access_log=False,
                    log_config=None,
                    proxy_headers=False,
                    lifespan="off",
                    ws="none",
                    server_header=False,
                    timeout_graceful_shutdown=5,
                )
            )
            self.thread = threading.Thread(
                target=self.server.run, kwargs={"sockets": [sock]}, daemon=True, name="Harbor phone"
            )
            self.thread.start()
            for _ in range(100):
                if self.server.started:
                    break
                if not self.thread.is_alive():
                    raise Invalid(NO_SERVE)
                time.sleep(0.03)
            if not self.server.started:
                raise Invalid(NO_SERVE)
            # Without --bg the mapping belongs to this CLI session and vanishes on exit.
            guard = Path(__file__).with_name("serve_guard.py")
            self.child = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    str(guard),
                    net.cli,
                    "serve",
                    f"--https={PORT}",
                    target,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **process_options(subprocess.PIPE),
            )
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                if self.child.poll() is not None or not self.thread.is_alive():
                    break
                if _configured(net, target) and self.child.poll() is None:
                    self.enabled = True
                    return
                time.sleep(0.25)
            raise Invalid(NO_SERVE)
        except (OSError, subprocess.SubprocessError):
            raise Invalid(NO_SERVE) from None
        finally:
            if not self.enabled:
                self.close()

    def close(self):
        self.enabled = False
        if self.server:
            self.server.should_exit = True
        if self.child:
            try:
                self.child.stdin.close()
                self.child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.child.kill()
                self.child.wait(timeout=2)
            except ProcessLookupError:
                pass
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=0.6)
        if self.socket and (not self.thread or not self.thread.is_alive()):
            self.socket.close()
