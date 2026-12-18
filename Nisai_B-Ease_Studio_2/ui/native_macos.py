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

from __future__ import annotations

import ctypes as C
import os
import sys
from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache

_MACHINE = os.uname().machine if sys.platform == "darwin" else None
ID, INT, UINT = C.c_void_p, C.c_long, C.c_ulong
BOOL = C.c_byte if _MACHINE == "x86_64" else C.c_bool


class Point(C.Structure):
    _fields_ = [("x", C.c_double), ("y", C.c_double)]


class Size(C.Structure):
    _fields_ = [("width", C.c_double), ("height", C.c_double)]


class Rect(C.Structure):
    _fields_ = [("origin", Point), ("size", Size)]

    def values(self):
        return self.origin.x, self.origin.y, self.size.width, self.size.height


@lru_cache(maxsize=1)
def _objc():
    if _MACHINE not in ("arm64", "x86_64") or C.sizeof(ID) != 8:
        raise RuntimeError("Unsupported AppKit ABI")
    lib = C.CDLL("/usr/lib/libobjc.A.dylib")
    for name in ("objc_getClass", "sel_registerName"):
        fn = getattr(lib, name)
        fn.argtypes = [C.c_char_p]
        fn.restype = ID
    return lib


def _class(name):
    cls = _objc().objc_getClass(name.encode("ascii"))
    if not cls:
        raise RuntimeError(name)
    return cls


@lru_cache(maxsize=64)
def _signature(name, result, args):
    lib = _objc()
    sel = lib.sel_registerName(name.encode("ascii"))

    stret = _MACHINE == "x86_64" and result is Rect
    symbol = "objc_msgSend_stret" if stret else "objc_msgSend"
    fn = C.CFUNCTYPE(result, ID, ID, *args)((symbol, lib))
    return fn, sel


def _send(obj, name, result=ID, args=(), *values):
    if not obj:
        raise RuntimeError(name)
    fn, sel = _signature(name, result, args)
    return fn(obj, sel, *values)


def _items(array):
    if array:
        for i in range(_send(array, "count", UINT)):
            yield _send(array, "objectAtIndex:", ID, (UINT,), i)


def _app():
    if not _send(_class("NSThread"), "isMainThread", BOOL):
        raise RuntimeError("AppKit main thread required")
    return _send(_class("NSApplication"), "sharedApplication")


def _number(window):
    return _send(window, "windowNumber", INT) if window else None


def _content(window):
    frame = _send(window, "frame", Rect)
    return _send(window, "contentRectForFrameRect:", Rect, (Rect,), frame)


def _windows(app):
    result = {}
    for win in _items(_send(app, "windows")):
        number = _number(win)
        if number > 0:
            if number in result:
                raise RuntimeError("Duplicate window number")
            result[number] = win
    return result


def _matches(win, blender, *, position=False):
    if not win or not _send(win, "isVisible", BOOL) or _send(win, "level", INT) != 0:
        return False
    if not _send(win, "canBecomeKeyWindow", BOOL) or _send(win, "ignoresMouseEvents", BOOL):
        return False
    x, y, width, height = _content(win).values()
    return (
        abs(width - blender.width) < 1 and abs(height - blender.height) < 1
        and (not position or (abs(x - blender.x) < 1 and abs(y - blender.y) < 1))
    )


def _classes(win):
    return _send(win, "class"), _send(_send(win, "contentView"), "class")


def _frame(parent, child, origin, width, height):
    rect = Rect(Point(0, 0), Size(width, height))
    frame = _send(child, "frameRectForContentRect:", Rect, (Rect,), rect)
    screen = _send(parent, "screen")
    left, bottom, sw, sh = _send(screen, "visibleFrame", Rect).values()
    fw, fh = frame.size.width, frame.size.height
    if fw > sw or fh > sh:
        return None
    x, y = origin
    frame.origin.x = max(left, min(round(x), left + sw - fw))
    frame.origin.y = max(bottom, min(round(y) - fh, bottom + sh - fh))
    return frame


@dataclass(frozen=True)
class _Snapshot:
    numbers: frozenset
    parent: int
    restore_key: bool
    origin: tuple | None


def prepare(parent_window, windows):
    app = _app()
    native = _windows(app)


    matches = [w for w in native.values() if _matches(w, parent_window)]
    if not matches:
        return None
    peers = [w for w in windows if _matches(matches[0], w)]
    if parent_window not in peers or len(peers) != len(matches):
        return None
    parent = matches[0]
    if len(matches) > 1:


        remaining = set(matches)
        for peer in peers:
            exact = [w for w in matches if _matches(w, peer, position=True)]
            if len(exact) != 1 or exact[0] not in remaining:
                return None
            remaining.remove(exact[0])
            if peer == parent_window:
                parent = exact[0]
    active = bool(_send(app, "isActive", BOOL))
    if active and _send(app, "keyWindow") != parent:
        return None
    origin = None
    with suppress(Exception):
        mouse = _send(_class("NSEvent"), "mouseLocation", Point)
        origin = mouse.x, mouse.y
    return _Snapshot(frozenset(native), _number(parent), active, origin)


def attach(snapshot, parent_window, child_window, width, height, title):
    app = _app()
    native = _windows(app)
    new = native.keys() - snapshot.numbers
    if len(new) != 1 or snapshot.numbers - native.keys():
        return None
    parent = native[snapshot.parent]
    child = native[new.pop()]
    if not _matches(parent, parent_window) or not _matches(child, child_window):
        return None
    if any(_send(w, "parentWindow") or _send(w, "attachedSheet") for w in (child, parent)):
        return None
    if _classes(child) != _classes(parent):
        return None

    _send(parent, "addChildWindow:ordered:", None, (ID, INT), child, 1)
    if _send(child, "parentWindow") != parent:
        return None

    with suppress(Exception):
        if snapshot.origin is not None:
            frame = _frame(parent, child, snapshot.origin, width, height)
            if frame:
                _send(child, "setFrame:display:", None, (Rect, BOOL), frame, True)
    with suppress(Exception):
        label = _send(_class("NSString"), "stringWithUTF8String:", ID, (C.c_char_p,), title.encode())
        if label:
            _send(child, "setTitle:", None, (ID,), label)
    with suppress(Exception):
        if snapshot.restore_key and _send(app, "isActive", BOOL) and _send(app, "keyWindow") == child:
            _send(parent, "makeKeyWindow", None)
    if _send(child, "parentWindow") != parent:
        return None
    return snapshot.parent, _number(child)


def detach(numbers):
    native = _windows(_app())
    parent, child = (native.get(n) for n in numbers)
    if (not parent or not child or _send(child, "parentWindow") != parent
            or _classes(child) != _classes(parent)):
        return False
    _send(parent, "removeChildWindow:", None, (ID,), child)
    return not _send(child, "parentWindow")
