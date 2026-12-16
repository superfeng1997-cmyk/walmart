"""Exercise the desktop bootstrap without using the real desktop or browser."""

import contextlib
import io
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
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
        (self.root / ".venv").mkdir(parents=True)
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
        (self.root / "launch.command").write_text('printf "%s\\n" "$0" "$@"\n')
        self.assertTrue(desktop.install(9910))
        info = plistlib.loads((self.contents / "Info.plist").read_bytes())
        self.assertEqual(info["CFBundleIdentifier"], desktop.BUNDLE_ID)
        executable = self.contents / "MacOS" / info["CFBundleExecutable"]
        command = self.contents / "Resources" / "Start.command"
        for script in (executable, command):
            self.assertTrue(os.access(script, os.X_OK))
            self.assertNotIn("test-only", script.read_text(encoding="utf-8"))
            subprocess.run(["/bin/sh", "-n", str(script)], check=True)
        icon = self.contents / "Resources" / info["CFBundleIconFile"]
        self.assertEqual(icon.read_bytes(), (self.root / "web/Harbor.icns").read_bytes())
        self.assertTrue(icon.read_bytes().startswith(b"icns"))
        args = subprocess.check_output([str(command)], cwd=self.home, encoding="utf-8")
        self.assertEqual(
            args.splitlines(),
            [str(self.root / "launch.command"), "--no-shortcut", "--port", "9910"],
        )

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
            self.assertIn("launch.bat", command[-1])
            self.assertIn("Harbor.ico", command[-1])
            self.assertIn("ReparsePoint", command[-1])
            env = options["env"]
            self.assertEqual(env["HARBOR_LINK_ROOT"], str(self.root))
            self.assertEqual(env["HARBOR_LINK_ARGS"], "--no-shortcut --port 8811")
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


class Startup(unittest.TestCase):
    def test_only_reuse_matching_install_and_data_directory(self):
        with tempfile.TemporaryDirectory() as data, patch.dict(os.environ, HARBOR_DATA=data):
            with TestClient(app, base_url="http://127.0.0.1") as client:
                response = client.head("/")
            self.assertEqual(response.status_code, 204)
            self.assertEqual(response.content, b"")
            identity = response.headers["X-Harbor-Instance"]
            self.assertNotIn(data, identity)
            with patch.object(start, "HTTPConnection") as conn:
                reply = conn.return_value.getresponse.return_value
                reply.status = response.status_code
                reply.getheader.return_value = identity
                self.assertTrue(start.running(9123))
                conn.return_value.request.assert_called_once_with("HEAD", "/")
                os.environ["HARBOR_DATA"] = str(Path(data) / "different")
                with self.assertRaises(OSError):
                    start.running(9123)
                conn.return_value.connect.side_effect = ConnectionRefusedError()
                self.assertFalse(start.running(9123))

    def test_double_click_reuses_browser_and_skips_install_when_requested(self):
        with (
            patch.object(start, "running", return_value=True) as running,
            patch.object(start.webbrowser, "open") as browser,
            patch.object(desktop, "install") as install,
            patch.object(start.uvicorn.Server, "run") as run,
            patch.dict(os.environ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            os.environ.pop("HARBOR_DATA", None)
            self.assertEqual(start.main(["--port", "8923", "--no-shortcut"]), 0)
            browser.assert_called_once_with("http://127.0.0.1:8923")
            install.assert_not_called()
            os.environ["HARBOR_DATA"] = "custom"
            self.assertEqual(start.main([]), 0)
            install.assert_not_called()
            run.assert_not_called()
            running.side_effect = OSError("different service")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(start.main([]), 1)
            self.assertEqual(browser.call_count, 2)

    def test_headless_and_private_modes_skip_shortcuts_and_browser(self):
        with (
            patch.object(start, "running") as probe,
            patch.object(start, "connect_stores") as connect,
            patch.object(start, "open_workbench") as open_workbench,
            patch.object(start.uvicorn.Server, "run") as run,
        ):
            start.main(["--no-browser"])
            start.main(["--connect", "2"])
            self.assertEqual(run.call_count, 2)
            connect.assert_called_once()
            probe.assert_not_called()
            open_workbench.assert_not_called()

    def test_argument_validation(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for args in (
                ["--port", "0"],
                ["--port", "65536"],
                ["--port", "1; echo unsafe"],
                ["--create-shortcut", "--no-shortcut"],
                ["--create-shortcut", "--connect", "2"],
            ):
                with self.assertRaises(SystemExit):
                    start.options(args)
