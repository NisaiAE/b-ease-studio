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

import os
import sys
import threading
from dataclasses import dataclass

_TITLE = "B-Ease Studio"


@dataclass
class _Token:
    pid: int
    manager: int
    parent: int
    windows: frozenset
    snapshot: object
    used: bool = False


@dataclass(frozen=True)
class _Attachment:
    pid: int
    manager: int
    parent: int
    child: int
    screen: int
    screen_uid: int
    native: object
    siblings: object = None


def requires_attachment():

    return sys.platform == "win32" or (
        sys.platform == "darwin" and os.uname().machine in ("arm64", "x86_64")
    )


def _backend():
    if threading.current_thread() is not threading.main_thread():
        return None
    import bpy
    if bpy.app.background or not requires_attachment():
        return None
    if sys.platform == "darwin":
        from . import native_macos
        return native_macos
    if sys.platform == "win32":
        from . import native_win32
        return native_win32
    return None


def _windows():
    import bpy
    manager = bpy.context.window_manager
    return manager.as_pointer(), {w.as_pointer(): w for w in manager.windows}


def _is_info(child, parent):


    return (
        child is not None and parent is not None and child.parent is not None
        and child.parent in (parent, parent.parent)
        and child.screen.is_temporary and len(child.screen.areas) == 1
        and child.screen.areas[0].type == "INFO"
    )


def prepare(parent_window):

    try:
        backend = _backend()
        if backend is None:
            return None
        manager, windows = _windows()
        parent = parent_window.as_pointer()
        if not parent or parent not in windows:
            return None
        snapshot = backend.prepare(parent_window, windows.values())
        if snapshot is not None:
            return _Token(os.getpid(), manager, parent, frozenset(windows), snapshot)
    except Exception:
        return None


def attach(token, child_window, width, height):

    if not isinstance(token, _Token) or token.used or token.pid != os.getpid():
        return None
    token.used = True
    if any(type(n) is not int or not 0 < n < 32768 for n in (width, height)):
        return None
    try:
        backend = _backend()
        if backend is None:
            return None
        manager, windows = _windows()
        child = child_window.as_pointer()
        parent = windows.get(token.parent)
        if (manager != token.manager or not child or child in token.windows
                or windows.keys() != token.windows | {child}
                or not _is_info(child_window, parent)):
            return None
        screen = child_window.screen
        screen_id = screen.as_pointer()
        uid = getattr(screen, "session_uid", 0)
        options = {}
        if sys.platform == "win32":


            options["windows"] = tuple(w for ptr, w in windows.items() if ptr != child)
        native = backend.attach(token.snapshot, parent, child_window, width, height, _TITLE, **options)
        if native is not None:
            siblings = None
            if sys.platform == "win32":
                native, siblings = native
            return _Attachment(token.pid, manager, token.parent, child, screen_id, uid,
                               native, siblings)
    except Exception:
        return None


def logical_size(handle, window):

    if not isinstance(handle, _Attachment) or handle.pid != os.getpid():
        return None
    try:
        if (window.as_pointer() != handle.child
                or window.screen.as_pointer() != handle.screen
                or getattr(window.screen, "session_uid", 0) != handle.screen_uid):
            return None
        backend = _backend()
        if backend is not None and sys.platform == "win32":
            return backend.logical_size(handle.native, window)
    except Exception:
        return None


def restore_sibling_order(handle):

    if (sys.platform != "win32" or not isinstance(handle, _Attachment)
            or handle.siblings is None or handle.pid != os.getpid()):
        return False
    try:
        backend = _backend()
        if backend is None:
            return False
        manager, windows = _windows()
        parent = windows.get(handle.parent)
        child = windows.get(handle.child)
        if (manager != handle.manager or not _is_info(child, parent)
                or child.screen.as_pointer() != handle.screen
                or getattr(child.screen, "session_uid", 0) != handle.screen_uid):
            return False
        return backend.restore_sibling_order(handle.siblings, handle.native, parent, child, windows)
    except Exception:
        return False


def detach(handle):

    if not isinstance(handle, _Attachment) or handle.pid != os.getpid():
        return False
    try:
        backend = _backend()
        if backend is None:
            return False
        manager, windows = _windows()
        child = windows.get(handle.child)
        if (manager != handle.manager or not _is_info(child, windows.get(handle.parent))
                or child.screen.as_pointer() != handle.screen
                or getattr(child.screen, "session_uid", 0) != handle.screen_uid):
            return False
        return backend.detach(handle.native)
    except Exception:
        return False
