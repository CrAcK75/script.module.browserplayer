"""Tests of the browser started by this addon, without starting one, and of the Windows functions that need no window."""

from __future__ import annotations

import subprocess
import sys
from typing import ClassVar

import pytest

from browserplayer import browser as browser_module
from browserplayer import win32
from browserplayer.browser import Browser, Video

SCREEN = (-1920, 0, 0, 1080)
on_windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows functions")


class FakeProcess:
    """Process of the browser: ``stubborn`` when it does not close by itself."""

    def __init__(self, command, **_):
        self.command = command
        self.pid = 42
        self.is_running = True
        self.stubborn = False
        self.killed = False

    def poll(self):
        return None if self.is_running else 0

    def wait(self, timeout):
        if self.stubborn:
            raise subprocess.TimeoutExpired("browser", timeout)
        self.is_running = False

    def kill(self):
        self.killed = True
        self.is_running = False


class FakePage:
    """Connection to the page, recording the commands."""

    opened: ClassVar[list[tuple[int, str]]] = []

    def __init__(self, port, path):
        FakePage.opened.append((port, path))
        self.scripts: list[str] = []
        self.calls: list[str] = []
        self.value = None
        self.error: Exception | None = None

    def evaluate(self, script):
        if self.error:
            raise self.error
        self.scripts.append(script)
        return self.value

    def call(self, method):
        self.calls.append(method)
        raise OSError("closed before the answer")

    def close(self):
        self.calls.append("close")


class FakeGroup:
    def __init__(self, process_id):
        self.process_id = process_id
        self.closed = False

    def close(self):
        self.closed = True


@pytest.fixture
def opened(monkeypatch, tmp_path):
    """A browser just opened whose page can already be read."""
    FakePage.opened = []
    monkeypatch.setattr(browser_module.subprocess, "Popen", FakeProcess)
    monkeypatch.setattr(browser_module, "PageConnection", FakePage)
    monkeypatch.setattr(browser_module.win32, "ProcessGroup", FakeGroup)
    (tmp_path / browser_module.PORT_FILE_NAME).write_text("1\n/old", encoding="ascii")
    found = Browser("chrome.exe", str(tmp_path), "https://site.example/film", SCREEN)
    assert not found.has_page(), "the port of the previous time must not be used"
    (tmp_path / browser_module.PORT_FILE_NAME).write_text("9222\n/devtools/browser/x", encoding="ascii")
    assert found.has_page()
    return found


def test_page_opens_full_screen_with_its_own_profile_on_the_screen_of_kodi(opened, tmp_path):
    command = opened._process.command

    assert command[0] == "chrome.exe"
    assert command[-1] == "https://site.example/film"
    assert {f"--user-data-dir={tmp_path}", "--window-position=-1920,0", "--kiosk"} <= set(command)
    # Without the component updates a new profile has no Widevine
    assert "--disable-component-update" not in command
    assert FakePage.opened == [(9222, "/devtools/browser/x")]


def test_commands_act_on_the_video_of_the_page(opened):
    opened._page.value = {"paused": True, "ended": False, "time": 3.5}

    assert opened.video() == Video(paused=True, ended=False, time=3.5)
    opened.pause()
    opened.resume()
    opened.skip(-10)
    opened.skip_big_step(-1)
    opened.set_volume(0.5, True)
    opened.show_text('"5%"')

    _, pause, resume, skip, big_step, volume, text = opened._page.scripts
    assert "video.pause()" in pause
    assert "video.play()" in resume
    assert "Math.max(0, Math.min(video.currentTime + (-10), Math.max(video.currentTime, video.duration - 5)))" in skip
    assert "video.currentTime + (-1 * (video.duration > 1200 ? 600 : video.duration / 10))" in big_step
    assert "void (video.volume = 0.5, video.muted = true)" in volume
    assert text.endswith(r'("\"5%\"")')


def test_page_that_does_not_answer_is_connected_again(opened):
    opened._page.error = OSError("timeout")

    assert opened.video() is None
    assert opened.video() is None
    assert len(FakePage.opened) == 2


def test_browser_closes_by_itself_or_by_force(opened):
    page, process = opened._page, opened._process
    process.stubborn = True

    opened.close()

    assert page.calls == ["Browser.close", "close"]
    assert process.killed
    assert opened._group.closed


def test_browser_closed_by_the_user_is_not_closed_again(opened):
    page = opened._page
    opened._process.is_running = False

    opened.close()

    assert not opened.is_open()
    assert page.calls == ["close"]
    assert not opened._process.killed


def test_window_is_brought_to_the_screen_of_kodi_only_once(opened, monkeypatch):
    moved, raised = [], []
    windows = iter([0, 7])
    monkeypatch.setattr(browser_module.win32, "process_window", lambda process_id: next(windows))
    monkeypatch.setattr(browser_module.win32, "cover_screen", lambda window, screen: moved.append((window, screen)))
    monkeypatch.setattr(browser_module.win32, "bring_to_front", raised.append)
    monkeypatch.setattr(browser_module.win32, "foreground_process", lambda: 1)

    assert [opened.is_in_front() for _ in range(3)] == [False] * 3
    assert (moved, raised) == ([(7, SCREEN)], [7])
    assert opened.has_window()


def test_new_browser_waits_for_the_profile_of_the_previous_one(monkeypatch, tmp_path):
    monkeypatch.setattr(browser_module.subprocess, "Popen", FakeProcess)
    monkeypatch.setattr(browser_module.win32, "ProcessGroup", FakeGroup)
    lock = tmp_path / browser_module.LOCK_FILE_NAME
    lock.touch()
    monkeypatch.setattr(browser_module.time, "sleep", lambda seconds: lock.unlink())

    Browser("chrome.exe", str(tmp_path), "https://site.example", SCREEN)

    assert not lock.exists()


def test_there_is_no_browser_outside_windows(monkeypatch):
    monkeypatch.setattr(win32.sys, "platform", "linux")

    assert win32.browser_path() == ""


@on_windows
@pytest.mark.parametrize(("installed", "expected"), [(("chrome.exe", "msedge.exe"), "chrome.exe"), (("msedge.exe",), "msedge.exe"), ((), "")])
def test_chrome_comes_before_edge(monkeypatch, tmp_path, installed, expected):
    import winreg  # noqa: PLC0415 - it exists only on Windows

    def query(root, key):
        name = key.rsplit("\\", 1)[1]
        if name not in installed:
            raise FileNotFoundError(key)
        (tmp_path / name).touch()
        return f'"{tmp_path / name}"'

    monkeypatch.setattr(winreg, "QueryValue", query)

    assert win32.browser_path() == (str(tmp_path / expected) if expected else "")


@on_windows
def test_keys_are_taken_received_and_given_back(monkeypatch):
    """A key already taken by another program is left to it."""
    registered, queue = set(), [1, 3, 0]

    class FakeUser32:
        def RegisterHotKey(self, window, index, modifiers, key):  # noqa: N802 - Windows API names
            # Only the volume goes on while its key is held down
            assert bool(modifiers & win32.NO_REPEAT) == (key != 0x6B)
            if key == 0xB3:
                return 0
            registered.add(index)
            return 1

        def UnregisterHotKey(self, window, index):  # noqa: N802
            registered.remove(index)

        def PeekMessageW(self, message, *_):  # noqa: N802
            if queue:
                message._obj.wParam = queue.pop(0)
                return 1
            return 0

    library = FakeUser32()
    monkeypatch.setattr(win32, "_user32", lambda: library)
    keys = win32.HotKeys([(0xB2, 0), (0x08, 0), (0xB3, 0)], [(0x6B, 0)])

    keys.register(True)
    keys.register(True)
    assert registered == {0, 1, 3}
    assert keys.pressed() == [(0x08, 0), (0x6B, 0), (0xB2, 0)]
    keys.register(False)
    keys.register(False)
    assert not registered


@on_windows
def test_group_ends_its_processes_when_it_is_closed():
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        group = win32.ProcessGroup(process.pid)
        assert process.poll() is None
        group.close()
        assert process.wait(10) is not None
    finally:
        process.kill()
