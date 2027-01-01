"""Tests of the addon metadata, texts and images."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import build
from browserplayer import kodi, player

ADDON = ET.parse(build.SOURCE_DIR / "addon.xml").getroot()
ENTRY = re.compile(r'msgctxt "#(\d+)"\nmsgid "(.*)"\nmsgstr "(.*)"\n')


def read_po(language: str) -> list[tuple[int, str, str]]:
    """Read the (id, msgid, msgstr) entries of a language file."""
    path = build.SOURCE_DIR / "resources" / "language" / f"resource.language.{language}" / "strings.po"
    return [(int(number), source, translation) for number, source, translation in ENTRY.findall(path.read_text(encoding="utf-8"))]


def test_every_text_of_the_code_exists_in_both_languages() -> None:
    """The two files describe the strings used by the player, all translated."""
    english, italian = read_po("en_gb"), read_po("it_it")

    assert [entry[:2] for entry in english] == [entry[:2] for entry in italian]
    assert [number for number, _, _ in english] == [player.BROWSER_MISSING_STRING_ID, player.PAGE_FAILED_STRING_ID]
    assert all(translation for _, _, translation in italian)


def test_addon_xml_describes_a_module_without_dependencies() -> None:
    """Identity, dependencies, license and import folder of the addon."""
    assert ADDON.get("id") == kodi.ADDON_ID == build.ADDON_ID
    assert (ADDON.get("name"), ADDON.get("provider-name")) == ("Browser Player", "CrAcK75")
    assert [(entry.get("addon"), entry.get("version")) for entry in ADDON.findall("requires/import")] == [("xbmc.python", "3.0.1")]
    library = ADDON.find("extension[@point='xbmc.python.module']")
    assert library is not None
    assert (build.SOURCE_DIR / library.get("library", "") / "browserplayer" / "__init__.py").is_file()
    assert ADDON.findtext("extension/license") == "GPL-3.0-or-later"


def test_addon_xml_is_ready_for_the_public() -> None:
    """The page of the addon in Kodi has texts in both languages, its images and the news of this version."""
    for name in ("summary", "description"):
        assert [entry.get("lang") for entry in ADDON.findall(f"extension/{name}") if entry.text] == ["en_GB", "it_IT"]
    assert all((build.SOURCE_DIR / (asset.text or "")).is_file() for asset in ADDON.iterfind("extension/assets/*"))
    assert (ADDON.findtext("extension/news") or "").split()[0] == f"v{ADDON.get('version')}"
