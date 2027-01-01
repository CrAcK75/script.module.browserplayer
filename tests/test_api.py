"""Tests of the functions that the other addons call."""

from __future__ import annotations

import subprocess
import sys

import pytest

import browserplayer
import build
from browserplayer import kodi, player

PAGE = "https://site.example/film"


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list:
    """Replace Kodi and the player, which gives one item to play; return what they received."""
    found: list = []

    def play(page, start, is_live, page_script):
        found.append((page, is_live, page_script))
        start("black video")
        return True

    monkeypatch.setattr(player, "play", play)
    monkeypatch.setattr(browserplayer.xbmc, "getCondVisibility", lambda condition: True)
    monkeypatch.setattr(browserplayer.xbmcgui, "ListItem", lambda: "nothing")
    monkeypatch.setattr(browserplayer.xbmcplugin, "setResolvedUrl", lambda *arguments: found.append(arguments))
    monkeypatch.setattr(kodi, "log_warning", lambda text: found.append("warning"))
    return found


def test_page_is_played_with_the_item_given_to_the_caller(calls):
    items = []

    assert browserplayer.play(PAGE, items.append, is_live=True, page_script="1")

    assert (calls, items) == ([(PAGE, True, "1")], ["black video"])


def test_plugin_resolves_its_item(calls):
    assert browserplayer.play_resolved(7, PAGE)

    assert calls == [(PAGE, False, ""), (7, True, "black video")]


def test_plugin_without_a_browser_resolves_nothing(calls, monkeypatch):
    monkeypatch.setattr(player, "play", lambda *_: False)

    assert not browserplayer.play_resolved(7, PAGE)

    assert calls == [(7, False, "nothing")]


def test_other_systems_play_nothing(calls, monkeypatch):
    monkeypatch.setattr(browserplayer.xbmc, "getCondVisibility", lambda condition: False)

    assert not browserplayer.play(PAGE, calls.append)

    assert calls == ["warning"]


def test_import_does_not_load_what_only_windows_has():
    """An addon imports the module on every system, also where Python has no ctypes."""
    script = "import sys, browserplayer; print([name for name in sys.modules if name.startswith('browserplayer.') or name == 'ctypes'])"
    command = [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(build.SOURCE_DIR / 'lib')!r}); {script}"]

    assert subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip() == "[]"
