"""Tests of the Visual Studio project of the addon: it lists exactly the files of src/ tracked by git."""

from __future__ import annotations

import re
import subprocess

import pytest

import build

PYPROJ = build.SOURCE_DIR / "script.module.browserplayer.pyproj"
ITEM_PATTERN = re.compile(r'<(Compile|Content) Include="([^"]+)" />')


def project_items() -> list[tuple[str, str]]:
    """Return the (kind, posix path) pairs of the Compile and Content items of the project."""
    text = PYPROJ.read_text(encoding="utf-8-sig")
    return [(kind, path.replace("\\", "/")) for kind, path in ITEM_PATTERN.findall(text)]


def tracked_source_files() -> set[str]:
    """Return the files under src/ tracked by git, relative to src/, without the project files."""
    try:
        result = subprocess.run(["git", "ls-files", "src"], cwd=build.REPO_ROOT, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git is not available")
    files = {line[len("src/") :] for line in result.stdout.splitlines() if line}
    return {name for name in files if not name.endswith((".pyproj", ".pyproj.user"))}


def test_pyproj_lists_every_tracked_source_file_once() -> None:
    """No file is missing, unknown or listed twice."""
    listed = [path for _, path in project_items()]

    assert len(listed) == len(set(listed))
    assert set(listed) == tracked_source_files()


def test_pyproj_compiles_python_files_and_keeps_the_rest_as_content() -> None:
    """Only the Python files are Compile items."""
    wrong = [(kind, path) for kind, path in project_items() if (kind == "Compile") != path.endswith(".py")]

    assert wrong == []
