# B-Ease Studio
# Copyright 2025 Nisai
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful, but
# WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
# General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program. If not, see <http://www.gnu.org/licenses/>.

import ctypes as c
from ctypes import wintypes as w
from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache
import os
import threading


_GW_HWNDNEXT, _GW_HWNDPREV, _GW_OWNER = 2, 3, 4
_SWP_NOSIZE, _SWP_NOMOVE = 0x0001, 0x0002
_WS_DISABLED = 0x08000000
_GWLP_USERDATA = -21
_WS_VISIBLE, _WS_CHILD = 0x10000000, 0x40000000
_WS_MINIMIZE, _WS_MAXIMIZE = 0x20000000, 0x01000000
_WS_EX_TOPMOST = 0x00000008
_SWP_NOZORDER, _SWP_NOACTIVATE, _SWP_NOOWNERZORDER = 0x0004, 0x0010, 0x0200


class _WindowInfo(c.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("rcWindow", w.RECT), ("rcClient", w.RECT),
        ("dwStyle", w.DWORD), ("dwExStyle", w.DWORD), ("dwWindowStatus", w.DWORD),
        ("cxWindowBorders", w.UINT), ("cyWindowBorders", w.UINT),
        ("atomWindowType", w.WORD), ("wCreatorVersion", w.WORD),
    ]


class _MonitorInfo(c.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT),
        ("dwFlags", w.DWORD),
    ]


@lru_cache(maxsize=1)
def _bindings():
    user = c.WinDLL("user32")
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)

    def bind(name, result, *args):
        fn = getattr(user, name)
        fn.restype, fn.argtypes = result, args

    bind("EnumThreadWindows", w.BOOL, w.DWORD, callback, w.LPARAM)
    bind("GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
    bind("GetForegroundWindow", w.HWND)
    bind("GetFocus", w.HWND)
    bind("GetCapture", w.HWND)
    bind("GetWindow", w.HWND, w.HWND, w.UINT)
    bind("GetWindowLongPtrW", c.c_ssize_t, w.HWND, c.c_int)
    bind("GetWindowInfo", w.BOOL, w.HWND, c.POINTER(_WindowInfo))
    bind("GetClassNameW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
    bind("GetCursorPos", w.BOOL, w.LPPOINT)
    bind("MonitorFromPoint", w.HMONITOR, w.POINT, w.DWORD)
    bind("MonitorFromWindow", w.HMONITOR, w.HWND, w.DWORD)
    bind("GetMonitorInfoW", w.BOOL, w.HMONITOR, c.POINTER(_MonitorInfo))
    with suppress(AttributeError):
        bind("GetDpiForWindow", w.UINT, w.HWND)
        bind("AdjustWindowRectExForDpi", w.BOOL, w.LPRECT, w.DWORD, w.BOOL, w.DWORD, w.UINT)
    bind("SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
    bind("SetWindowTextW", w.BOOL, w.HWND, w.LPCWSTR)
    return user, callback


def _ghost_windows(user, callback, thread):
    handles = set()

    @callback
    def collect(hwnd, _):
        handles.add(hwnd)
        return True

    if not user.EnumThreadWindows(thread, collect, 0):
        raise OSError("Window enumeration failed")
    ghost = set()
    name = c.create_unicode_buffer(256)
    for hwnd in handles:
        if not user.GetClassNameW(hwnd, name, len(name)):
            raise OSError("Unknown window class")
        if name.value == "GHOST_WindowClass":
            ghost.add(hwnd)
    return ghost


def _is_local_ghost(user, hwnd, thread):
    pid = w.DWORD()
    name = c.create_unicode_buffer(256)
    return (
        user.GetWindowThreadProcessId(hwnd, c.byref(pid)) == thread
        and pid.value == os.getpid()
        and user.GetClassNameW(hwnd, name, len(name))
        and name.value == "GHOST_WindowClass"
    )


def _match(user, hwnd, window, thread):
    info = _WindowInfo(cbSize=c.sizeof(_WindowInfo))
    if (not _is_local_ghost(user, hwnd, thread)
            or not user.GetWindowInfo(hwnd, c.byref(info))
            or not info.dwStyle & _WS_VISIBLE
            or info.dwStyle & (_WS_CHILD | _WS_MINIMIZE)
            or info.dwExStyle & _WS_EX_TOPMOST):
        return None
    rect = info.rcClient
    if (min(window.width, window.height) <= 0
            or (rect.right - rect.left, rect.bottom - rect.top) != (window.width, window.height)):
        return None
    return info


@dataclass(frozen=True)
class _Window:
    hwnd: int
    ghost: int
    rna: int
    screen: int
    uid: int
    size: tuple


@dataclass(frozen=True)
class _Snapshot:
    thread: int
    handles: frozenset
    main: _Window
    source: _Window


@dataclass
class _Siblings:
    snapshot: _Snapshot
    child_ghost: int
    armed: bool = True


def _identify(user, handles, thread, windows, window, owner):


    size = window.width, window.height
    peers = [w for w in windows if w.parent == window.parent and (w.width, w.height) == size]
    if peers != [window] or min(size) <= 0 or window.screen.is_temporary:
        return None
    matches = [h for h in handles if (user.GetWindow(h, _GW_OWNER) or None) == owner
               and _match(user, h, window, thread)]
    if len(matches) != 1:
        return None
    hwnd = matches[0]


    ghost = user.GetWindowLongPtrW(hwnd, _GWLP_USERDATA)
    if not ghost:
        return None
    screen = window.screen
    return _Window(hwnd, ghost, window.as_pointer(), screen.as_pointer(),
                   getattr(screen, "session_uid", 0), size)


def _snapshot(user, handles, thread, parent, windows):
    root = parent.parent if parent.parent is not None else parent
    if root.parent is not None:
        return None
    main = _identify(user, handles, thread, windows, root, None)
    if main is None:
        return None
    source = main
    if parent != root:
        source = _identify(user, handles, thread, windows, parent, main.hwnd)
        if source is None or source.ghost == main.ghost:
            return None
    return _Snapshot(thread, frozenset(handles), main, source)


def prepare(parent_window, windows):
    user, callback = _bindings()
    thread = threading.get_native_id()
    handles = _ghost_windows(user, callback, thread)
    snapshot = _snapshot(user, handles, thread, parent_window, windows)
    if snapshot is None:
        return None


    foreground = user.GetForegroundWindow()
    if foreground in handles and foreground != snapshot.source.hwnd:
        return None
    return snapshot


def _placement(user, owner, child, info, width, height):
    point = w.POINT()
    monitor = _MonitorInfo(cbSize=c.sizeof(_MonitorInfo))
    if not user.GetCursorPos(c.byref(point)):
        return None
    target = user.MonitorFromPoint(point, 0)
    if not target or not user.GetMonitorInfoW(target, c.byref(monitor)):
        return None

    dpi = next((user.GetDpiForWindow(hwnd) for hwnd in (child, owner)
                if user.MonitorFromWindow(hwnd, 0) == target), 0)
    if not dpi:
        return None
    rect = w.RECT(0, 0, (width * dpi + 48) // 96, (height * dpi + 48) // 96)
    if not user.AdjustWindowRectExForDpi(
            c.byref(rect), info.dwStyle, False, info.dwExStyle, dpi):
        return None
    work = monitor.rcWork
    cx = min(rect.right - rect.left, work.right - work.left)
    cy = min(rect.bottom - rect.top, work.bottom - work.top)
    if min(cx, cy) <= 0:
        return None
    x = max(work.left, min(point.x, work.right - cx))
    y = max(work.top, min(point.y, work.bottom - cy))
    return x, y, cx, cy


def attach(snapshot, parent_window, child_window, width, height, title, *, windows):
    thread = snapshot.thread
    if threading.get_native_id() != thread:
        return None
    user, callback = _bindings()
    handles = _ghost_windows(user, callback, thread)
    added = handles - snapshot.handles
    if len(added) != 1 or snapshot.handles - handles:
        return None
    if _snapshot(user, snapshot.handles, thread, parent_window, windows) != snapshot:
        return None
    main, source = snapshot.main, snapshot.source
    child = added.pop()
    info = _match(user, child, child_window, thread)
    if not info or info.dwStyle & _WS_MAXIMIZE:
        return None
    ghost = user.GetWindowLongPtrW(child, _GWLP_USERDATA)
    if not ghost or ghost in (source.ghost, main.ghost):
        return None


    if child_window.parent == parent_window:
        owner = source.hwnd
    elif child_window.parent == parent_window.parent and source != main:
        owner = main.hwnd
    else:
        return None

    expected = [(main.hwnd, main.ghost, None), (child, ghost, owner)]
    if source != main:
        expected.append((source.hwnd, source.ghost, main.hwnd))

    def intact():
        return all(
            _is_local_ghost(user, hwnd, thread)
            and user.GetWindowLongPtrW(hwnd, _GWLP_USERDATA) == identity
            and (user.GetWindow(hwnd, _GW_OWNER) or None) == expected_owner
            for hwnd, identity, expected_owner in expected
        )

    if not intact():
        return None

    focus = user.GetFocus()
    if focus in (source.hwnd, child) and user.GetForegroundWindow() == focus:
        with suppress(Exception):
            bounds = _placement(user, source.hwnd, child, info, width, height)
            if bounds and intact():
                flags = _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_NOOWNERZORDER
                user.SetWindowPos(child, None, *bounds, flags)
        with suppress(Exception):
            if intact():
                user.SetWindowTextW(child, title)
    if intact():
        siblings = _Siblings(snapshot, ghost) if source != main and owner == main.hwnd else None
        return child, siblings


def restore_sibling_order(pair, child, source_window, child_window, windows):

    snapshot = pair.snapshot
    thread = snapshot.thread
    if threading.get_native_id() != thread:
        return False
    user, _ = _bindings()
    main, source = snapshot.main, snapshot.source
    editor = source.hwnd
    if not pair.armed:


        pair.armed = user.GetWindow(editor, _GW_HWNDPREV) == child
        return False
    if (user.GetForegroundWindow() != editor or user.GetFocus() != editor
            or user.GetWindow(child, _GW_HWNDPREV) != editor):
        return False
    root = windows.get(main.rna)
    if (root is None or root.parent is not None or source_window.parent != root
            or child_window.parent != root):
        return False


    for identity, window in ((main, root), (source, source_window)):
        screen = window.screen
        if (window.as_pointer() != identity.rna or screen is None
                or screen.is_temporary or not screen.as_pointer()
                or (identity.uid and not getattr(screen, "session_uid", 0))):
            return False
    for hwnd, ghost, window, owner in (
        (main.hwnd, main.ghost, root, None),
        (editor, source.ghost, source_window, main.hwnd),
        (child, pair.child_ghost, child_window, main.hwnd),
    ):
        info = _match(user, hwnd, window, thread)
        if (not info or info.dwStyle & _WS_DISABLED
                or user.GetWindowLongPtrW(hwnd, _GWLP_USERDATA) != ghost
                or (user.GetWindow(hwnd, _GW_OWNER) or None) != owner):
            return False
    if (user.GetWindow(editor, _GW_HWNDNEXT) != child
            or user.GetWindow(child, _GW_HWNDPREV) != editor
            or user.GetCapture() or user.GetFocus() != editor
            or user.GetForegroundWindow() != editor):
        return False


    pair.armed = False
    flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_NOOWNERZORDER
    if not user.SetWindowPos(editor, child, 0, 0, 0, 0, flags):
        return False
    pair.armed = user.GetWindow(editor, _GW_HWNDPREV) == child
    return pair.armed


def logical_size(handle, window):

    user, _ = _bindings()
    info = _match(user, handle, window, threading.get_native_id())
    if not info or info.dwStyle & _WS_MAXIMIZE:
        return None
    dpi = user.GetDpiForWindow(handle)
    if not dpi:
        return None
    return tuple(round(n * 96 / dpi) for n in (window.width, window.height))


def detach(handle):

    return False
