"""What the module needs from Kodi: its own texts, folders and log, and the JSON-RPC requests."""

from __future__ import annotations

import json
import os
from typing import Any

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON_ID = "script.module.browserplayer"
HOME_WINDOW_ID = 10000


def tell(string_id: int) -> None:
    """Show a message of this addon until the user closes it.

    Args:
        string_id: Id of the localized text.
    """
    addon = xbmcaddon.Addon(ADDON_ID)
    xbmcgui.Dialog().ok(addon.getAddonInfo("name"), addon.getLocalizedString(string_id))


def black_video_path() -> str:
    """Return the path of the video that Kodi plays while the browser covers it."""
    return os.path.join(xbmcaddon.Addon(ADDON_ID).getAddonInfo("path"), "resources", "black.avi")


def profile_path() -> str:
    """Return the folder of the profile of the browser, one for every addon that plays with this module."""
    folder = xbmcvfs.translatePath(f"special://profile/addon_data/{ADDON_ID}/browser")
    os.makedirs(folder, exist_ok=True)
    return folder


def request(method: str, params: dict[str, Any]) -> dict[str, Any]:
    """Send a JSON-RPC request to Kodi and return its whole answer, with ``result`` or ``error``.

    Args:
        method: Name of the method.
        params: Parameters of the method.
    """
    return json.loads(xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})))


def log_debug(text: str, *values: object) -> None:
    """Write to the log of Kodi what helps to find a fault.

    Args:
        text: English text with the placeholders of the ``%`` operator.
        *values: Values of the placeholders.
    """
    _log(text, values, xbmc.LOGDEBUG)


def log_info(text: str, *values: object) -> None:
    """Write to the log of Kodi what the module does. See ``log_debug`` for the arguments."""
    _log(text, values, xbmc.LOGINFO)


def log_warning(text: str, *values: object) -> None:
    """Write to the log of Kodi something unexpected that the module can bear. See ``log_debug`` for the arguments."""
    _log(text, values, xbmc.LOGWARNING)


def log_error(text: str, *values: object) -> None:
    """Write to the log of Kodi a failure. See ``log_debug`` for the arguments."""
    _log(text, values, xbmc.LOGERROR)


def _log(text: str, values: tuple[object, ...], level: int) -> None:
    """Write a text to the log of Kodi with the id of this addon."""
    xbmc.log(f"[{ADDON_ID}] {text % values if values else text}", level)
