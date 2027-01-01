"""Playback in the browser of the PC of the pages whose video Kodi cannot play (Windows only).

While the browser covers Kodi, Kodi plays a black video without sound: it is what the remote control apps, the PVR and the
page left behind see as the playback. Its pause, its jumps and its stop are repeated in the browser, and the keys pressed on
the browser are repeated on it. The volume is that of Kodi, for its keys and for the remote control apps.
"""

from __future__ import annotations

import os
import time
import traceback
import uuid
from dataclasses import dataclass
from typing import Callable

import xbmc
import xbmcgui

from browserplayer import kodi, win32
from browserplayer.browser import Browser

BROWSER_MISSING_STRING_ID = 30000
PAGE_FAILED_STRING_ID = 30001

POLL_SECONDS = 0.1
PAGE_POLL_SECONDS = 1
KODI_START_TIMEOUT_SECONDS = 20
STOP_TIMEOUT_SECONDS = 5
# There may be advertisements that cannot be told from a page that does not start
PAGE_START_TIMEOUT_SECONDS = 120
# A film that has ended, or a page without a video any more: before that, it may be the change from an advertisement to the film
VIDEO_MISSING_TIMEOUT_SECONDS = 15
SKIP_SECONDS = 10
# In place of the fast forward and of the rewind of Kodi: a page cannot play backwards
FAST_SKIP_SECONDS = 60
# The black video lasts 10 minutes and is always kept near this position: there is room to jump from the remote control app in both
# directions, it never ends, and Kodi, which remembers a position after 3 minutes, never offers to resume it
RESTING_SECONDS = 90
RESTING_MARGIN_SECONDS = 45

# Property of the home window with the playback that has silenced Kodi: a new one may begin before the previous one has finished
SILENCE_PROPERTY = "browserplayer.silence"

# Virtual key codes and modifiers of Windows, as in the default keyboard map of Kodi: media keys, keyboard, Media Center remotes
SHIFT = 0x0004
CONTROL = 0x0002
CONTROL_SHIFT = CONTROL | SHIFT
STOP_KEYS = frozenset({(0xB2, 0), (0x08, 0), (0x1B, 0), (0xA6, 0), (ord("X"), 0), (ord("S"), CONTROL_SHIFT)})
PAUSE_KEYS = frozenset({(0xB3, 0), (0x20, 0), (ord("P"), 0), (ord("P"), CONTROL), (ord("P"), CONTROL_SHIFT)})
SKIP_KEYS = {
    (0x25, 0): -SKIP_SECONDS,
    (0x27, 0): SKIP_SECONDS,
    (ord("R"), 0): -FAST_SKIP_SECONDS,
    (ord("B"), CONTROL_SHIFT): -FAST_SKIP_SECONDS,
    (ord("F"), 0): FAST_SKIP_SECONDS,
    (ord("F"), CONTROL_SHIFT): FAST_SKIP_SECONDS,
}
# Up and down, and their direction
BIG_STEP_KEYS = {(0x26, 0): 1, (0x28, 0): -1}
# Actions of Kodi. The volume keys of Windows are not here: Windows already obeys them, whatever window is in front
MUTE_KEYS = {(0x77, 0): "Mute"}
VOLUME_KEYS = {
    **dict.fromkeys(((0xBB, 0), (0xBB, SHIFT), (0x6B, 0), (0x79, 0)), "VolumeUp"),
    **dict.fromkeys(((0xBD, 0), (0x6D, 0), (0x78, 0)), "VolumeDown"),
}
# Range in decibels of the volume of Kodi, from 0 to 100
VOLUME_RANGE = 60


def play(page: str, start: Callable[[xbmcgui.ListItem], None], is_live: bool, page_script: str) -> bool:
    """Play a page in Chrome, or in Edge when Chrome is missing, until the user stops it. See ``browserplayer.play``."""
    executable = win32.browser_path()
    if not executable:
        kodi.log_warning("Neither Chrome nor Edge is installed")
        kodi.tell(BROWSER_MISSING_STRING_ID)
        return False

    kodi.log_debug("Playing in the browser: %s", page)
    video = _BlackVideo()
    start(xbmcgui.ListItem(path=kodi.black_video_path()))
    window = win32.process_window(os.getpid())
    silence = _Silence()
    try:
        browser = Browser(executable, kodi.profile_path(), page, win32.screen_rectangle(window))
        is_started = _Playback(video, browser, silence, is_live, page_script).run(window)
    except OSError:
        kodi.log_error("The browser did not start\n%s", traceback.format_exc())
        video.stop_if_ours()
        is_started = False
    finally:
        silence.end()
    if not is_started:
        kodi.tell(PAGE_FAILED_STRING_ID)
    return True


@dataclass(frozen=True)
class _Volume:
    """Volume of Kodi.

    Attributes:
        percent: Level from 0 to 100.
        muted: True without sound.
    """

    percent: int
    muted: bool

    @classmethod
    def read(cls) -> _Volume | None:
        """Return the volume of Kodi now, None when Kodi does not tell it."""
        found = kodi.request("Application.GetProperties", {"properties": ["volume", "muted"]}).get("result")
        return cls(found["volume"], found["muted"]) if found else None

    def amplitude(self) -> float:
        """Return the amplitude of the sound at this level, from 0 to 1, as Kodi computes it."""
        return round(10 ** ((self.percent / 100 - 1) * VOLUME_RANGE / 20), 4) if self.percent else 0.0

    def text(self) -> str:
        """Return the volume as it is shown to the user."""
        return "\U0001f507" if self.muted else f"\U0001f50a {self.percent}%"


class _Silence:
    """Keeps Kodi away from the sound card, which it may keep for itself, while the browser plays."""

    def __init__(self) -> None:
        """Begin the silence, also in place of the previous playback."""
        self._home = xbmcgui.Window(kodi.HOME_WINDOW_ID)
        self._owner = uuid.uuid4().hex
        self._home.setProperty(SILENCE_PROPERTY, self._owner)
        xbmc.audioSuspend()

    def end(self) -> None:
        """Give the sound card back to Kodi, unless it is already done or another playback has begun its own silence."""
        if self._home.getProperty(SILENCE_PROPERTY) == self._owner:
            self._home.clearProperty(SILENCE_PROPERTY)
            xbmc.audioResume()


class _BlackVideo(xbmc.Player):
    """The black video played by Kodi, and what the user does on it from Kodi.

    Kodi gives the events while the script waits. Build it before Kodi starts the video.
    """

    def __init__(self) -> None:
        """Start to listen to the player."""
        super().__init__()
        self._starts = 0
        self._is_ready = False
        self._was_full_screen = False
        self._skipped = 0.0
        self.paused: bool | None = None

    def onPlayBackStarted(self) -> None:
        """Count the videos started: the second one is another video, maybe the same file for another page."""
        self._starts += 1

    def onAVStarted(self) -> None:
        """Remember that the player accepts commands."""
        self._is_ready = True

    def onPlayBackPaused(self) -> None:
        """Remember a pause to repeat in the browser."""
        self.paused = True

    def onPlayBackResumed(self) -> None:
        """Remember the end of a pause to repeat in the browser."""
        self.paused = False

    def onPlayBackSeek(self, time: int, seekOffset: int) -> None:  # noqa: N803 - Kodi API names
        """Remember a jump to repeat in the browser, unless it is the return to the resting position.

        Args:
            time: New position in milliseconds.
            seekOffset: Length of the jump in milliseconds.
        """
        if time != RESTING_SECONDS * 1000:
            self._skipped += seekOffset / 1000

    def is_started(self) -> bool:
        """Tell whether Kodi has started the black video."""
        return self._starts > 0

    def is_over(self) -> bool:
        """Tell whether the user has stopped the black video or has started something else."""
        return self.is_started() and (self._starts > 1 or not self.isPlaying())

    def is_left(self) -> bool:
        """Tell whether the user has left the black video with "back": Kodi goes on playing it in a small window."""
        if not self.is_started() or xbmc.getCondVisibility("System.ScreenSaverActive"):
            return False
        is_full_screen = xbmc.getCondVisibility("VideoPlayer.IsFullscreen")
        has_left = self._was_full_screen and not is_full_screen
        self._was_full_screen = is_full_screen
        return has_left

    def stop_if_ours(self) -> None:
        """Stop the black video, waiting for its start when Kodi is still opening it, but not what the user has started after it.

        Call it before anything that takes time: the events of Kodi arrive only while the script waits for it.
        """
        deadline = time.monotonic() + STOP_TIMEOUT_SECONDS
        while not self._starts and time.monotonic() < deadline:
            xbmc.sleep(int(POLL_SECONDS * 1000))
        if self._starts == 1 and self.isPlaying():
            self.stop()

    def set_paused(self, paused: bool) -> None:
        """Pause the black video or play it again.

        Args:
            paused: True to pause it.
        """
        if self._is_ready and self.isPlaying() and xbmc.getCondVisibility("Player.Paused") != paused:
            self.pause()

    def rest(self) -> None:
        """Bring the black video back to its resting position when it has moved away from it."""
        if self._is_ready and self.isPlaying() and abs(self.getTime() - RESTING_SECONDS) > RESTING_MARGIN_SECONDS:
            self.seekTime(RESTING_SECONDS)

    def take_paused(self) -> bool | None:
        """Return the pause (True) or its end (False) asked on Kodi since the last call, None when nothing was asked."""
        paused, self.paused = self.paused, None
        return paused

    def take_skipped(self) -> float:
        """Return the seconds skipped on Kodi since the last call, negative when the user went back."""
        skipped, self._skipped = self._skipped, 0.0
        return skipped


class _Playback:
    """Keeps the browser and the black video of Kodi together until one of the two is stopped."""

    def __init__(self, video: _BlackVideo, browser: Browser, silence: _Silence, is_live: bool, page_script: str) -> None:
        """Prepare the playback.

        Args:
            video: The black video.
            browser: The browser, already open.
            silence: The silence of Kodi, to end with the playback.
            is_live: True when the user cannot skip.
            page_script: JavaScript to run once in the page when its video has started.
        """
        self._video = video
        self._browser = browser
        self._silence = silence
        skip_keys = () if is_live else (*SKIP_KEYS, *BIG_STEP_KEYS)
        self._keys = win32.HotKeys((*STOP_KEYS, *PAUSE_KEYS, *MUTE_KEYS, *skip_keys), VOLUME_KEYS)
        self._volume = _Volume.read()
        self._is_live = is_live
        self._page_script = page_script
        self._is_paused = False
        self._has_started = False
        self._opened_at = self._video_seen_at = time.monotonic()
        self._page_read_at = float("-inf")

    def run(self, kodi_window: int) -> bool:
        """Follow the playback until its end, then close the browser and show Kodi.

        Args:
            kodi_window: Handle of the window of Kodi.

        Returns:
            False when the page or Kodi did not start the video.
        """
        monitor = xbmc.Monitor()
        is_in_front = True
        is_failed = is_kodi_over = False
        try:
            while not monitor.waitForAbort(POLL_SECONDS):
                if self._video.is_over():
                    is_kodi_over = True
                    break
                if not self._browser.is_open():
                    is_failed = not self._browser.has_window()
                    break
                if self._video.is_left():
                    break
                is_in_front = self._browser.is_in_front()
                # In another window the keys belong to the user
                self._keys.register(is_in_front)
                if self._obey_keys() or self._has_ended():
                    break
                self._obey_kodi()
                self._follow_volume()
                is_failed = self._is_late()
                if is_failed:
                    kodi.log_warning("The video did not start in the browser")
                    break
        finally:
            self._keys.register(False)
            # While the browser closes the user may start another video, which must be left alone and needs its sound
            must_stop = not is_kodi_over and not monitor.abortRequested()
            if must_stop and self._video.is_started():
                self._video.stop_if_ours()
                must_stop = False
            self._silence.end()
            self._browser.close()
        if must_stop:
            self._video.stop_if_ours()
        if is_in_front and not monitor.abortRequested():
            win32.bring_to_front(kodi_window)
        return not is_failed

    def _obey_keys(self) -> bool:
        """Do what the keys pressed on the browser ask: True when the playback must stop."""
        for key in self._keys.pressed():
            if key in STOP_KEYS:
                return True
            if key in PAUSE_KEYS:
                self._set_paused(not self._is_paused)
                self._video.set_paused(self._is_paused)
            elif key in MUTE_KEYS or key in VOLUME_KEYS:
                xbmc.executebuiltin(f"Action({MUTE_KEYS.get(key) or VOLUME_KEYS[key]})")
            elif key in BIG_STEP_KEYS:
                self._browser.skip_big_step(BIG_STEP_KEYS[key])
            else:
                self._browser.skip(SKIP_KEYS[key])
        return False

    def _obey_kodi(self) -> None:
        """Repeat in the browser the pauses and the jumps asked on the black video, then bring it back to its place."""
        paused = self._video.take_paused()
        if paused is not None and paused != self._is_paused:
            self._set_paused(paused)
        skipped = self._video.take_skipped()
        if skipped and not self._is_live:
            self._browser.skip(skipped)
        self._video.rest()

    def _follow_volume(self) -> None:
        """Give the page the volume of Kodi, and show it, when it has changed."""
        volume = _Volume.read()
        if volume is not None and volume != self._volume:
            self._volume = volume
            self._set_volume()
            self._browser.show_text(volume.text())

    def _set_volume(self) -> None:
        """Give the page the volume of Kodi."""
        if self._volume is not None:
            self._browser.set_volume(self._volume.amplitude(), self._volume.muted)

    def _set_paused(self, paused: bool) -> None:
        """Pause the page or play it again."""
        self._is_paused = paused
        if paused:
            self._browser.pause()
        else:
            self._browser.resume()

    def _has_ended(self) -> bool:
        """Read the state of the page once in a while, and give it the volume: True when its video has ended or is no longer there."""
        now = time.monotonic()
        # More often before the start, or the film would be heard for a moment at the volume of the page
        if now - self._page_read_at < (PAGE_POLL_SECONDS if self._has_started else POLL_SECONDS) or not self._browser.has_page():
            return False
        self._page_read_at = now
        page_video = self._browser.video()
        if page_video is None or page_video.ended:
            return self._has_started and now - self._video_seen_at > VIDEO_MISSING_TIMEOUT_SECONDS
        self._video_seen_at = now
        self._set_volume()
        if not self._has_started and not page_video.paused and page_video.time > 0:
            kodi.log_info("The video started in the browser after %.1f seconds", now - self._opened_at)
            self._has_started = True
            if self._volume is not None and (self._volume.muted or not self._volume.percent):
                # Or the user would look for the fault elsewhere
                self._browser.show_text(self._volume.text())
            if self._page_script:
                self._browser.run(self._page_script)
        if self._has_started and page_video.paused != self._is_paused:
            # The user has paused it in the page, or the page has started after a pause asked too early
            self._is_paused = page_video.paused
            self._video.set_paused(page_video.paused)
        return False

    def _is_late(self) -> bool:
        """Tell whether the page or Kodi should have started the video by now."""
        waited = time.monotonic() - self._opened_at
        return (not self._has_started and waited > PAGE_START_TIMEOUT_SECONDS) or (not self._video.is_started() and waited > KODI_START_TIMEOUT_SECONDS)
