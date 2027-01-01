"""Publication of Browser Player in the channels of the World Live TV site.

Checks the tagged checkout, builds the package and updates a clone of the GitHub Pages site. It never commits nor
pushes. The operations on the site are those of the tools of World Live TV 2.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import build
from build import ADDON_ID, BuildError
from wltv_tools import publish_git, publish_site, wltv_build, wltv_publish

PACKAGES_KEPT = 3


def publish(pages_dir: Path, output_dir: Path, dry_run: bool, repo_root: Path = build.REPO_ROOT) -> None:
    """Publish the addon in a clone of the site, or list the changes.

    Args:
        pages_dir: The clone of the GitHub Pages site.
        output_dir: The folder that receives the built zip.
        dry_run: If True, list the changes without writing them.
        repo_root: The repository root.

    Raises:
        BuildError: If a check fails; nothing is changed in the site.
    """
    try:
        operations = _plan(repo_root, pages_dir, output_dir)
    except wltv_build.BuildError as error:
        raise BuildError(str(error)) from error
    for item in operations:
        action = "delete" if item.content is None else "write"
        print(f"{action} {item.path.relative_to(pages_dir).as_posix()}")
    if not operations:
        print("The site is already up to date")
    publish_site.apply_operations(operations, dry_run)
    version = build.read_version(repo_root / "src")
    print(f"{'Dry run completed' if dry_run else 'Published'}: {ADDON_ID} {version}")


def _plan(repo_root: Path, pages_dir: Path, output_dir: Path) -> list[Any]:
    """Check the tagged checkout, build the package and compute the operations on the site.

    A beta goes to the beta channel. A stable version goes to both channels, because Kodi looks for a dependency only
    in the channel of the addon that requires it; a beta channel that already has a newer version is left alone.

    Returns:
        The ``SiteOperation`` objects that change something; nothing is written to the site.
    """
    source_dir = repo_root / "src"
    release = publish_git.parse_release_version(build.read_version(source_dir))
    publish_git.ensure_clean_worktree(repo_root)
    publish_git.ensure_tag_at_head(repo_root, release.tag)
    errors = wltv_publish.check_syntax(source_dir)
    if errors:
        raise BuildError("Syntax errors, nothing published:\n" + "\n".join(errors))

    channels = [wltv_publish.CHANNEL_DEV]
    if not release.is_prerelease:
        channels.insert(0, wltv_publish.CHANNEL_STABLE)
    package = build.make_zip(output_dir, source_dir)
    operations: list[Any] = []
    for channel in channels:
        newer = _newer_version(pages_dir / channel, release.version)
        if newer is None:
            operations += _channel_operations(pages_dir / channel, source_dir, package, release.version)
        elif channel == channels[0]:
            raise BuildError(f"{channel}/ already has the newer version {newer}")
        else:
            print(f"{channel}/ is not changed: it already has the newer version {newer}")
    return operations


def _newer_version(channel_dir: Path, version: str) -> str | None:
    """Return the version of the addon in a channel when it is newer than ``version``, otherwise None.

    Raises:
        BuildError: If the folder is not a channel of the site.
    """
    document = publish_site.read_text(channel_dir / publish_site.ADDONS_XML)
    if document is None:
        raise BuildError(f"{channel_dir / publish_site.ADDONS_XML} not found: --pages-dir must be a clone of the site")
    published = publish_site.addons_xml_entry_version(document, ADDON_ID)
    if published and publish_site.version_sort_key(published) > publish_site.version_sort_key(version):
        return published
    return None


def _channel_operations(channel_dir: Path, source_dir: Path, package: Path, version: str) -> list[Any]:
    """Compute the operations on a channel: the package comes before ``addons.xml``, the old ones go away at the end.

    A zip records the dates of its files, so a published package with the same files is kept as it is.

    Raises:
        BuildError: If the version is already published with other files.
    """
    addon_dir = channel_dir / ADDON_ID
    target = addon_dir / package.name
    if target.exists() and _files_of(target) != _files_of(package):
        raise BuildError(f"{ADDON_ID} {version} is already in {channel_dir.name}/ with other files: raise the version")
    addon_text = (source_dir / "addon.xml").read_text(encoding="utf-8")
    data = (target if target.exists() else package).read_bytes()
    operations = publish_site.package_with_md5(target, data)
    operations += publish_site.asset_operations(addon_dir, source_dir, addon_text, wltv_build.read_site_url())
    operations += publish_site.addons_xml_operations(channel_dir, [(ADDON_ID, addon_text)])
    deletes = publish_site.retention_deletes(addon_dir, f"{ADDON_ID}-", PACKAGES_KEPT, version)
    return [item for item in operations if not _is_written(item)] + deletes


def _files_of(package: Path) -> dict[str, int]:
    """Return the checksum of every file of a zip."""
    with zipfile.ZipFile(package) as archive:
        return {entry.filename: entry.CRC for entry in archive.infolist()}


def _is_written(item: Any) -> bool:
    """Tell whether the file of a write operation already has its content."""
    return item.path.is_file() and item.path.read_bytes() == item.content
