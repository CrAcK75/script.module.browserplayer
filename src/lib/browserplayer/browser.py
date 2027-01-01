"""A browser started by this addon to play the video of a page: full screen, with a profile of its own."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import time
from dataclasses import dataclass
from typing import Any

from browserplayer import kodi, win32
from browserplayer.devtools import PageConnection

# File of the profile with the port and the path of the DevTools protocol, written by the browser when it is ready
PORT_FILE_NAME = "DevToolsActivePort"
# File that the browser keeps in the profile while it is open
LOCK_FILE_NAME = "lockfile"
PROFILE_TIMEOUT_SECONDS = 5
CLOSE_TIMEOUT_SECONDS = 3
POLL_SECONDS = 0.05
OPTIONS = (
    "--no-first-run",
    "--no-default-browser-check",
    "--hide-crash-restore-bubble",
    # The videos start without a click
    "--autoplay-policy=no-user-gesture-required",
    # The first one would take the keys of the remote control for the browser, the others would only fill the profile
    "--disable-features=HardwareMediaKeyHandling,OptimizationHints,OptimizationGuideModelDownloading",
    "--disable-default-apps",
    "--disable-extensions",
    f"--disk-cache-size={50 * 1024 * 1024}",
    "--remote-debugging-port=0",
    "--kiosk",
)
# The video that is playing or, when none is, the longest one: the others are previews or advertisements
VIDEO_SCRIPT = """(() => {
    const videos = [...document.querySelectorAll("video")].filter(video => video.readyState > 0);
    const video = videos.find(video => !video.paused && !video.ended) || videos.sort((a, b) => b.duration - a.duration || 0)[0];
    return %s;
})()"""
READ_VIDEO = VIDEO_SCRIPT % "video ? {paused: video.paused, ended: video.ended, time: video.currentTime} : null"
PAUSE_VIDEO = VIDEO_SCRIPT % "video && video.pause()"
RESUME_VIDEO = VIDEO_SCRIPT % "video && void video.play()"
# Not beyond the end: a jump too long would close the film
SKIP_VIDEO = VIDEO_SCRIPT % "video && void (video.currentTime = Math.max(0, Math.min(video.currentTime + (%s), Math.max(video.currentTime, video.duration - 5))))"
# The big step of Kodi: 10 minutes, or a tenth of the video when it is short
BIG_STEP = "%d * (video.duration > 1200 ? 600 : video.duration / 10)"
# Not for the other videos: a preview without sound must stay so
SET_VOLUME = VIDEO_SCRIPT % "video && void (video.volume = %s, video.muted = %s)"
# Kodi is covered, and so is its volume bar. A popover is shown also over a video that the page itself has made full screen
SHOW_TEXT = """(text => {
    const id = "browserplayer-text";
    document.getElementById(id)?.remove();
    const label = document.createElement("div");
    label.id = id;
    label.popover = "manual";
    label.textContent = text;
    label.style.cssText = `position:fixed;inset:5vh 5vw auto auto;margin:0;padding:0;border:0;background:none;overflow:visible;pointer-events:none;
        color:#fff;font:7vh 'Segoe UI',sans-serif;text-shadow:0 0 1vh #000`;
    document.body.append(label);
    label.showPopover();
    setTimeout(() => label.remove(), 2000);
})(%s)"""


@dataclass(frozen=True)
class Video:
    """State of the video of the page.

    Attributes:
        paused: True when it is not playing.
        ended: True when it has reached its end.
        time: Position in seconds.
    """

    paused: bool
    ended: bool
    time: float


class Browser:
    """The browser window that plays a page. Close it always, also after an error."""

    def __init__(self, executable: str, profile: str, url: str, screen: tuple[int, int, int, int]) -> None:
        """Open a page full screen.

        Args:
            executable: Path of Chrome or Edge.
            profile: Folder of the profile, kept from one time to the other and never shared with the browser of the user.
            url: Address of the page.
            screen: Rectangle of the screen to cover, from ``win32.screen_rectangle``.

        Raises:
            OSError: If the program does not start.
        """
        self._profile = profile
        self._screen = screen
        self._page: PageConnection | None = None
        self._window = 0
        self._group: win32.ProcessGroup | None = None
        self._wait_for_profile()
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(profile, PORT_FILE_NAME))
        position = f"--window-position={screen[0]},{screen[1]}"
        nothing = subprocess.DEVNULL
        self._process = subprocess.Popen([executable, f"--user-data-dir={profile}", *OPTIONS, position, url], stdin=nothing, stdout=nothing, stderr=nothing)
        try:
            self._group = win32.ProcessGroup(self._process.pid)
        except OSError as error:
            kodi.log_warning("The browser will not be closed if Kodi crashes: %s", error)

    def is_open(self) -> bool:
        """Tell whether the browser is running: the user can close it too."""
        return self._process.poll() is None

    def has_window(self) -> bool:
        """Tell whether the window has ever appeared: without it, a browser that is no longer open has failed."""
        return bool(self._window)

    def is_in_front(self) -> bool:
        """Tell whether the browser is in the foreground, and the first time that its window appears bring it there, on its screen."""
        if not self._window:
            self._window = win32.process_window(self._process.pid)
            if self._window:
                win32.cover_screen(self._window, self._screen)
                if win32.foreground_process() != self._process.pid:
                    win32.bring_to_front(self._window)
        return win32.foreground_process() == self._process.pid

    def has_page(self) -> bool:
        """Tell whether the page can be read, connecting to it when it is needed."""
        if self._page is None:
            try:
                with open(os.path.join(self._profile, PORT_FILE_NAME), encoding="ascii") as port_file:
                    port, path = port_file.read().split()
                self._page = PageConnection(int(port), path)
            except (OSError, ValueError):
                # Not ready yet: the file is missing, half written, or the page has not been created
                return False
        return True

    def video(self) -> Video | None:
        """Return the state of the video of the page, None when there is none or the page does not answer."""
        state = self.run(READ_VIDEO)
        return Video(**state) if state else None

    def pause(self) -> None:
        """Pause the video."""
        self.run(PAUSE_VIDEO)

    def resume(self) -> None:
        """Play the video again after a pause."""
        self.run(RESUME_VIDEO)

    def skip(self, seconds: float) -> None:
        """Move the video.

        Args:
            seconds: Seconds to skip, negative to go back.
        """
        self.run(SKIP_VIDEO % seconds)

    def skip_big_step(self, direction: int) -> None:
        """Move the video by the big step of Kodi.

        Args:
            direction: 1 to go on, -1 to go back.
        """
        self.run(SKIP_VIDEO % (BIG_STEP % direction))

    def set_volume(self, volume: float, muted: bool) -> None:
        """Set the volume of the video of the page; repeat it once in a while, because a new video starts with its own.

        Args:
            volume: Amplitude of the sound, from 0 to 1.
            muted: True without sound.
        """
        self.run(SET_VOLUME % (volume, json.dumps(muted)))

    def show_text(self, text: str) -> None:
        """Show a text over the page for two seconds.

        Args:
            text: The text.
        """
        self.run(SHOW_TEXT % json.dumps(text))

    def run(self, script: str) -> Any:
        """Run JavaScript in the page.

        Args:
            script: Expression whose value can be written in JSON.

        Returns:
            The value, None when the page does not answer: the next call connects again.
        """
        if not self.has_page() or self._page is None:
            return None
        try:
            return self._page.evaluate(script)
        except (OSError, ValueError) as error:
            kodi.log_debug("The page does not answer: %s", error)
            self._disconnect()
            return None

    def close(self) -> None:
        """Close the browser; when it does not do it in time, end its processes."""
        if self.is_open() and self.has_page() and self._page is not None:
            # The browser may close the connection before it answers
            with contextlib.suppress(OSError, ValueError):
                self._page.call("Browser.close")
            with contextlib.suppress(subprocess.TimeoutExpired):
                self._process.wait(CLOSE_TIMEOUT_SECONDS)
        self._disconnect()
        if self.is_open():
            kodi.log_warning("The browser did not close by itself")
            self._process.kill()
        if self._group is not None:
            self._group.close()

    def _disconnect(self) -> None:
        """Forget the connection to the page."""
        if self._page is not None:
            self._page.close()
            self._page = None

    def _wait_for_profile(self) -> None:
        """Wait until the browser of the previous video has left the profile, or it would open the page in place of the new one."""
        deadline = time.monotonic() + PROFILE_TIMEOUT_SECONDS
        while os.path.exists(os.path.join(self._profile, LOCK_FILE_NAME)) and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
