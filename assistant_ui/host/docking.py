"""Keep the Windows companion aligned with Sublime's visible frame."""

import ctypes
from ctypes import wintypes

import win32api
import win32con as flags
import win32gui as gui

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DOCK_GAP = 2


def visible_edges(handle, outer):
    """Exclude invisible Windows resize borders from the horizontal bounds."""
    frame = wintypes.RECT()
    result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(handle),
        DWMWA_EXTENDED_FRAME_BOUNDS,
        ctypes.byref(frame),
        ctypes.sizeof(frame),
    )
    if result == 0 and outer[0] <= frame.left < frame.right <= outer[2]:
        return frame.left, frame.right
    return outer[0], outer[2]


def work_area(handle):
    """Find the usable area on the editor's current monitor."""
    monitor = win32api.MonitorFromWindow(handle, flags.MONITOR_DEFAULTTONEAREST)
    return win32api.GetMonitorInfo(monitor)["Work"]


def position(handle, rect):
    """Move without stealing focus or changing the stacking order."""
    left, top, right, bottom = rect
    gui.SetWindowPos(
        handle,
        0,
        left,
        top,
        right - left,
        bottom - top,
        flags.SWP_NOACTIVATE | flags.SWP_NOZORDER,
    )


class Dock:
    """Track the editor's outer frame without changing Sublime's group layout."""

    def __init__(self, editor, panel):
        self.editor = editor
        self.panel = panel
        self.original = self.resized = None
        self.active = self.hidden = False

    def attach(self):
        """Use spare room first. Shrink the editor only when necessary."""
        left, top, right, bottom = gui.GetWindowRect(self.editor)
        x, y, edge, base = work_area(self.editor)
        saved = gui.GetWindowPlacement(self.editor)
        maximized = saved[1] == flags.SW_SHOWMAXIMIZED
        if maximized:
            left, top, right, bottom = x, y, edge, base
        width = min(720, max(420, int((edge - x) * 0.40)))
        if edge - left < 940 or bottom - top < 520:
            return
        if maximized or edge - right < width:
            self.original = saved
            if maximized:
                gui.ShowWindow(self.editor, flags.SW_RESTORE)
            position(self.editor, (left, top, max(left + 520, edge - width), bottom))
            self.resized = gui.GetWindowRect(self.editor)
        self.width = width
        self.active = True
        self.follow()

    def follow(self):
        """Follow moves and minimization. Yield if the user maximizes either window."""
        if not self.active:
            return
        if gui.IsIconic(self.editor):
            if not self.hidden:
                gui.ShowWindow(self.panel, flags.SW_HIDE)
                self.hidden = True
            return
        if self.hidden:
            gui.ShowWindow(self.panel, flags.SW_SHOWNOACTIVATE)
            self.hidden = False
        if any(
            gui.GetWindowPlacement(h)[1] == flags.SW_SHOWMAXIMIZED
            for h in (self.editor, self.panel)
        ):
            self.detach()
            return
        if gui.IsIconic(self.panel):
            return
        editor = gui.GetWindowRect(self.editor)
        _, top, right, bottom = editor
        edge = work_area(self.editor)[2]
        if edge - right < 360:
            self.detach()
            return
        panel = gui.GetWindowRect(self.panel)
        editor_right = visible_edges(self.editor, editor)[1]
        panel_inset = visible_edges(self.panel, panel)[0] - panel[0]
        # Keep the far edge fixed and reclaim only the hidden border space.
        left = min(right, editor_right + DOCK_GAP - panel_inset)
        target = (left, top, min(edge, right + self.width), bottom)
        if panel != target:
            position(self.panel, target)

    def detach(self):
        """Never undo a manual move or resize made while docked."""
        self.active = False
        if self.original and gui.IsWindow(self.editor):
            if gui.GetWindowRect(self.editor) == self.resized:
                gui.SetWindowPlacement(self.editor, self.original)
        self.original = self.resized = None
