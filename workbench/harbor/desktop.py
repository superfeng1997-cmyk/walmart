"""Per-user desktop launchers. No administrator rights, secrets or login items."""

import hashlib
import os
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.parsers.expat import ExpatError

NAME = "Harbor 工作台"
BUNDLE_ID = "local.harbor.wfs.desktop"
ROOT = Path(__file__).resolve().parent.parent
SHORTCUT_VERSION = "2"


def alert(message):
    """Report actionable failures when there is no terminal. Never include credentials."""
    if sys.platform == "win32":
        from ctypes import windll

        windll.user32.MessageBoxW(None, message, NAME, 0x30)
    elif sys.platform == "darwin":
        subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                "on run argv",
                "-e",
                'display alert "Harbor 工作台" message (item 1 of argv) as warning',
                "-e",
                "end run",
                message,
            ],
            check=False,
        )
    else:
        print(message, file=sys.stderr)


def instance_id():
    """Distinguish a different deployment or data directory on the same local port."""
    from .db import database_path

    data = os.fsencode(database_path().resolve())
    return hashlib.sha256(os.fsencode(ROOT) + b"\0" + data).hexdigest()


def _mac(root, port):
    desktop = Path.home() / "Desktop"
    app = desktop / f"{NAME}.app"
    info = {
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleName": NAME,
        "CFBundleDisplayName": NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleExecutable": "Harbor",
        "CFBundleIconFile": "Harbor.icns",
        "CFBundleVersion": SHORTCUT_VERSION,
        "LSUIElement": True,
    }
    # Return to Finder promptly so another double click can reopen the browser.
    entry = b'#!/bin/sh\nexec /bin/sh "$(dirname "$0")/../Resources/Start.command"\n'
    command = (
        "#!/bin/sh\n"
        f"root={shlex.quote(str(root))}\n"
        'if [ ! -x "$root/.venv/bin/python" ] || [ ! -f "$root/start.py" ]; then\n'
        '  /usr/bin/osascript -e \'display alert "Harbor 工作台" message '
        '"请在程序目录运行 sh launch.command --create-shortcut 重建快捷方式。"\'\n'
        "  exit 1\n"
        "fi\n"
        'nohup "$root/.venv/bin/python" "$root/start.py" '
        f"--background --no-shortcut --port {port} </dev/null >/dev/null 2>&1 &\n"
    ).encode()
    files = {
        "Info.plist": plistlib.dumps(info),
        "MacOS/Harbor": entry,
        "Resources/Start.command": command,
        "Resources/Harbor.icns": (root / "web" / "Harbor.icns").read_bytes(),
    }

    contents = app / "Contents"
    if any(p.is_symlink() for p in (app, contents, contents / "Resources", contents / "MacOS")):
        raise FileExistsError
    if app.exists():
        plist = contents / "Info.plist"
        if not plist.is_file() or plist.is_symlink() or plist.stat().st_size > 64 * 1024:
            raise FileExistsError
        try:
            existing = plistlib.loads(plist.read_bytes())
        except (ValueError, plistlib.InvalidFileException, ExpatError):
            raise FileExistsError from None
        if not isinstance(existing, dict) or existing.get("CFBundleIdentifier") != BUNDLE_ID:
            raise FileExistsError

    with TemporaryDirectory(prefix=".harbor-", dir=desktop) as staging:
        draft = Path(staging) / app.name
        for name, data in files.items():
            path = draft / "Contents" / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data)
            if name in {"MacOS/Harbor", "Resources/Start.command"}:
                path.chmod(0o700)
        if not app.exists():
            draft.rename(app)
        else:
            # Only refresh our own four files. Never delete an existing directory.
            for name in files:
                dest = contents / name
                dest.parent.mkdir(exist_ok=True)
                (draft / "Contents" / name).replace(dest)
            app.touch()


# Use Windows' actual desktop (including OneDrive redirection) and native .lnk format.
# Keep paths out of the PowerShell program, even for names containing quotes or '&'.
_WINDOWS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$desktop = [Environment]::GetFolderPath([Environment+SpecialFolder]::DesktopDirectory)
if (!$desktop -or !(Test-Path -LiteralPath $desktop -PathType Container)) { exit 2 }
$path = Join-Path $desktop ($env:HARBOR_LINK_NAME + '.lnk')
$shell = New-Object -ComObject WScript.Shell
$description = 'Harbor WFS desktop launcher'
if (Test-Path -LiteralPath $path) {
    $item = Get-Item -Force -LiteralPath $path
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { exit 3 }
    if ($shell.CreateShortcut($path).Description -ne $description) { exit 3 }
}
$link = $shell.CreateShortcut($path)
$link.TargetPath = Join-Path $env:HARBOR_LINK_ROOT '.venv\Scripts\pythonw.exe'
$link.WorkingDirectory = $env:HARBOR_LINK_ROOT
$link.Arguments = $env:HARBOR_LINK_ARGS
$link.IconLocation = (Join-Path $env:HARBOR_LINK_ROOT 'web\Harbor.ico') + ',0'
$link.Description = $description
$link.Save()
if (!(Test-Path -LiteralPath $path -PathType Leaf)) { exit 4 }
"""


def _windows_link_root(root):
    # Some Shell Link readers use the legacy code-page field to find the .exe.
    # Prefer a verified filesystem alias if that field would lose characters.
    path = str(root)
    if os.name != "nt" or path.encode("mbcs", "replace").decode("mbcs") == path:
        return root
    import ctypes

    buf = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
    if 0 < size < len(buf):
        alias = Path(buf.value)
        try:
            if alias.samefile(root):
                return alias
        except OSError:
            pass
    return root


def _windows(root, port):
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("WM_", "HARBOR_"))}
    env.update(
        HARBOR_LINK_NAME=NAME,
        HARBOR_LINK_ROOT=str(_windows_link_root(root)),
        HARBOR_LINK_ARGS=subprocess.list2cmdline(
            [
                "-X",
                "utf8",
                str(root / "start.py"),
                "--background",
                "--no-shortcut",
                "--port",
                str(port),
            ]
        ),
    )
    try:
        subprocess.run(
            [
                str(powershell),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _WINDOWS_SCRIPT,
            ],
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=True,
            timeout=20,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 3:
            raise FileExistsError from None
        raise


def install(port, *, force=False, background=False):
    """Install once per deployment. A failed attempt must never block the server."""
    if sys.platform not in {"win32", "darwin"}:
        if force:
            print("桌面快捷方式支持 macOS 和 Windows。")
        return False
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Invalid port")
    warn = alert if background else print
    marker = ROOT / ".venv" / "harbor-desktop"
    identity = hashlib.sha256(
        os.fsencode(ROOT) + b"\0" + f"{port}:{SHORTCUT_VERSION}".encode()
    ).hexdigest()
    try:
        if not force and marker.is_file() and marker.read_text("ascii") == identity:
            return True
        interpreter = "bin/python" if sys.platform == "darwin" else "Scripts/pythonw.exe"
        if not (ROOT / ".venv" / interpreter).is_file():
            script = "launch.command" if sys.platform == "darwin" else "launch.bat"
            warn(f"请先在程序目录运行 {script} 安装桌面版。")
            return False
        if sys.platform == "darwin":
            _mac(ROOT, port)
        else:
            _windows(ROOT, port)
    except FileExistsError:
        warn("桌面已有同名项目，已保留。可先移开该项目，再运行 --create-shortcut。")
        return False
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        warn("未创建快捷方式。请检查桌面写入权限，之后可用 --create-shortcut 重试。")
        return False
    print(f"已创建桌面快捷方式「{NAME}」。")
    if marker.parent.is_dir():
        try:
            marker.write_text(identity, encoding="ascii")
        except OSError:
            print("未能记录安装状态，下次启动时会再次检查快捷方式。")
    return True
