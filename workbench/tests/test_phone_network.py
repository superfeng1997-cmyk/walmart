"""Private HTTPS preconditions, subprocess scoping and lifecycle on an isolated loopback."""

import errno
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from harbor import phone_network as net
from harbor.imports import Invalid

HOST = "office.test.ts.net"
CLI = "/example/tailscale"
NETWORK = net.Network(CLI, HOST, "owner@example.invalid")
TARGET = "http://127.0.0.1:41411"


def running():
    return {
        "BackendState": "Running",
        "Self": {"DNSName": HOST + ".", "UserID": 7},
        "User": {"7": {"LoginName": "OWNER@example.invalid"}},
        "CertDomains": [HOST],
    }


def mapping(proxy=TARGET):
    return {
        "TCP": {str(net.PORT): {"HTTPS": True}},
        "Web": {NETWORK.authority: {"Handlers": {"/": {"Proxy": proxy}}}},
    }


class NetworkTests(unittest.TestCase):
    def test_personal_account_dns_https_required(self):
        with patch.object(net, "executable", return_value=CLI), patch.object(net, "_json") as read:
            read.return_value = running()
            self.assertEqual(net.inspect(), NETWORK)
            self.assertEqual(NETWORK.url, "https://office.test.ts.net:9443")
            read.assert_called_once_with(CLI, "status")
            for changes, match in [
                ({"BackendState": "Stopped"}, "登录"),
                ({"User": {}}, "个人"),
                ({"Self": dict(running()["Self"], Tags=["tag:office"])}, "个人"),
                ({"Self": dict(running()["Self"], DNSName="office.example.com")}, "MagicDNS"),
                ({"CertDomains": []}, "HTTPS"),
                ({"CertDomains": "bad." + HOST}, "HTTPS"),
                ({"User": "unexpected"}, "HTTPS"),
            ]:
                with self.subTest(match=match), self.assertRaisesRegex(Invalid, match):
                    read.return_value = {**running(), **changes}
                    net.inspect()

    def test_cli_json_no_secret_environment_or_raw_failures(self):
        private = [
            "WM_1_CLIENT_SECRET",
            "HARBOR_DATA",
            "TS_AUTHKEY",
            "TAILSCALE_API_KEY",
            "OPENAI_API_KEY",
            "CODEX_HOME",
        ]
        with (
            patch.dict(os.environ, {k: "private" for k in private}),
            patch.object(subprocess, "run") as run,
        ):
            run.return_value = Mock(stdout=json.dumps(running()).encode())
            self.assertEqual(net._json(CLI, "status"), running())
            self.assertEqual(run.call_args.args[0], [CLI, "status", "--json"])
            kwargs = run.call_args.kwargs
            self.assertFalse(set(private).intersection(kwargs["env"]))
            self.assertEqual(kwargs["env"]["TAILSCALE_BE_CLI"], "1")
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertNotIn("shell", kwargs)
            run.side_effect = subprocess.TimeoutExpired("private", 1)
            with self.assertRaises(Invalid) as result:
                net._json(CLI, "serve", "status")
            self.assertNotIn("private", str(result.exception))

    def test_foreground_mapping_must_be_exact_and_private(self):
        with patch.object(net, "_json") as read:
            read.return_value = {}
            self.assertFalse(net._configured(NETWORK))
            read.return_value = {
                "TCP": {"443": {"HTTPS": True}},
                "Foreground": {"active": mapping(TARGET + "/")},
            }
            self.assertTrue(net._configured(NETWORK, TARGET))
            read.assert_called_with(CLI, "serve", "status")
            for value in [
                mapping(),
                {"AllowFunnel": {NETWORK.authority: True}},
                {"Foreground": {"active": mapping("http://127.0.0.1:8765")}},
                {"Foreground": {"active": dict(mapping(), TCP={str(net.PORT): {"HTTP": True}})}},
                {"Foreground": {"active": mapping(), "extra": mapping()}},
                {"Foreground": {"active": dict(mapping(), AllowFunnel={NETWORK.authority: True})}},
            ]:
                read.return_value = value
                with self.assertRaises(Invalid):
                    net._configured(NETWORK, TARGET)
                gateway = net.Gateway(NETWORK)
                with self.assertRaises(Invalid), patch.object(subprocess, "Popen") as launch:
                    gateway.start(None)
                launch.assert_not_called()
                self.assertFalse(gateway.alive())
                self.assertIsNone(gateway.socket)

    def test_serve_startup_failure_releases_its_own_listener(self):
        from fastapi import FastAPI

        app = FastAPI()
        gateway = net.Gateway(NETWORK)
        with (
            patch.object(net, "_configured", return_value=False),
            patch.object(subprocess, "Popen") as run,
        ):
            run.return_value.poll.return_value = 1
            with self.assertRaisesRegex(Invalid, "HTTPS"):
                gateway.start(app)
            command = run.call_args.args[0]
            self.assertEqual(command[-4:-1], [CLI, "serve", "--https=9443"])
            self.assertRegex(command[-1], r"^http://127\.0\.0\.1:\d+$")
            self.assertNotIn("--bg", command)
            self.assertFalse(gateway.thread.is_alive())
            self.assertFalse(gateway.alive())
            self.assertEqual(gateway.socket.fileno(), -1)

    def test_parent_exit_without_shutdown_releases_foreground_process(self):
        # Simulate an unexpected desktop process exit without touching any system client.
        guard = Path(net.__file__).with_name("serve_guard.py")
        service = r"""
import sys,socket,threading
from pathlib import Path
with socket.socket() as sock:
    sock.bind(("127.0.0.1",0))
    sock.listen()
    Path(sys.argv[1]).write_text(str(sock.getsockname()[1]))
    threading.Event().wait(15)
"""
        owner = r"""
import sys,subprocess,os,time
from pathlib import Path
p=subprocess.Popen([sys.executable,"-I","-S",sys.argv[1],sys.executable,"-c",sys.argv[2],sys.argv[3]],stdin=subprocess.PIPE)
for _ in range(100):
    path=Path(sys.argv[3])
    if path.exists() and path.stat().st_size:
        assert p.poll() is None
        os._exit(0)
    time.sleep(.05)
sys.exit(2)
"""
        with tempfile.TemporaryDirectory() as temp:
            ready = Path(temp) / "port"
            subprocess.run(
                [sys.executable, "-c", owner, str(guard), service, str(ready)],
                check=True,
                timeout=8,
            )
            port = int(ready.read_text())
            for _ in range(70):
                with socket.socket() as probe:
                    probe.settimeout(0.3)
                    if probe.connect_ex(("127.0.0.1", port)) == errno.ECONNREFUSED:
                        return
                time.sleep(0.05)
            self.fail("The private foreground listener did not exit with its parent.")
