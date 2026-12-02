from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from engineerdiff import update


def test_parse_version_and_compare() -> None:
    assert update.parse_version("v1.2.7") == (1, 2, 7)
    assert update.parse_version("1.10.0") == (1, 10, 0)
    assert update.is_newer("1.3.2", "1.3.1")
    assert not update.is_newer("1.3.1", "1.3.1")
    assert not update.is_newer("1.2.9", "1.3.0")
    with pytest.raises(update.UpdateError):
        update.parse_version("latest")


def test_make_update_info_uses_official_assets() -> None:
    info = update.make_update_info("v1.3.2")
    assert info.version == "1.3.2"
    assert info.asset_name == "EngineerDiff-1.3.2-portable-win64.zip"
    assert "/releases/download/v1.3.2/" in info.asset_url
    assert info.checksums_url.endswith("/sha256sums.txt")
    assert info.html_url.endswith("/releases/tag/v1.3.2")


def test_check_for_update_compares_versions(monkeypatch) -> None:
    monkeypatch.setattr(update, "latest_tag", lambda: "v1.3.2")
    info = update.check_for_update("1.2.7")
    assert info is not None and info.version == "1.3.2"
    assert update.check_for_update("1.3.2") is None
    assert update.check_for_update("1.4.0") is None


def test_parse_sha256sums() -> None:
    name = "EngineerDiff-1.3.2-portable-win64.zip"
    checksum = "a" * 64
    parsed = update.parse_sha256sums(
        f"{checksum}  {name}\r\n{'b' * 64}  sha256sums.txt\n# comment\n"
    )
    assert parsed[name] == checksum
    assert parsed["sha256sums.txt"] == "b" * 64


def _make_zip(path: Path, entries: dict[str, bytes], symlink: bool = False) -> None:
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name)
            if symlink:
                info.external_attr = (0o120777 << 16)
            bundle.writestr(info, data)


def test_safe_extract_writes_files(tmp_path: Path) -> None:
    archive = tmp_path / "update.zip"
    _make_zip(
        archive,
        {
            "EngineerDiff.exe": b"exe",
            "_internal/data.txt": b"data",
        },
    )
    target = update.safe_extract(archive, tmp_path / "out")
    assert (target / "EngineerDiff.exe").read_bytes() == b"exe"
    assert (target / "_internal/data.txt").read_bytes() == b"data"
    assert update.validate_portable_tree(target) == target


def test_safe_extract_rejects_path_traversal(tmp_path: Path) -> None:
    archive = tmp_path / "bad.zip"
    _make_zip(archive, {"../evil.txt": b"x"})
    with pytest.raises(update.UpdateError):
        update.safe_extract(archive, tmp_path / "out")


def test_safe_extract_rejects_symlink(tmp_path: Path) -> None:
    archive = tmp_path / "bad.zip"
    _make_zip(archive, {"EngineerDiff.exe": b"x"}, symlink=True)
    with pytest.raises(update.UpdateError):
        update.safe_extract(archive, tmp_path / "out")


def test_validate_portable_tree_requires_core_files(tmp_path: Path) -> None:
    with pytest.raises(update.UpdateError):
        update.validate_portable_tree(tmp_path)
    (tmp_path / "EngineerDiff.exe").write_bytes(b"x")
    with pytest.raises(update.UpdateError):
        update.validate_portable_tree(tmp_path)


def test_self_update_is_disabled_for_source_runs() -> None:
    assert not update.can_self_update()
    with pytest.raises(update.UpdateError):
        update.launch_installer(Path("missing"))
