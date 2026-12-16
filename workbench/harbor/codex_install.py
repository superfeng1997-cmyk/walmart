"""Optional, pinned OpenAI Codex CLI. Never install a user-supplied URL or run npm scripts."""

import hashlib
import json
import os
import platform
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import httpx

from .db import database_path
from .imports import Invalid

VERSION = "0.178.0"
_lock = Lock()


@dataclass(frozen=True)
class Package:
    size: int
    digest: str
    member: str
    binary_digest: str
    binary_size: int


# Official @openai/codex platform tarballs, checked against npm dist.integrity.
_PACKAGES = {
    "darwin-arm64": Package(
        144187423,
        "e373d2a57b44c972dc8083d9d722e53a0276528c7e0291f3b44de6ca019dbcf9",
        "package/vendor/aarch64-apple-darwin/bin/codex",
        "0c74a23811249746933bfb63fa345d14486cd88f199701b600ea503466e27532",
        294045600,
    ),
    "darwin-x64": Package(
        155586237,
        "ca38a599cc6c7b6543ad9c606ec01e4e10318279e84499e842ec1e1bdc7ff45c",
        "package/vendor/x86_64-apple-darwin/bin/codex",
        "d5bad4527864a89b5052b9e688d3ef58c0e06ac0e5f67059446a3836cd5fba7b",
        314390496,
    ),
    "linux-arm64": Package(
        162098182,
        "634b235ced4f217344ba3a3a3d6ed21decdf41c87e9a0f59477ae87c9335950d",
        "package/vendor/aarch64-unknown-linux-musl/bin/codex",
        "fc56ff3620a5b77ec2514f989311e9fcfd5ecef297d2bd8586fa88fa39ee3511",
        303571488,
    ),
    "linux-x64": Package(
        159961158,
        "8e5bdc15a331b143e1c35863af855f29c1d420d97d5548906aa412a0ba3058ef",
        "package/vendor/x86_64-unknown-linux-musl/bin/codex",
        "fd1a66f8a2b9da897fab5da8918ed8fa34c821e16ab15c1ecf3dc82dce89d3f4",
        308552632,
    ),
    "win32-arm64": Package(
        157676187,
        "52b47110f968fd667b787bea59e4fce7e119a3dca441d22f5c24851d5f2bf261",
        "package/vendor/aarch64-pc-windows-msvc/bin/codex.exe",
        "e24b00bd63472fbe8fca688d9ebced45d3d08716631d16164e7b5b5413927f37",
        338316080,
    ),
    "win32-x64": Package(
        169649929,
        "f46df8a75169eb560dc97aad9d1d70dd25a485a92327d876e22920607ea4f440",
        "package/vendor/x86_64-pc-windows-msvc/bin/codex.exe",
        "6eec5fe53d543a96e588e4c21810824b31154770dea9dac1ad2c1d9c8a177c42",
        400628016,
    ),
}


def target():
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}
    return f"{sys.platform}-{arch.get(platform.machine().lower(), '')}"


def binary():
    name = "codex.exe" if sys.platform == "win32" else "codex"
    return database_path().resolve().parent / "tools" / f"codex-{VERSION}-{target()}" / name


def _matches(path, pkg):
    return (
        not path.is_symlink()
        and path.is_file()
        and path.stat().st_size == pkg.binary_size
        and os.access(path, os.X_OK)
    )


def status():
    pkg = _PACKAGES.get(target())
    try:
        installed = bool(pkg and _matches(binary(), pkg))
    except OSError:
        installed = False
    return {
        "version": VERSION,
        "size": pkg.size if pkg else 0,
        "binary_size": pkg.binary_size if pkg else 0,
        "installed": installed,
    }


def _hash(path: Path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verified_binary():
    pkg = _PACKAGES.get(target())
    try:
        path = binary()
        if pkg and _matches(path, pkg) and _hash(path) == pkg.binary_digest:
            return path
    except OSError:
        pass
    raise Invalid("未找到校验通过的 Codex 组件，请先安装或重新安装。")


def _unpack(archive, dest, pkg):
    # Read only the exact executable from the pinned archive. Never extract paths or links.
    with tarfile.open(archive, "r|gz") as bundle:
        for member in bundle:
            if member.name != pkg.member:
                continue
            if not member.isfile() or member.size != pkg.binary_size:
                break
            with bundle.extractfile(member) as source, dest.open("xb") as out:
                while chunk := source.read(1024 * 1024):
                    out.write(chunk)
            if _hash(dest) != pkg.binary_digest:
                break
            dest.chmod(0o700)
            return
    raise Invalid("Codex 程序校验未通过，已取消安装。")


def install():
    """Stream byte counts. A cancelled or failed install leaves any previous binary intact."""

    def event(state, **data):
        return json.dumps({"status": state, **data}) + "\n"

    pkg = _PACKAGES.get(target())
    if not pkg:
        yield event("error", message="该系统或处理器暂不支持 Codex 组件。")
        return
    if not _lock.acquire(blocking=False):
        yield event("error", message="另一窗口正在安装，请完成后刷新。")
        return
    try:
        url = f"https://registry.npmjs.org/@openai/codex/-/codex-{VERSION}-{target()}.tgz"
        dest = binary()
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with TemporaryDirectory(dir=dest.parent) as tmp:
            archive = Path(tmp) / "package.tgz"
            staged = Path(tmp) / dest.name
            done = 0
            checksum = hashlib.sha256()
            with (
                httpx.stream(
                    "GET",
                    url,
                    # Only this public, checksum-pinned download uses environment proxy settings.
                    trust_env=True,
                    follow_redirects=False,
                    timeout=60,
                    headers={"Accept-Encoding": "identity"},
                ) as response,
                archive.open("xb") as out,
            ):
                if response.status_code != 200:
                    raise Invalid("无法从 npm 下载官方 Codex 组件，请检查网络后重试。")
                for chunk in response.iter_bytes(512 * 1024):
                    done += len(chunk)
                    if done > pkg.size:
                        raise Invalid("Codex 下载包大小异常，已取消安装。")
                    checksum.update(chunk)
                    out.write(chunk)
                    yield event("progress", total=pkg.size, done=done)
            if done != pkg.size or checksum.hexdigest() != pkg.digest:
                raise Invalid("Codex 下载包校验未通过，请检查网络并重试。")
            yield event("verifying")
            _unpack(archive, staged, pkg)
            staged.replace(dest)
        yield event("success")
    except Invalid as exc:
        yield event("error", message=str(exc))
    except httpx.HTTPError:
        yield event("error", message="下载中断，请检查能否访问 registry.npmjs.org 后重试。")
    except (OSError, EOFError, tarfile.TarError):
        yield event("error", message="安装未完成，请检查本机剩余空间、目录权限和组件占用情况。")
    finally:
        _lock.release()
