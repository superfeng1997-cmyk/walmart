"""Exercise the desktop bootstrap without using the real desktop or browser."""

import contextlib
import hashlib
import io
import os
import plistlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import start
from harbor import desktop
from harbor.app import app


class Shortcuts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.desktop = home / "Desktop"
        self.desktop.mkdir()
        self.root = home / "商品 & 'Harbor' $(echo hello)"
        for interpreter in ("bin/python", "Scripts/pythonw.exe"):
            python = self.root / ".venv" / interpreter
            python.parent.mkdir(parents=True)
            python.touch()
        (self.root / "web").mkdir()
        for icon in ("Harbor.icns", "Harbor.ico"):
            shutil.copy(desktop.ROOT / "web" / icon, self.root / "web")
        self.app = self.desktop / (desktop.NAME + ".app")
        self.contents = self.app / "Contents"
        self.home = home
        self.enterContext(patch.object(desktop, "ROOT", self.root))
        self.enterContext(patch.object(Path, "home", return_value=home))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch.dict(os.environ, {"WM_1_CLIENT_SECRET": "test-only"}))
        self.enterContext(patch.object(sys, "platform", "darwin"))

    @unittest.skipUnless(os.name == "posix", "executes the macOS shell wrapper")
    def test_mac_bundle_and_real_command_with_quoted_path(self):
        python = self.root / ".venv" / "bin" / "python"
        python.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$1.args"\n')
        python.chmod(0o700)
        script = self.root / "start.py"
        script.touch()
        self.assertTrue(desktop.install(9910))
        info = plistlib.loads((self.contents / "Info.plist").read_bytes())
        self.assertEqual(info["CFBundleIdentifier"], desktop.BUNDLE_ID)
        executable = self.contents / "MacOS" / info["CFBundleExecutable"]
        command = self.contents / "Resources" / "Start.command"
        for script in (executable, command):
            self.assertTrue(os.access(script, os.X_OK))
            self.assertNotIn("test-only", script.read_text(encoding="utf-8"))
            self.assertNotIn("Terminal", script.read_text(encoding="utf-8"))
            subprocess.run(["/bin/sh", "-n", str(script)], check=True)
        icon = self.contents / "Resources" / info["CFBundleIconFile"]
        self.assertEqual(icon.read_bytes(), (self.root / "web/Harbor.icns").read_bytes())
        self.assertTrue(icon.read_bytes().startswith(b"icns"))
        self.assertEqual(subprocess.check_output([str(executable)], cwd=self.home, timeout=4), b"")
        output = self.root / "start.py.args"
        for _ in range(100):
            if output.exists() and output.stat().st_size:
                break
            time.sleep(0.02)
        self.assertEqual(
            output.read_text(encoding="utf-8").splitlines(),
            [str(self.root / "start.py"), "--background", "--no-shortcut", "--port", "9910"],
        )

    def test_legacy_shortcut_is_upgraded_even_at_same_path_and_port(self):
        marker = self.root / ".venv" / "harbor-desktop"
        old = hashlib.sha256(os.fsencode(self.root) + b"\0" + b"8765").hexdigest()
        marker.write_text(old)
        self.assertTrue(desktop.install(8765))
        self.assertNotEqual(marker.read_text(), old)
        self.assertNotIn("Terminal", (self.contents / "MacOS/Harbor").read_text())

    def test_install_once_repair_and_update(self):
        self.assertTrue(desktop.install(8765))
        shutil.rmtree(self.app)
        self.assertTrue(desktop.install(8765))
        self.assertFalse(self.app.exists())
        self.assertEqual(start.main(["--create-shortcut"]), 0)
        self.assertTrue(self.app.is_dir())
        keep = self.contents / "Resources" / "keep"
        keep.write_text("unrelated")
        self.assertTrue(desktop.install(9899, force=True))
        command = self.contents / "Resources" / "Start.command"
        self.assertIn("--port 9899", command.read_text(encoding="utf-8"))
        self.assertEqual(keep.read_text(), "unrelated")

    def test_conflicting_name_and_unreadable_bundle_are_preserved(self):
        self.app.write_text("mine")
        self.assertFalse(desktop.install(8765))
        self.assertEqual(self.app.read_text(), "mine")
        self.app.unlink()
        self.contents.mkdir(parents=True)
        for data in (b"<?xml version='1.0'?>", plistlib.dumps({"CFBundleIdentifier": "other"})):
            plist = self.contents / "Info.plist"
            plist.write_bytes(data)
            self.assertFalse(desktop.install(8765))
            self.assertEqual(plist.read_bytes(), data)
            self.assertFalse((self.contents / "MacOS").exists())

    @unittest.skipUnless(os.name == "posix", "directory symlink test")
    def test_never_install_through_symlinks(self):
        other = self.home / "other"
        other.mkdir()
        self.app.symlink_to(other, target_is_directory=True)
        self.assertFalse(desktop.install(8765))
        self.app.unlink()
        self.assertTrue(desktop.install(8765))
        resources = self.contents / "Resources"
        resources.rename(self.home / "old")
        resources.symlink_to(other, target_is_directory=True)
        self.assertFalse(desktop.install(8765, force=True))
        self.assertEqual(list(other.iterdir()), [])

    def test_windows_native_shortcut_and_noninteractive_arguments(self):
        with (
            patch.object(sys, "platform", "win32"),
            patch.dict(os.environ, {"SystemRoot": "Windows", "HARBOR_MODEL": "test-only"}),
            patch.object(subprocess, "run") as run,
        ):
            self.assertTrue(desktop.install(8811))
            command = run.call_args.args[0]
            options = run.call_args.kwargs
            self.assertTrue(command[0].endswith("powershell.exe"))
            self.assertIn("-NoProfile", command)
            self.assertNotIn("-ExecutionPolicy", command)
            self.assertNotIn(str(self.root), command[-1])
            self.assertIn("DesktopDirectory", command[-1])
            self.assertIn("WScript.Shell", command[-1])
            self.assertNotIn("launch.bat", command[-1])
            self.assertIn(r".venv\Scripts\pythonw.exe", command[-1])
            self.assertEqual(options["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertIn("Harbor.ico", command[-1])
            self.assertIn("ReparsePoint", command[-1])
            env = options["env"]
            # A non-representable Windows path can be stored under its verified 8.3 alias.
            link_root = Path(env["HARBOR_LINK_ROOT"])
            self.assertTrue(link_root.samefile(self.root))
            self.assertTrue((link_root / ".venv/Scripts/pythonw.exe").is_file())
            self.assertEqual(
                env["HARBOR_LINK_ARGS"],
                f'-X utf8 "{self.root / "start.py"}" --background --no-shortcut --port 8811',
            )
            self.assertNotIn("WM_1_CLIENT_SECRET", env)
            self.assertNotIn("HARBOR_MODEL", env)
            self.assertTrue(options["check"])
            self.assertFalse(options.get("shell", False))
            self.assertTrue(desktop.install(8811))
            run.assert_called_once()
            for error in (
                subprocess.CalledProcessError(3, command),
                subprocess.TimeoutExpired(command, 20),
            ):
                run.side_effect = error
                self.assertFalse(desktop.install(8811, force=True))

    def test_missing_desktop_does_not_block_browser(self):
        self.desktop.rmdir()
        os.environ.pop("HARBOR_DATA", None)
        with patch.object(start.webbrowser, "open") as browser:
            start.open_workbench(start.options([])[1], "http://127.0.0.1:8765")
            browser.assert_called_once()
        self.assertFalse((self.root / ".venv" / "harbor-desktop").exists())
        self.desktop.mkdir()
        self.assertTrue(desktop.install(8765))

    def test_no_broken_shortcut_if_no_windowless_interpreter(self):
        (self.root / ".venv" / "Scripts" / "pythonw.exe").unlink()
        with patch.object(sys, "platform", "win32"), patch.object(subprocess, "run") as run:
            self.assertFalse(desktop.install(8765))
            run.assert_not_called()
        (self.root / ".venv" / "bin" / "python").unlink()
        self.assertFalse(desktop.install(8765))
        self.assertFalse(self.app.exists())


class Startup(unittest.TestCase):
    def setUp(self):
        self.data = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HARBOR_DATA=self.data))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_only_reuse_matching_install_and_data_directory(self):
        with TestClient(app, base_url="http://127.0.0.1") as client:
            response = client.head("/")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        identity = response.headers["X-Harbor-Instance"]
        self.assertNotIn(self.data, identity)
        with patch.object(start, "HTTPConnection") as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = response.status_code
            reply.getheader.side_effect = response.headers.get
            self.assertTrue(start.running(9123))
            conn.return_value.request.assert_called_once_with("HEAD", "/")
            os.environ["HARBOR_DATA"] = str(Path(self.data) / "different")
            self.assertFalse(start.running(9123))
            reply.getheader.side_effect = {"X-Harbor-Instance": identity}.get
            with self.assertRaisesRegex(start.LaunchError, "旧版"):
                start.running(9123)
            conn.return_value.connect.side_effect = ConnectionRefusedError()
            self.assertFalse(start.running(9123))

    def test_double_click_reuses_fallback_port_even_if_default_port_is_free(self):
        with (
            start.launch_lock() as first,
            patch.object(start, "running", return_value=True) as running,
            patch.object(start.webbrowser, "open") as browser,
            patch.object(desktop, "install") as install,
            patch.object(start, "serve") as serve,
        ):
            self.assertTrue(first.acquire())
            first.publish(9257)
            self.assertEqual(start.main(["--background", "--port", "8923", "--no-shortcut"]), 0)
            browser.assert_called_once_with("http://127.0.0.1:9257")
            running.assert_called_once_with(9257)
            self.assertEqual(start.main([]), 0)
            self.assertEqual(browser.call_count, 2)
            install.assert_not_called()
            serve.assert_not_called()
            self.assertEqual(start.main(["--no-browser"]), 1)
            self.assertEqual(browser.call_count, 2)
        with start.launch_lock() as restarted:
            self.assertTrue(restarted.acquire())
            self.assertIsNone(restarted.port())

    def test_unrelated_service_gets_no_browser_or_shutdown_and_stays_bound(self):
        def check_socket(args, sock, lock, interactive):
            host, actual = sock.getsockname()
            self.assertTrue(interactive)
            self.assertEqual(host, "127.0.0.1")
            self.assertNotEqual(actual, args.port)
            self.assertIsNone(lock.port())
            return 0

        with (
            socket.socket() as occupied,
            patch.object(start, "running", return_value=False) as probe,
            patch.object(start, "open_workbench") as browser,
            patch.object(start, "serve", side_effect=check_socket) as serve,
        ):
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            port = occupied.getsockname()[1]
            args = ["--port", str(port)]
            self.assertEqual(start.main([*args, "--background"]), 0)
            self.assertEqual(start.main([*args, "--no-browser"]), 1)
            probe.assert_called_once_with(port)
            serve.assert_called_once()
            browser.assert_not_called()
            self.assertEqual(occupied.getsockname(), ("127.0.0.1", port))

    def test_headless_and_private_modes_skip_shortcuts_and_browser(self):
        with (
            patch.object(start, "running") as probe,
            patch.object(start, "connect_stores") as connect,
            patch.object(start, "open_workbench") as open_workbench,
            patch("uvicorn.Server.run") as run,
        ):
            with socket.socket() as sock:
                sock.bind((start.HOST, 0))
                port = str(sock.getsockname()[1])
            start.main(["--no-browser", "--port", port])
            start.main(["--connect", "2", "--port", port])
            self.assertEqual(run.call_count, 2)
            connect.assert_called_once()
            probe.assert_not_called()
            open_workbench.assert_not_called()
            self.assertFalse(hasattr(app.state, "request_shutdown"))

    def test_desktop_failures_are_visible_without_leaking_exception_text(self):
        with (
            patch.object(start, "launch", side_effect=RuntimeError("secret-token")),
            patch.object(desktop, "alert") as alert,
        ):
            self.assertEqual(start.main(["--background"]), 1)
            self.assertIn("--foreground", alert.call_args.args[0])
            self.assertNotIn("secret-token", alert.call_args.args[0])
            with self.assertRaises(RuntimeError):
                start.main(["--foreground"])
        with (
            patch.object(start.webbrowser, "open", return_value=False),
            patch.object(desktop, "alert") as alert,
        ):
            start.open_workbench(start.options(["--background"])[1], "http://127.0.0.1:9456")
            self.assertIn("http://127.0.0.1:9456", alert.call_args.args[0])

    def test_argument_validation(self):
        for args in (
            ["--port", "0"],
            ["--port", "65536"],
            ["--port", "1; echo unsafe"],
            ["--create-shortcut", "--no-shortcut"],
            ["--create-shortcut", "--connect", "2"],
            ["--background", "--connect", "1"],
            ["--background", "--no-browser"],
            ["--background", "--foreground"],
        ):
            with self.assertRaises(SystemExit):
                start.options(args)
