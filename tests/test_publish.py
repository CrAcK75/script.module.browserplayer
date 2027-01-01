"""Tests of the publication in the World Live TV site, on temporary folders and without network."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import sys
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest

import build
from build import ADDON_ID, BuildError

REPO_ROOT = Path(__file__).resolve().parent.parent
WLTV_ROOT = REPO_ROOT.parent / "plugin.video.wltv"
WLTV_ID = "plugin.video.wltv"
SITE_URL = "https://site.example"

if not WLTV_ROOT.is_dir():
    pytest.skip(f"The World Live TV 2 checkout is missing: {WLTV_ROOT}", allow_module_level=True)

import publish_addon  # noqa: E402 - needs the checkout of World Live TV 2
from wltv_tools import wltv_build, wltv_publish  # noqa: E402 - needs the checkout of World Live TV 2


def _load_git_repo() -> Any:
    """Return the module of the tests of World Live TV 2 with the temporary git repositories."""
    spec = importlib.util.spec_from_file_location("wltv_git_repo", WLTV_ROOT / "tests" / "git_repo.py")
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader: Any = spec.loader
    loader.exec_module(module)
    return module


GIT_REPO = _load_git_repo()


@pytest.fixture
def repo(tmp_path: Path) -> Any:
    """Return a git repository with a small addon, not committed yet."""
    repo = GIT_REPO.GitRepo(tmp_path / "repo")
    repo.write("src/default.py", "VALUE = 1\n")
    repo.write("src/resources/icon.png", b"icon")
    return repo


@pytest.fixture
def wltv(tmp_path: Path) -> Any:
    """Return a git repository with a small World Live TV 2, not committed yet."""
    repo = GIT_REPO.GitRepo(tmp_path / "wltv")
    repo.write("src/default.py", "VALUE = 1\n")
    repo.write("src/resources/icon.png", b"icon")
    repo.write("src/resources/lib/wltv/core/constants.py", f'SITE_URL = "{SITE_URL}"\n')
    for repository_id in ("repository.wltv", "repository.wltv.dev"):
        repo.write(f"kodi-repository/{repository_id}/addon.xml", f'<addon id="{repository_id}" version="1.0.0">\n</addon>\n')
    return repo


@pytest.fixture
def site(tmp_path: Path) -> Path:
    """Return a site whose two channels have another addon and the line separators of the real one."""
    folder = tmp_path / "site"
    for channel in ("repo", "repo_dev"):
        (folder / channel).mkdir(parents=True)
        (folder / channel / "addons.xml").write_bytes(b'\xef\xbb\xbf<?xml version="1.0" encoding="utf-8"?>\r\n<addons>\r\n  <addon id="plugin.video.other" version="1.0.0">\r\n  </addon>\r\n</addons>')
    return folder


def _tag(repo: Any, version: str, addon_id: str = ADDON_ID) -> None:
    """Commit a version of an addon with its tag."""
    repo.write("src/addon.xml", GIT_REPO.addon_xml(version).replace(f'id="{WLTV_ID}"', f'id="{addon_id}"'))
    repo.commit_and_tag(f"v{version.replace('~', '-')}")


def _publish(repo: Any, site: Path, version: str = "", dry_run: bool = False) -> None:
    """Publish the addon, after the commit of a version when it is given."""
    if version:
        _tag(repo, version)
    publish_addon.publish(site, site.parent / "dist", dry_run, repo.root)


def _files(folder: Path) -> dict[str, bytes]:
    """Return the content of every file of a folder."""
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def _versions(site: Path, channel: str) -> dict[str, str]:
    """Return the version of every addon named by a channel."""
    root = ElementTree.fromstring((site / channel / "addons.xml").read_bytes())
    return {item.attrib["id"]: item.attrib["version"] for item in root}


def _packages(site: Path, channel: str) -> set[str]:
    """Return the versions of the addon whose zip is in a channel."""
    prefix = f"{ADDON_ID}-"
    return {path.name[len(prefix) : -len(".zip")] for path in (site / channel / ADDON_ID).glob("*.zip")}


def test_beta_goes_only_to_the_beta_channel(repo: Any, site: Path) -> None:
    """A beta writes its package, the images and the list of the beta channel, and nothing in the other one."""
    before = _files(site / "repo")

    _publish(repo, site, "2.0.0~beta1")

    assert _files(site / "repo") == before
    assert _versions(site, "repo_dev") == {"plugin.video.other": "1.0.0", ADDON_ID: "2.0.0~beta1"}
    files = _files(site / "repo_dev")
    package = f"{ADDON_ID}/{ADDON_ID}-2.0.0~beta1.zip"
    assert files.keys() == {
        "addons.xml",
        "addons.xml.md5",
        package,
        f"{package}.md5",
        f"{ADDON_ID}/index.html",
        f"{ADDON_ID}/resources/icon.png",
    }
    for name in ("addons.xml", package):
        assert files[f"{name}.md5"].decode() == hashlib.md5(files[name]).hexdigest()
    with zipfile.ZipFile(site / "repo_dev" / package) as archive:
        assert f"{ADDON_ID}/addon.xml" in archive.namelist()


def test_stable_version_goes_to_both_channels(repo: Any, site: Path) -> None:
    """Kodi looks for a dependency only in the channel of the addon that requires it."""
    _publish(repo, site, "2.0.0~beta1")
    _publish(repo, site, "2.0.0")

    assert _versions(site, "repo")[ADDON_ID] == _versions(site, "repo_dev")[ADDON_ID] == "2.0.0"
    assert _packages(site, "repo") == {"2.0.0"}
    assert _packages(site, "repo_dev") == {"2.0.0~beta1", "2.0.0"}


def test_stable_version_leaves_a_newer_beta_alone(repo: Any, site: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The beta channel never goes back to an older version."""
    _publish(repo, site, "2.1.0~beta1")
    before = _files(site / "repo_dev")

    _publish(repo, site, "2.0.1")

    assert _files(site / "repo_dev") == before
    assert _versions(site, "repo")[ADDON_ID] == "2.0.1"
    assert "repo_dev/ is not changed: it already has the newer version 2.1.0~beta1" in capsys.readouterr().out


def test_older_version_is_refused(repo: Any, site: Path) -> None:
    """The first channel of a version never goes back."""
    _publish(repo, site, "2.0.0")
    before = _files(site)

    with pytest.raises(BuildError, match=r"repo_dev/ already has the newer version 2\.0\.0"):
        _publish(repo, site, "2.0.0~beta9")

    assert _files(site) == before


@pytest.mark.parametrize("wltv_first", [True, False])
def test_both_addons_stay_in_the_list_in_any_order(repo: Any, wltv: Any, site: Path, wltv_first: bool) -> None:
    """The publications of World Live TV 2 and of this addon keep the entry of each other."""
    version = "2.0.0~beta1"
    _tag(wltv, version, WLTV_ID)

    if not wltv_first:
        _publish(repo, site, version)
    wltv_publish.run_publish(site, site.parent / "wltv-dist", False, wltv.root)
    if wltv_first:
        _publish(repo, site, version)

    assert _versions(site, "repo_dev") == {
        "plugin.video.other": "1.0.0",
        WLTV_ID: version,
        "repository.wltv.dev": "1.0.0",
        ADDON_ID: version,
    }
    files = _files(site / "repo_dev")
    assert files["addons.xml.md5"].decode() == hashlib.md5(files["addons.xml"]).hexdigest()


def test_same_version_changes_nothing(repo: Any, site: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A second publication keeps the zip, also when the files of the checkout have a new date."""
    _publish(repo, site, "2.0.0")
    before = _files(site)
    capsys.readouterr()
    os.utime(repo.root / "src" / "default.py", (1_000_000_000, 1_000_000_000))

    _publish(repo, site)

    assert _files(site) == before
    assert "The site is already up to date" in capsys.readouterr().out


def test_published_version_with_other_files_is_refused(repo: Any, site: Path) -> None:
    """The devices never download again a version they already have."""
    _publish(repo, site, "2.0.0")
    before = _files(site)
    repo.write("src/default.py", "VALUE = 2\n")
    repo.commit_and_tag()
    repo.git("tag", "-f", "v2.0.0")

    with pytest.raises(BuildError, match="with other files: raise the version"):
        _publish(repo, site)

    assert _files(site) == before


def test_last_three_versions_are_kept(repo: Any, site: Path) -> None:
    """The older packages go away with their md5 file."""
    for number in (8, 9, 10, 11):
        _publish(repo, site, f"2.0.0~beta{number}")

    assert _packages(site, "repo_dev") == {"2.0.0~beta9", "2.0.0~beta10", "2.0.0~beta11"}
    assert len(list((site / "repo_dev" / ADDON_ID).glob("*.md5"))) == 3


def test_dry_run_writes_nothing(repo: Any, site: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The preview lists the same changes."""
    before = _files(site)

    _publish(repo, site, "2.0.0~beta1", dry_run=True)

    assert _files(site) == before
    lines = capsys.readouterr().out.splitlines()
    assert f"write repo_dev/{ADDON_ID}/{ADDON_ID}-2.0.0~beta1.zip" in lines
    assert lines[-1] == f"Dry run completed: {ADDON_ID} 2.0.0~beta1"


@pytest.mark.parametrize(
    ("relative", "content", "message"),
    [
        ("notes.txt", "x", "not clean"),
        ("src/default.py", "VALUE = 2\n", "does not point to HEAD"),
        ("src/default.py", "def (\n", "Syntax errors"),
    ],
)
def test_checks_stop_before_writing(repo: Any, site: Path, relative: str, content: str, message: str) -> None:
    """A checkout that is not the tagged version, or that Python cannot read, is not published."""
    before = _files(site)
    _tag(repo, "2.0.0")
    repo.write(relative, content)
    if message != "not clean":
        repo.commit_and_tag()
    if message == "Syntax errors":
        repo.git("tag", "-f", "v2.0.0")

    with pytest.raises(BuildError, match=message):
        _publish(repo, site)

    assert _files(site) == before


def test_missing_tag_and_wrong_folder_are_reported(repo: Any, site: Path) -> None:
    """The tag must exist and the folder must be the site."""
    repo.write("src/addon.xml", GIT_REPO.addon_xml("2.0.0"))
    repo.commit_and_tag()
    with pytest.raises(BuildError, match=r"Tag v2\.0\.0 not found"):
        _publish(repo, site)
    repo.git("tag", "v2.0.0")

    with pytest.raises(BuildError, match="must be a clone of the site"):
        _publish(repo, site.parent)


def test_command_line_publishes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The options reach the publication and an expected failure is the exit code 1."""
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(publish_addon, "publish", lambda *arguments: calls.append(arguments))

    assert build.main(["publish", "--pages-dir", str(tmp_path), "--dry-run"]) == 0
    assert calls == [(tmp_path, REPO_ROOT / "dist", True)]

    monkeypatch.undo()
    monkeypatch.setattr(publish_addon, "_plan", lambda *_: (_ for _ in ()).throw(BuildError("stop")))
    assert build.main(["publish", "--pages-dir", str(tmp_path)]) == 1


@pytest.mark.parametrize("arguments", [["publish"], ["publish", "--pages-dir", "x", "--zip"], ["--dry-run"], ["--zip", "--pages-dir", "x"]])
def test_wrong_command_line_is_refused(arguments: list[str]) -> None:
    """The options of the publication go only with it."""
    with pytest.raises(SystemExit) as raised:
        build.main(arguments)

    assert raised.value.code == 2


def test_workflow_checks_out_the_site_and_the_tools_where_they_are_expected() -> None:
    """The Action uses the site of World Live TV 2, and its checkout next to that of this addon."""
    workflow = (REPO_ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    checkouts = dict(re.findall(r"repository: (\S+)\n\s+ref: \S+\n\s+path: (\S+)", workflow))
    host = urlsplit(wltv_build.read_site_url()).hostname or ""

    assert {name.lower(): path for name, path in checkouts.items()} == {
        f"{host.split('.')[0]}/{host}": "pages",
        f"{host.split('.')[0]}/{WLTV_ID}": WLTV_ID,
    }


def test_tools_of_world_live_tv_do_not_replace_those_of_the_addon() -> None:
    """The two repositories have a module with the same name."""
    assert sys.modules["build"] is build
    assert Path(str(build.__file__)).parent == REPO_ROOT / "tools"
    assert not {"publish", "publish_git", "publish_site"} & sys.modules.keys()
