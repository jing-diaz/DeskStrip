"""Windows top-level window switcher. No title history or remote access."""

import ctypes as ct
import os
import sys
from ctypes import wintypes as wt

import paste

NAMES = ("Codex", "T3 Code", "千问办公", "WorkBuddy")


def windows():
    result = {}
    if sys.platform != "win32":
        return result
    user = ct.windll.user32

    @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def collect(handle, _):
        hwnd = wt.HWND(handle)
        if user.IsWindowVisible(hwnd):
            cls = ct.create_unicode_buffer(128)
            user.GetClassNameW(hwnd, cls, len(cls))
            if cls.value == "#32770" or user.GetWindowLongW(hwnd, -20) & 0x80:
                return True
            pid = wt.DWORD()
            user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
            if pid.value and pid.value != os.getpid():
                title = ct.create_unicode_buffer(512)
                if user.GetWindowTextW(hwnd, title, 512):
                    result[handle, pid.value] = title.value
        return True

    user.EnumWindows(collect, 0)
    return result


def activate(key, title):
    if windows().get(key) != title:
        return False
    user = ct.windll.user32
    hwnd = wt.HWND(key[0])
    if user.IsIconic(hwnd):
        user.ShowWindow(hwnd, 9)
    user.SetForegroundWindow(hwnd)
    return paste.target() == key
