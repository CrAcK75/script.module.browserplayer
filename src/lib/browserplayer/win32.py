"""Windows functions needed to play in the browser: installed browsers, windows, keys and processes.

The module can be imported on every system; only ``browser_path()`` can be called outside Windows.
"""

from __future__ import annotations

import ctypes
import functools
import os
import sys
from collections.abc import Iterable
from ctypes import wintypes
from typing import Any

# In order of preference
BROWSER_FILE_NAMES = ("chrome.exe", "msedge.exe")
APP_PATHS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"

MONITOR_DEFAULT_TO_NEAREST = 2
SHOW_RESTORE = 9
KEEP_Z_ORDER_AND_FOCUS = 0x0004 | 0x0010
HOTKEY_MESSAGE = 0x0312
REMOVE_MESSAGE = 1
NO_REPEAT = 0x4000
JOB_EXTENDED_LIMITS = 9
KILL_ON_JOB_CLOSE = 0x2000
PROCESS_SET_QUOTA_AND_TERMINATE = 0x0100 | 0x0001


class _BasicLimits(ctypes.Structure):
    """JOBOBJECT_BASIC_LIMIT_INFORMATION."""

    _fields_ = (
        ("per_process_user_time", ctypes.c_int64),
        ("per_job_user_time", ctypes.c_int64),
        ("limit_flags", ctypes.c_uint32),
        ("minimum_working_set", ctypes.c_size_t),
        ("maximum_working_set", ctypes.c_size_t),
        ("active_processes", ctypes.c_uint32),
        ("affinity", ctypes.c_size_t),
        ("priority_class", ctypes.c_uint32),
        ("scheduling_class", ctypes.c_uint32),
    )


class _ExtendedLimits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION."""

    _fields_ = (
        ("basic", _BasicLimits),
        ("io_counters", ctypes.c_uint64 * 6),
        ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t),
        ("peak_job_memory", ctypes.c_size_t),
    )


class _MonitorInfo(ctypes.Structure):
    """MONITORINFO."""

    _fields_ = (("size", wintypes.DWORD), ("screen", wintypes.RECT), ("work_area", wintypes.RECT), ("flags", wintypes.DWORD))


@functools.lru_cache(maxsize=None)
def _user32() -> Any:
    """Return user32.dll with the types of the functions that take or give a handle, which has 64 bits."""
    library = ctypes.WinDLL("user32")
    library.GetForegroundWindow.restype = wintypes.HWND
    library.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    library.IsWindowVisible.argtypes = (wintypes.HWND,)
    library.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    library.IsIconic.argtypes = (wintypes.HWND,)
    library.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    library.SetForegroundWindow.argtypes = (wintypes.HWND,)
    library.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
    library.MonitorFromWindow.restype = wintypes.HANDLE
    library.GetMonitorInfoW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_MonitorInfo))
    library.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint)
    library.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_uint, ctypes.c_uint)
    library.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
    library.PeekMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)
    return library


@functools.lru_cache(maxsize=None)
def _kernel32() -> Any:
    """Return kernel32.dll with the types of the functions that take or give a handle, which has 64 bits."""
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    library.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    library.CreateJobObjectW.restype = wintypes.HANDLE
    library.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    library.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    library.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    library.OpenProcess.restype = wintypes.HANDLE
    library.CloseHandle.argtypes = (wintypes.HANDLE,)
    return library


def browser_path() -> str:
    """Return the path of Google Chrome or, when it is missing, of Microsoft Edge.

    Returns:
        The path of the program, empty when there is neither of them or the system is not Windows.
    """
    if sys.platform != "win32":
        return ""
    import winreg  # noqa: PLC0415 - it exists only on Windows

    for file_name in BROWSER_FILE_NAMES:
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = winreg.QueryValue(root, rf"{APP_PATHS_KEY}\{file_name}").strip('"')
            except OSError:
                continue
            if os.path.isfile(path):
                return path
    return ""


def process_window(process_id: int) -> int:
    """Return the main window of a process: the first visible one with a title.

    Args:
        process_id: Id of the process.

    Returns:
        The handle of the window, 0 when there is none.
    """
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(window: int, _: int) -> bool:
        if _window_process(window) == process_id and _user32().IsWindowVisible(window) and _user32().GetWindowTextLengthW(window):
            found.append(window)
        return not found

    _user32().EnumWindows(look, 0)
    return found[0] if found else 0


def foreground_process() -> int:
    """Return the id of the process whose window is in the foreground, 0 when there is none."""
    window = _user32().GetForegroundWindow()
    return _window_process(window) if window else 0


def _window_process(window: int) -> int:
    """Return the id of the process of a window."""
    process_id = wintypes.DWORD()
    _user32().GetWindowThreadProcessId(window, ctypes.byref(process_id))
    return process_id.value


def bring_to_front(window: int) -> None:
    """Bring a window to the foreground, restoring it when it is minimized.

    Args:
        window: Handle of the window.
    """
    if _user32().IsIconic(window):
        _user32().ShowWindow(window, SHOW_RESTORE)
    # Windows lets only the process of the last input change the foreground window: this input does nothing
    _user32().mouse_event(0, 0, 0, 0, 0)
    _user32().SetForegroundWindow(window)


def screen_rectangle(window: int) -> tuple[int, int, int, int]:
    """Return left, top, right and bottom of the screen that shows a window.

    Args:
        window: Handle of the window.
    """
    info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
    _user32().GetMonitorInfoW(_user32().MonitorFromWindow(window, MONITOR_DEFAULT_TO_NEAREST), ctypes.byref(info))
    screen = info.screen
    return screen.left, screen.top, screen.right, screen.bottom


def cover_screen(window: int, screen: tuple[int, int, int, int]) -> None:
    """Move a window over a whole screen, unless that screen already shows it.

    Args:
        window: Handle of the window.
        screen: Rectangle returned by ``screen_rectangle``.
    """
    if screen_rectangle(window) != screen:
        left, top, right, bottom = screen
        _user32().SetWindowPos(window, None, left, top, right - left, bottom - top, KEEP_Z_ORDER_AND_FOCUS)


class HotKeys:
    """Keys that this thread receives whatever window is in the foreground, taken away from every other program.

    Every method must be called by the same thread.
    """

    def __init__(self, keys: Iterable[tuple[int, int]], repeated: Iterable[tuple[int, int]] = ()) -> None:
        """Prepare the keys, without registering them.

        Args:
            keys: Virtual key code and modifiers (``MOD_`` constants of Windows) of each key, received once even if it is held down.
            repeated: Other keys, received many times while they are held down.
        """
        once = tuple(keys)
        self._keys = (*once, *repeated)
        self._flags = tuple(NO_REPEAT if index < len(once) else 0 for index in range(len(self._keys)))
        self._registered: list[int] = []

    def register(self, enabled: bool) -> None:
        """Take the keys, or give them back to the other programs; nothing happens when it is already so.

        Args:
            enabled: True to receive the keys. A key already taken by another program is left to it.
        """
        if enabled and not self._registered:
            self._registered = [index for index, (key, modifiers) in enumerate(self._keys) if _user32().RegisterHotKey(None, index, modifiers | self._flags[index], key)]
        elif not enabled:
            for index in self._registered:
                _user32().UnregisterHotKey(None, index)
            self._registered = []

    def pressed(self) -> list[tuple[int, int]]:
        """Return the keys pressed since the last call, in order."""
        found = []
        message = wintypes.MSG()
        while _user32().PeekMessageW(ctypes.byref(message), None, HOTKEY_MESSAGE, HOTKEY_MESSAGE, REMOVE_MESSAGE):
            found.append(self._keys[message.wParam])
        return found


class ProcessGroup:
    """Group of a process and of those that it starts, closed by Windows together with this process, even if it crashes."""

    def __init__(self, process_id: int) -> None:
        """Put a process in a new group.

        Args:
            process_id: Id of a process just started.

        Raises:
            OSError: If Windows refuses.
        """
        self._job = _kernel32().CreateJobObjectW(None, None)
        limits = _ExtendedLimits()
        limits.basic.limit_flags = KILL_ON_JOB_CLOSE
        process = _kernel32().OpenProcess(PROCESS_SET_QUOTA_AND_TERMINATE, False, process_id)
        is_ready = (
            self._job
            and process
            and _kernel32().SetInformationJobObject(self._job, JOB_EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits))
            and _kernel32().AssignProcessToJobObject(self._job, process)
        )
        error = ctypes.get_last_error()
        if process:
            _kernel32().CloseHandle(process)
        if not is_ready:
            self.close()
            raise ctypes.WinError(error)

    def close(self) -> None:
        """End every process of the group that is still running."""
        if self._job:
            _kernel32().CloseHandle(self._job)
            self._job = None
