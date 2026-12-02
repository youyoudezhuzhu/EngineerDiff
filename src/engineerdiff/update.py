"""检查 GitHub Releases 并在线更新便携版。

约束：
* 只访问官方仓库 ``youyoudezhuzhu/EngineerDiff`` 的 Release，不发送任何用户文件或身份信息；
* 更新包必须通过同一次 Release 提供的 ``sha256sums.txt`` 校验后才允许安装；
* 自动安装仅在 Windows + PyInstaller 便携版（``sys.frozen``）中启用；
* 安装时先备份旧核心文件，复制失败会回滚，用户放在程序目录中的其他文件不受影响。
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import version

REPO = "youyoudezhuzhu/EngineerDiff"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
LATEST_RELEASE_PAGE = f"{RELEASES_PAGE}/latest"
API_LATEST_RELEASE = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_NAME = "EngineerDiff-{version}-portable-win64.zip"
CHECKSUMS_NAME = "sha256sums.txt"

CHECK_TIMEOUT = 10
DOWNLOAD_TIMEOUT = 90
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_EXTRACTED_BYTES = 2 * 1024 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 20_000

Progress = Callable[[int, str], None]
CancelCheck = Callable[[], bool]

_VERSION_RE = re.compile(r"^\s*v?(\d+)\.(\d+)\.(\d+)(?:[-+._].*)?\s*$")
_TAG_RE = re.compile(r"^v(\d+\.\d+\.\d+)$")


class UpdateError(RuntimeError):
    """更新检查/下载/安装失败，消息可直接展示给用户。"""


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    tag: str
    name: str
    html_url: str
    asset_name: str
    asset_url: str
    checksums_url: str
    notes: str = ""


def parse_version(text: str) -> tuple[int, int, int]:
    match = _VERSION_RE.match(text or "")
    if match is None:
        raise UpdateError(f"无法解析版本号：{text!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def is_newer(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def _headers() -> dict[str, str]:
    return {
        "User-Agent": f"EngineerDiff/{version.__version__} (+https://github.com/{REPO})",
        "Accept": "application/vnd.github+json, application/vnd.github.v3+json, text/html",
    }


def _open(url: str, *, timeout: int, method: str = "GET"):
    request = urllib.request.Request(url, headers=_headers(), method=method)
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise UpdateError(f"更新服务器返回 HTTP {exc.code}：{url}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise UpdateError(f"无法连接更新服务器：{reason}") from exc


def _tag_from_redirect() -> str | None:
    """``/releases/latest`` 会 302 到 ``/releases/tag/vX.Y.Z``，无需 API 配额。"""
    try:
        with _open(LATEST_RELEASE_PAGE, timeout=CHECK_TIMEOUT, method="HEAD") as response:
            final_url = response.geturl()
            match = re.search(r"/releases/tag/([^/?#]+)", final_url)
            if match:
                return match.group(1)
    except UpdateError:
        pass
    return None


def _tag_from_api() -> str | None:
    try:
        with _open(API_LATEST_RELEASE, timeout=CHECK_TIMEOUT) as response:
            import json

            payload = json.loads(response.read().decode("utf-8", "replace"))
        tag = str(payload.get("tag_name") or "")
        return tag or None
    except (UpdateError, ValueError, OSError):
        return None


def latest_tag() -> str:
    tag = _tag_from_redirect() or _tag_from_api()
    if not tag:
        raise UpdateError("无法获取最新版本信息，请检查网络后重试。")
    if _TAG_RE.match(tag) is None:
        raise UpdateError(f"最新版本标签格式异常：{tag}")
    return tag


def make_update_info(tag: str, notes: str = "") -> UpdateInfo:
    match = _TAG_RE.match(tag)
    if match is None:
        raise UpdateError(f"版本标签格式异常：{tag}")
    latest = match.group(1)
    asset = ASSET_NAME.format(version=latest)
    return UpdateInfo(
        version=latest,
        tag=tag,
        name=f"EngineerDiff {latest}",
        html_url=f"{RELEASES_PAGE}/tag/{tag}",
        asset_name=asset,
        asset_url=f"https://github.com/{REPO}/releases/download/{tag}/{asset}",
        checksums_url=f"https://github.com/{REPO}/releases/download/{tag}/{CHECKSUMS_NAME}",
        notes=notes,
    )


def check_for_update(current: str | None = None, timeout: int | None = None) -> UpdateInfo | None:
    """返回新版本信息；已是最新时返回 None。

    ``timeout`` 保留给调用方表达意图；网络超时统一使用 ``CHECK_TIMEOUT``，
    避免为不同调用方产生不同的错误语义。
    """
    del timeout
    current = current or version.__version__
    tag = latest_tag()
    latest = make_update_info(tag)
    return latest if is_newer(latest.version, current) else None


def parse_sha256sums(text: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if match:
            result[Path(match.group(2)).name] = match.group(1).lower()
    return result


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(
    url: str,
    destination: Path,
    progress: Progress | None = None,
    cancel: CancelCheck | None = None,
    timeout: int = DOWNLOAD_TIMEOUT,
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    part = destination.with_suffix(destination.suffix + ".part")
    downloaded = 0
    try:
        with _open(url, timeout=timeout) as response, open(part, "wb") as handle:
            try:
                total = int(response.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0
            if total > MAX_ARCHIVE_BYTES:
                raise UpdateError(f"更新包过大：{total} 字节")
            while True:
                if cancel is not None and cancel():
                    raise UpdateError("已取消下载更新。")
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > MAX_ARCHIVE_BYTES:
                    raise UpdateError("更新包超过允许的大小。")
                handle.write(chunk)
                if progress is not None:
                    percent = int(downloaded * 100 / total) if total else 0
                    progress(percent, f"正在下载更新 {downloaded / 1024 / 1024:.1f} MB")
        if part.stat().st_size == 0:
            raise UpdateError("更新包为空，请稍后重试。")
        os.replace(part, destination)
    except Exception:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_text(url: str, timeout: int = DOWNLOAD_TIMEOUT) -> str:
    with _open(url, timeout=timeout) as response:
        return response.read(1024 * 1024).decode("utf-8", "replace")


def _safe_target(target: Path, name: str) -> Path:
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise UpdateError(f"更新包包含非法路径：{name}")
    destination = (target / normalized).resolve()
    target_resolved = target.resolve()
    if destination != target_resolved and target_resolved not in destination.parents:
        raise UpdateError(f"更新包包含越界路径：{name}")
    return destination


def safe_extract(archive: str | Path, target: str | Path) -> Path:
    """安全解压便携版 zip；拒绝路径穿越、符号链接与异常体积。"""
    archive = Path(archive)
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as bundle:
            entries = bundle.infolist()
            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise UpdateError("更新包文件数量异常，已停止安装。")
            if sum(entry.file_size for entry in entries) > MAX_EXTRACTED_BYTES:
                raise UpdateError("更新包解压后体积异常，已停止安装。")
            for entry in entries:
                destination = _safe_target(target, entry.filename)
                mode = (entry.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise UpdateError(f"更新包包含符号链接，已停止安装：{entry.filename}")
                if entry.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(entry) as source, open(destination, "wb") as handle:
                    shutil.copyfileobj(source, handle, length=1024 * 1024)
    except zipfile.BadZipFile as exc:
        raise UpdateError("更新包不是有效的 ZIP 文件。") from exc
    return target


def validate_portable_tree(root: str | Path) -> Path:
    root = Path(root)
    exe = root / "EngineerDiff.exe"
    internal = root / "_internal"
    if not exe.is_file():
        raise UpdateError("更新包中缺少 EngineerDiff.exe。")
    if not internal.is_dir():
        raise UpdateError("更新包中缺少 _internal 运行库目录。")
    return root


def download_update(
    info: UpdateInfo,
    work_dir: str | Path,
    progress: Progress | None = None,
    cancel: CancelCheck | None = None,
) -> Path:
    """下载并校验更新包，返回解压后的临时目录。"""
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    archive = work_dir / info.asset_name
    _download(info.asset_url, archive, progress, cancel)
    checksums = parse_sha256sums(_read_text(info.checksums_url))
    expected = checksums.get(info.asset_name)
    if not expected:
        raise UpdateError("Release 未提供当前更新包的 SHA-256，已停止安装。")
    actual = sha256_file(archive)
    if not hmac.compare_digest(expected, actual):
        raise UpdateError("更新包 SHA-256 校验失败，文件可能不完整，请重试。")
    staging = work_dir / "portable"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    safe_extract(archive, staging)
    validate_portable_tree(staging)
    return staging


def can_self_update() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _powershell() -> str:
    for name in ("powershell.exe", "powershell", "pwsh.exe", "pwsh"):
        path = shutil.which(name)
        if path:
            return path
    raise UpdateError("未找到 PowerShell，无法自动安装更新。请从 Releases 页面手动下载便携版。")


_UPDATE_SCRIPT = r"""param(
  [Parameter(Mandatory=$true)][int]$WaitPid,
  [Parameter(Mandatory=$true)][string]$NewDir,
  [Parameter(Mandatory=$true)][string]$TargetDir,
  [Parameter(Mandatory=$true)][string]$ExeName
)
$ErrorActionPreference = 'Stop'
try { Wait-Process -Id $WaitPid -Timeout 300 -ErrorAction SilentlyContinue } catch { }
Start-Sleep -Milliseconds 600
$backup = Join-Path ([System.IO.Path]::GetTempPath()) ("EngineerDiff-backup-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $backup | Out-Null
foreach ($item in @($ExeName, '_internal')) {
  $path = Join-Path $TargetDir $item
  if (Test-Path -LiteralPath $path) {
    for ($i = 0; $i -lt 40; $i++) {
      try { Move-Item -LiteralPath $path -Destination (Join-Path $backup $item) -Force; break } catch { Start-Sleep -Milliseconds 500 }
    }
  }
}
$copied = $false
for ($i = 0; $i -lt 3; $i++) {
  try {
    Copy-Item -Path (Join-Path $NewDir '*') -Destination $TargetDir -Recurse -Force
    $copied = $true
    break
  } catch { Start-Sleep -Seconds 1 }
}
if (-not $copied) {
  Remove-Item -LiteralPath (Join-Path $TargetDir '_internal') -Recurse -Force -ErrorAction SilentlyContinue
  foreach ($item in Get-ChildItem -LiteralPath $backup -Force) {
    Copy-Item -LiteralPath $item.FullName -Destination $TargetDir -Recurse -Force -ErrorAction SilentlyContinue
  }
  exit 2
}
Start-Process -FilePath (Join-Path $TargetDir $ExeName) -WorkingDirectory $TargetDir
Start-Sleep -Seconds 2
Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $NewDir -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
exit 0
"""


def launch_installer(staging: str | Path, exe_path: str | Path | None = None) -> Path:
    """启动一个等待当前进程退出的 PowerShell 更新器；调用方随后应立即退出应用。"""
    if not can_self_update():
        raise UpdateError("当前为源码运行，自动更新仅在 Windows 便携版中可用。")
    staging = Path(staging)
    exe = Path(exe_path or sys.executable)
    target = exe.parent
    validate_portable_tree(staging)
    if not exe.is_file():
        raise UpdateError(f"未找到当前程序：{exe}")
    try:
        probe = target / ".engineerdiff-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise UpdateError(f"程序目录不可写，无法自动更新：{target}") from exc

    script_dir = Path(tempfile.mkdtemp(prefix="engineerdiff-updater-"))
    script = script_dir / "apply-update.ps1"
    script.write_text(_UPDATE_SCRIPT, encoding="utf-8-sig")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        subprocess.Popen(
            [
                _powershell(),
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-WaitPid",
                str(os.getpid()),
                "-NewDir",
                str(staging),
                "-TargetDir",
                str(target),
                "-ExeName",
                exe.name,
            ],
            close_fds=True,
            creationflags=creationflags,
        )
    except OSError as exc:
        raise UpdateError(f"无法启动更新程序：{exc}") from exc
    return script


def release_page() -> str:
    return RELEASES_PAGE
