"""Tests of the build tool."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

import build


@pytest.fixture
def source_dir(tmp_path: Path) -> Path:
    """Prepare a small addon source folder with cache and Visual Studio files that must be excluded."""
    source = tmp_path / "src"
    (source / "lib" / "__pycache__").mkdir(parents=True)
    (source / "addon.xml").write_text('<addon id="x" version="1.2.3~beta1"/>', encoding="utf-8")
    (source / "lib" / "module.py").write_text("", encoding="utf-8")
    (source / "addon.pyproj").write_text("", encoding="utf-8")
    (source / "addon.pyproj.user").write_text("", encoding="utf-8")
    (source / "lib" / "__pycache__" / "module.cpython-38.pyc").write_bytes(b"")
    return source


def test_make_zip_puts_every_file_under_the_addon_folder(tmp_path: Path, source_dir: Path) -> None:
    """The zip has the versioned name and holds only the distributed files."""
    archive_path = build.make_zip(tmp_path / "dist", source_dir)

    assert archive_path.name == f"{build.ADDON_ID}-1.2.3~beta1.zip"
    with zipfile.ZipFile(archive_path) as archive:
        assert archive.namelist() == [f"{build.ADDON_ID}/addon.xml", f"{build.ADDON_ID}/lib/module.py"]


def test_read_version_without_addon_xml_raises(tmp_path: Path) -> None:
    """A missing addon.xml is an expected failure."""
    with pytest.raises(build.BuildError):
        build.read_version(tmp_path)


def test_deploy_replaces_the_old_copy(tmp_path: Path, source_dir: Path) -> None:
    """Files of the previous copy do not survive the deploy."""
    kodi = tmp_path / "addons"
    old_file = kodi / build.ADDON_ID / "old.py"
    old_file.parent.mkdir(parents=True)
    old_file.write_text("", encoding="utf-8")

    destination = build.deploy(kodi, source_dir)

    assert destination == kodi / build.ADDON_ID
    assert not old_file.exists()
    assert (destination / "lib" / "module.py").is_file()


def test_deploy_without_kodi_folder_raises(tmp_path: Path, source_dir: Path) -> None:
    """A missing Kodi addons folder is not created."""
    with pytest.raises(build.BuildError):
        build.deploy(tmp_path / "missing", source_dir)


def test_main_without_action_returns_2() -> None:
    """Running without an action prints the help."""
    assert build.main([]) == 2
