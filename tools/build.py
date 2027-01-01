"""Build tool for the Browser Player Kodi addon.

Packages the addon sources (``src/``) into a zip file, deploys them to the Kodi addons folder or publishes a version in
a clone of the World Live TV site.
Only the Python standard library is used, so the script runs on Python 3.8 and later.
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Iterator

# Running as a script makes this module "__main__": the publishing modules, which import "build", must find this one.
sys.modules.setdefault("build", sys.modules[__name__])

ADDON_ID = "script.module.browserplayer"
REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = REPO_ROOT / "src"

# Files and folders that never belong to the distributed addon (single source for deploy and zip).
EXCLUDED_FILES = ("*.pyc", "*.pyo", "*.tmp", "*.pyproj", "*.pyproj.user")
EXCLUDED_DIRS = ("__pycache__",)


class BuildError(Exception):
    """Raised for expected failures that must be reported without a traceback."""


def iter_addon_files(source_dir: Path) -> Iterator[tuple[Path, Path]]:
    """Walk the addon sources in alphabetical order, applying the exclusions.

    Args:
        source_dir: The source folder to walk.

    Yields:
        Tuples of (absolute path, path relative to the source folder) for every file to distribute.
    """
    for current, dirs, files in os.walk(source_dir):
        dirs[:] = sorted(name for name in dirs if name not in EXCLUDED_DIRS)
        for name in sorted(files):
            if not any(fnmatch.fnmatch(name, pattern) for pattern in EXCLUDED_FILES):
                path = Path(current).resolve() / name
                yield path, path.relative_to(source_dir.resolve())


def read_version(source_dir: Path) -> str:
    """Read the addon version from the ``version`` attribute of ``addon.xml``.

    Args:
        source_dir: The source folder.

    Returns:
        The version string.

    Raises:
        BuildError: If the file cannot be read or parsed, or has no version.
    """
    addon_xml = source_dir / "addon.xml"
    try:
        version = ET.parse(addon_xml).getroot().get("version")
    except (OSError, ET.ParseError) as error:
        raise BuildError(f"Cannot read {addon_xml}: {error}") from error
    if not version:
        raise BuildError(f"No version attribute found in {addon_xml}")
    return version


def make_zip(output_dir: Path, source_dir: Path = SOURCE_DIR) -> Path:
    """Create the distributable zip file with the addon id as root folder.

    Args:
        output_dir: The folder that receives the zip file.
        source_dir: The source folder.

    Returns:
        The path of the created zip file.

    Raises:
        BuildError: If the version of the addon cannot be read.
    """
    version = read_version(source_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_path = output_dir / f"{ADDON_ID}-{version}.zip"
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for source, relative in iter_addon_files(source_dir):
            archive.write(source, f"{ADDON_ID}/{relative.as_posix()}")
    return archive_path


def deploy(kodi_addons_dir: Path, source_dir: Path = SOURCE_DIR) -> Path:
    """Copy the addon sources into the Kodi addons folder, replacing the old copy.

    Args:
        kodi_addons_dir: The Kodi ``addons`` folder.
        source_dir: The source folder.

    Returns:
        The addon destination folder.

    Raises:
        BuildError: If the Kodi addons folder does not exist.
    """
    if not kodi_addons_dir.is_dir():
        raise BuildError(f"The Kodi addons folder does not exist: {kodi_addons_dir}")
    destination = kodi_addons_dir / ADDON_ID
    if destination.exists():
        shutil.rmtree(destination)
    for source, relative in iter_addon_files(source_dir):
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    return destination


def default_kodi_addons_dir() -> Path:
    """Compute the default Kodi addons folder from the APPDATA environment variable.

    Returns:
        The default ``%APPDATA%\\Kodi\\addons`` folder.

    Raises:
        BuildError: If APPDATA is not defined.
    """
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise BuildError("The APPDATA environment variable is not defined: use --kodi-addons-dir")
    return Path(appdata) / "Kodi" / "addons"


def build_parser() -> argparse.ArgumentParser:
    """Build the command line parser.

    Returns:
        The configured argument parser.
    """
    parser = argparse.ArgumentParser(
        prog="build.py",
        description="Package the addon into a zip file, deploy it to Kodi or publish it in the World Live TV site.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "examples:\n"
            "  python tools/build.py --zip\n"
            "  python tools/build.py --zip --output-dir release\n"
            "  python tools/build.py --deploy\n"
            "  python tools/build.py --deploy --kodi-addons-dir D:\\Kodi\\addons\n"
            "  python tools/build.py publish --pages-dir ..\\WorldLiveTV.github.io --dry-run\n"
            "  python tools/build.py publish --pages-dir ..\\WorldLiveTV.github.io"
        ),
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=["publish"],
        help=(
            "publish: build the zip and update a clone of the site, a beta in repo_dev/, a stable version in repo/ and repo_dev/; the version must be tagged; never commits nor pushes (default: none)"
        ),
    )
    parser.add_argument(
        "--zip",
        action="store_true",
        help=f"create <output-dir>/{ADDON_ID}-<version>.zip (default: off)",
    )
    parser.add_argument(
        "--deploy",
        action="store_true",
        help="copy src/ into the Kodi addons folder, replacing the old copy (default: off)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "dist",
        help="folder that receives the zip file (default: dist)",
    )
    parser.add_argument(
        "--kodi-addons-dir",
        type=Path,
        default=None,
        help="Kodi addons folder used by --deploy (default: %%APPDATA%%\\Kodi\\addons)",
    )
    parser.add_argument(
        "--pages-dir",
        type=Path,
        default=None,
        help="with publish: clone of the GitHub Pages site (required)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="with publish: list the changes of the site without writing them (default: off)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the build tool.

    Args:
        argv: Command line arguments, or None to use ``sys.argv``.

    Returns:
        The process exit code: 0 on success, 1 on error, 2 when no action was requested.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command and (args.zip or args.deploy or not args.pages_dir):
        parser.error("publish needs --pages-dir and does not go with --zip or --deploy")
    if not args.command and (args.pages_dir or args.dry_run):
        parser.error("--pages-dir and --dry-run need publish")
    if not (args.command or args.zip or args.deploy):
        parser.print_help()
        return 2
    try:
        if args.command:
            import publish_addon  # noqa: PLC0415 - loaded only by the publish command

            publish_addon.publish(args.pages_dir, args.output_dir, args.dry_run)
        if args.zip:
            print(f"Created {make_zip(args.output_dir)}")
        if args.deploy:
            print(f"Deployed to {deploy(args.kodi_addons_dir or default_kodi_addons_dir())}")
    except (BuildError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
