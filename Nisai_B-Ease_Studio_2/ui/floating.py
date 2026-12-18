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

from dataclasses import dataclass
import sys

import bpy

from ..constants import DEFAULT_SPLITTER_RATIO, DEFAULT_WINDOW_SIZE
from ..properties import BEaseGlobals, save_data
from . import native_window


def _one(items):
    matches = tuple(items)
    return matches[0] if len(matches) == 1 else None


def _windows():
    return tuple(bpy.context.window_manager.windows)


def _main_region(area):
    return _one(region for region in area.regions if region.type == "WINDOW")


@dataclass(frozen=True)
class Location:


    window_ptr: int
    screen_ptr: int
    screen_uid: int
    area_ptr: int
    space_ptr: int
    region_ptr: int
    editor_type: str
    mode: str

    @classmethod
    def capture(cls, window, area):
        space = area.spaces.active
        region = _main_region(area)
        if region is None or space.type != area.type:
            raise RuntimeError("Could not identify the editor region")
        return cls(
            window.as_pointer(), window.screen.as_pointer(),
            getattr(window.screen, "session_uid", 0),
            area.as_pointer(), space.as_pointer(), region.as_pointer(),
            area.type, getattr(space, "mode", ""),
        )

    def matches(self, window, area, region):

        if not window or not area or not region:
            return False
        screen = window.screen
        return (
            window.as_pointer() == self.window_ptr
            and screen.as_pointer() == self.screen_ptr
            and getattr(screen, "session_uid", 0) == self.screen_uid
            and area.as_pointer() == self.area_ptr
            and area.type == self.editor_type
            and region.type == "WINDOW"
            and region.as_pointer() == self.region_ptr
            and area.spaces.active.as_pointer() == self.space_ptr
            and getattr(area.spaces.active, "mode", "") == self.mode
            and (self.editor_type != "INFO" or (
                screen.is_temporary and len(screen.areas) == 1
            ))
        )

    def resolve(self):

        window = _one(w for w in _windows() if w.as_pointer() == self.window_ptr)
        if window is None or window.screen is None:
            return None
        area = _one(
            a for a in window.screen.areas if a.as_pointer() == self.area_ptr
        )
        if area is None:
            return None
        region = _main_region(area)
        if not self.matches(window, area, region):
            return None

        return dict(window=window, area=area, region=region)


class InfoLogInUse(RuntimeError):
    pass


def _check_info_log_available(windows):
    if any(
        w.screen.is_temporary and any(a.type == "INFO" for a in w.screen.areas)
        for w in windows
    ):
        raise InfoLogInUse("Close the temporary Info Log first")


def _create_info_window():
    before = _windows()

    _check_info_log_available(before)
    pointers = {w.as_pointer() for w in before}
    result = bpy.ops.screen.info_log_show("INVOKE_DEFAULT")
    after = _windows()
    child = _one(w for w in after if w.as_pointer() not in pointers)
    if (
        "FINISHED" not in result
        or len(after) != len(before) + 1
        or child is None
        or not child.screen.is_temporary
        or len(child.screen.areas) != 1
        or child.screen.areas[0].type != "INFO"
    ):
        raise RuntimeError("Blender did not create a separate temporary Info Log")
    return child


@dataclass
class Session:
    source: Location
    child: Location
    attachment: object = None
    dock_requested: bool = False
    sidebar_ratio: float | None = None
    default_split: bool = False
    requested_size: tuple = ()
    last_size: tuple = ()
    _raw_size: tuple = ()

    @staticmethod
    def opening_layout():


        size = tuple(round(n) for n in BEaseGlobals.window_size)
        default = BEaseGlobals.floating_default_split
        if BEaseGlobals.splitter_ratio[0] != DEFAULT_SPLITTER_RATIO[0]:
            return size, False
        if (default is None and BEaseGlobals.window_size == DEFAULT_WINDOW_SIZE
                and BEaseGlobals.splitter_ratio == DEFAULT_SPLITTER_RATIO):
            return (400, 400), True
        return size, bool(default)

    @property
    def split(self):


        if self.default_split:
            return 2 / 3
        left, right = BEaseGlobals.splitter_ratio
        return left / (left + right)

    def sample_size(self, window, *, drawing=False):

        if self.attachment is None or (drawing and sys.platform != "darwin"):
            return
        raw = window.width, window.height
        if raw == self._raw_size or min(raw) <= 0:
            return
        self._raw_size = raw

        size = raw if sys.platform == "darwin" else native_window.logical_size(
            self.attachment, window
        )
        if size and min(size) > 0:
            self.last_size = size

    def release_splitter(self, window):


        self.default_split = False
        self.sidebar_ratio = None
        if self.attachment is not None:
            self.sample_size(window)
            self.requested_size = self.last_size or self.requested_size
            BEaseGlobals.window_size = list(self.requested_size)

    def save_resize(self):

        target = self.child.resolve()
        if target is not None:
            self.sample_size(target["window"])
        size = self.last_size
        if not size or size == self.requested_size:
            return
        BEaseGlobals.window_size = list(size)

        if BEaseGlobals.splitter_ratio[0] == DEFAULT_SPLITTER_RATIO[0]:
            BEaseGlobals.floating_default_split = self.default_split
        save_data()

    @classmethod
    def open(cls, context):
        source = Location.capture(context.window, context.area)
        if source.resolve() is None:
            raise RuntimeError("The original editor is unavailable")

        _check_info_log_available(_windows())
        token = native_window.prepare(context.window)
        if token is None and native_window.requires_attachment():
            raise RuntimeError("Could not identify the source Blender window")
        child = _create_info_window()
        area = child.screen.areas[0]
        try:
            location = Location.capture(child, area)
        except Exception:

            with bpy.context.temp_override(window=child):
                bpy.ops.wm.window_close()
            raise
        session = cls(source, location)
        try:
            session.requested_size, session.default_split = cls.opening_layout()
            with bpy.context.temp_override(window=child, area=area):
                area.spaces.active.show_region_header = False
            if token is not None:
                session.attachment = native_window.attach(
                    token, child, *session.requested_size
                )
                if session.attachment is None:
                    raise RuntimeError("Could not keep B-Ease above the source window")
            return session
        except Exception:
            session.close()
            raise

    def close(self):
        if self.attachment is not None:
            native_window.detach(self.attachment)
            self.attachment = None


        target = self.child.resolve()
        if target is not None:
            with bpy.context.temp_override(window=target["window"]):
                if "FINISHED" not in bpy.ops.wm.window_close():
                    raise RuntimeError("Blender could not close the B-Ease window")
