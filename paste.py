"""Optional Windows paste into the same foreground window. Never press Enter."""

import ctypes
import os
import sys


def target():
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = wintypes.HWND
    hwnd = user.GetForegroundWindow()
    pid = wintypes.DWORD()
    if hwnd:
        user.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        if pid.value and pid.value != os.getpid():
            return hwnd, pid.value


def shortcut(text):
    parts = [part.strip().upper() for part in text.split("+")]
    mods = {"CTRL": 17, "SHIFT": 16, "ALT": 18}
    key = parts[-1]
    if not text.strip():
        return ()
    if not all(part in mods for part in parts[:-1]):
        raise ValueError(text)
    if key in [f"F{i}" for i in range(1, 13)]:
        code = 111 + int(key[1:])
    elif (
        len(key) == 1
        and key in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        and len(parts) > 1
    ):
        code = ord(key)
    else:
        raise ValueError(text)
    return (*dict.fromkeys(mods[m] for m in parts[:-1]), code)


def chord(original, keys):
    if not original or target() != original or not keys:
        return False
    user = ctypes.windll.user32
    if any(user.GetAsyncKeyState(k) & 0x8000 for k in (16, 17, 18, 91, 92)):
        return False

    # Send the entire sequence together. INPUT is 40 bytes on Windows x64.
    class Input(ctypes.Structure):
        _fields_ = [
            ("kind", ctypes.c_uint32),
            ("pad", ctypes.c_uint32),
            ("vk", ctypes.c_uint16),
            ("scan", ctypes.c_uint16),
            ("flags", ctypes.c_uint32),
            ("rest", ctypes.c_ubyte * 24),
        ]

    seq = [Input(1, 0, k, 0, 0) for k in keys] + [
        Input(1, 0, k, 0, 2) for k in reversed(keys)
    ]
    events = (Input * len(seq))(*seq)
    return target() == original and user.SendInput(
        len(seq), events, ctypes.sizeof(Input)
    ) == len(seq)


def send(original):
    if not original or target() != original:
        return False
    name = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(ctypes.c_void_p(original[0]), name, len(name))
    keys = (17, 16, 86) if name.value == "CASCADIA_HOSTING_WINDOW_CLASS" else (17, 86)
    return chord(original, keys)


def focus_token(original):
    """Identify the focused native control without reading text or keystrokes."""
    if sys.platform != "win32" or not original or target() != original:
        return None
    from ctypes import wintypes as wt

    class Info(ctypes.Structure):
        _fields_ = [
            ("size", wt.DWORD),
            ("flags", wt.DWORD),
            ("active", wt.HWND),
            ("focus", wt.HWND),
            ("capture", wt.HWND),
            ("menu", wt.HWND),
            ("move", wt.HWND),
            ("caret", wt.HWND),
            ("rect", wt.RECT),
        ]

    info = Info()
    info.size = ctypes.sizeof(info)
    if (
        ctypes.windll.user32.GetGUIThreadInfo(0, ctypes.byref(info))
        and info.active == original[0]
        and not info.menu
    ):
        return info.focus
    return None
