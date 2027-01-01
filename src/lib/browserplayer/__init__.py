"""Browser Player: plays in the browser of the PC the web pages whose video Kodi cannot play.

The page opens full screen in Chrome or Edge, and the remote control goes on working as in Kodi. Everything that is not in
``__all__`` is private and can change at any version.

This module can be imported on every system. The rest of the package is imported only to play, because it needs Windows.
"""

from __future__ import annotations

from typing import Callable

import xbmc
import xbmcgui
import xbmcplugin

__all__ = ["is_supported", "play", "play_resolved"]


def is_supported() -> bool:
    """Tell whether this system can play in the browser: Windows, but not the Kodi of the Microsoft Store."""
    return bool(xbmc.getCondVisibility("System.Platform.Windows + !System.Platform.UWP"))


def play(page: str, start: Callable[[xbmcgui.ListItem], None], is_live: bool = False, page_script: str = "") -> bool:
    """Play a page in the browser and return when the playback is over.

    Args:
        page: Address of a page that starts its video by itself.
        start: Function that makes Kodi play the item it receives: a black video that stands for the page, so that the remote
            control apps and the PVR see a playback. A plugin calls ``xbmcplugin.setResolvedUrl``, or uses ``play_resolved``.
        is_live: True for a live channel, where the user cannot skip.
        page_script: JavaScript to run once in the page when its video has started, for example to choose the subtitles.

    Returns:
        False when nothing was given to ``start``, because the system is not supported or has neither Chrome nor Edge: in the
        second case the user has been told. True in every other case, also when the page did not start.
    """
    if not is_supported():
        from browserplayer import kodi  # noqa: PLC0415 - only the failures need it

        kodi.log_warning("This system cannot play in the browser: call is_supported() first")
        return False
    from browserplayer import player  # noqa: PLC0415 - the other systems may lack the ctypes that it needs

    return player.play(page, start, is_live, page_script)


def play_resolved(handle: int, page: str, is_live: bool = False, page_script: str = "") -> bool:
    """Play a page as the answer of a plugin to the item that Kodi asked to play.

    Args:
        handle: Handle of the plugin, ``int(sys.argv[1])``.
        page: See ``play``.
        is_live: See ``play``.
        page_script: See ``play``.

    Returns:
        See ``play``. When it is False, Kodi already knows that there is nothing to play.
    """
    is_played = play(page, lambda item: xbmcplugin.setResolvedUrl(handle, True, item), is_live, page_script)
    if not is_played:
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
    return is_played
