import json
import math
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import psutil
from PySide6.QtCore import QEvent, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCursor,
    QPixmap,
    QTransform,
)
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMenu, QWidget

import agents
import dashboard
import paste
import profiles
import touch
import voice
from agenda_ui import Schedule
from device import Quake, hid, packet


def screens():
    return [
        (
            s,
            round(s.size().width() * s.devicePixelRatio()),
            round(s.size().height() * s.devicePixelRatio()),
        )
        for s in app.screens()
    ]


def display_target():
    others = [(s, w, h) for s, w, h in screens() if s != app.primaryScreen()]
    panels = [
        s for s, w, h in others if "QUAKE" in (s.model() + " " + s.name()).upper()
    ]
    if not panels:
        panels = [
            s
            for s, w, h in others
            if (max(w, h), min(w, h)) in ((1920, 480), (2880, 720))
        ]
    return panels[0] if len(panels) == 1 else None


def diagnose():
    report = {"screens": [(s.name(), s.model(), w, h) for s, w, h in screens()]}
    try:
        report["inputs"] = voice.inputs()
    except Exception as e:  # noqa: BLE001 - isolate optional audio backends
        report["audio_error"] = str(e)
    report["hid"] = [
        {
            k: d.get(k)
            for k in (
                "product_string",
                "usage_page",
                "usage",
                "vendor_id",
                "product_id",
            )
        }
        for d in hid.enumerate()
        if d["vendor_id"] in (0x5012, 0x4158, 0x712)
        or "quake" in str(d.get("product_string")).lower()
    ]
    data = json.dumps(report, ensure_ascii=False, indent=2)
    Path("diagnostics.json").write_text(data, encoding="utf-8")
    print(data)


mint = "#72e4c2"
ink = "#101a20"
paper = "#faf6e9"
dim = "#a1b7b9"
orange = "#ffab69"


class Desk(QWidget):
    result = Signal(str, str)
    forecast = Signal(str, object)

    def __init__(self, preview=False):
        super().__init__()
        self.setWindowTitle("DeskStrip  ·  右键设置")
        self.resize(1152, 288)
        self.settings = QSettings("DeskStrip", "Panel")
        self.flipped = self.settings.value("flipped", False, type=bool)
        self.auto = self.settings.value("knobAuto", True, type=bool)
        self.dial_index = None
        self.dial_key = None
        self.dial_count = 0
        self.profile_rows = profiles.load(self.settings)
        self.agent_page = 0
        self.paste_mode = 0
        self.apply_profiles()
        self.mic = self.settings.value("mic", "")
        self.mic_id = self.settings.value("index", -1, type=int)
        self.hw = Quake()
        self.touch_reader = touch.Reader()
        self.calibration = json.loads(self.settings.value("touchMap", "[]"))
        self.last_touch = -1.0
        self.setAttribute(Qt.WA_AcceptTouchEvents)
        self.preview = preview
        self.gesture = touch.Gesture(dashboard.volume)
        self.native = touch.Gesture(dashboard.volume)
        self.chosen = {}
        self.tasks = {}
        self.city = self.settings.value("weatherCity", "")
        self.weather_text = "点击设置天气"
        self.weather_details = ()
        self.weather_due = 0
        self.forecast.connect(self.weather_done)
        self.last_panel = None
        self.page = 2
        self.bindings = {}
        self.items = {}
        self.groups = [[] for _ in self.profiles]
        self.foreground = None
        self.route = "仅剪贴板"
        self.destination = None
        self.original_title = None
        self.cpu = deque(maxlen=60)
        self.levels = deque([0] * 36, maxlen=36)
        self.remaining = 1500
        self.end = None
        self.warm = None
        self.last_frame = 0
        self.stream = None
        self.busy = False
        self.message = ""
        self.last_press = -1.0
        self.hold_mode = self.settings.value("holdMode", True, type=bool)
        self.hold_active = False
        self.hold_since = None
        self.volume_until = 0
        self.double_candidate = False
        self.draft = ""
        self.confirm_after = 0
        self.confirm_until = 0
        self.submit_mode = 0
        self.submit_focus = None
        self.record_focus = None
        self.guard_until = 0
        self.confirm_name = ""
        self.result.connect(self.finish)
        self.schedule = Schedule(self)
        self.sample()
        self.clock = QTimer(self, timeout=self.sample)
        self.clock.start(1000)
        self.timer = QTimer(self, timeout=self.tick)
        self.timer.start(50)
        if preview:
            self.hw.status = "预览模式"

    def refresh_sound(self):
        self.output_muted = dashboard.output_muted()
        self.update()

    def sample(self):
        self.schedule.tick()
        self.output_muted = dashboard.output_muted()
        if self.warm and not self.warm.device.active:
            if self.stream:
                self.cancel_recording()
            self.set_fast(False)
            self.message = "麦克风断开 · 极速已关闭"
        self.cpu.append(psutil.cpu_percent())
        self.mem = psutil.virtual_memory().percent
        if not self.preview:
            if self.city and time.monotonic() >= self.weather_due:
                self.fetch_weather()
            self.read_tasks()
            self.refresh_agents()
            target = display_target()
            if target is not self.last_panel:
                old = self.last_panel
                self.last_panel = target
                if target is not None:
                    self.full(target)
                elif old is not None and self.isFullScreen():
                    self.showNormal()
                    self.resize(1152, 288)
        if self.end:
            self.remaining = max(0, math.ceil(self.end - time.monotonic()))
            if not self.remaining:
                self.end = None
                QApplication.beep()
        self.update()

    def clear_dial(self):
        self.dial_index = None
        self.dial_key = None

    def refresh_agents(self):
        self.items = agents.windows()
        self.bindings = {
            i: (k, title)
            for i, (k, title) in self.bindings.items()
            if self.items.get(k) == title
        }
        self.groups = profiles.classify(
            self.items, {i: k for i, (k, _) in self.bindings.items()}, self.profiles
        )
        self.foreground = paste.target()
        if self.dial_index is not None:
            group = self.groups[self.dial_index]
            if self.dial_key not in group and not (
                self.stream or self.busy or self.draft
            ):
                self.dial_key = (
                    self.foreground
                    if self.foreground in group
                    else (group[0] if group else None)
                )
        if not self.stream and not self.busy:
            self.route = self.route_name(self.foreground)
            if self.dial_index is not None and (
                not self.dial_key
                or self.dial_key != self.foreground
                or self.dial_key not in self.groups[self.dial_index]
            ):
                self.route = "选中 · " + self.profiles[self.dial_index]["name"]

    def route_name(self, key):
        if self.auto and key in self.items:
            for i, keys in enumerate(self.groups):
                if key in keys and self.profiles[i]["mode"] != 3:
                    return "粘贴 → " + self.profiles[i]["name"]
        return "仅剪贴板"

    def switch_agent(self, i, manual=False):
        self.clear_dial()
        self.refresh_agents()
        if manual:
            self.bind_program(i)
            return
        if not self.groups[i] and self.profiles[i]["launch"]:
            if not profiles.launch(self.profiles[i]["launch"]):
                self.message = "启动失败，请检查配置"
                QTimer.singleShot(4000, self.clear_message)
            return
        keys = self.groups[i]
        if len(keys) == 1:
            self.choose_window(i, keys[0], False, self.items[keys[0]])
            return
        m = QMenu(self)
        m.addAction(
            ("选择窗口 · " if keys else "手动关联 · ") + self.profiles[i]["name"]
        ).setEnabled(False)
        m.addAction("永久绑定应用 EXE…", lambda: self.bind_program(i))
        m.addSeparator()
        for key in keys or self.items:
            m.addAction(
                self.items[key][:80].replace("&", "&&"),
                lambda checked=False, k=key, t=self.items[key]: self.choose_window(
                    i, k, True, t
                ),
            )
        if not self.items:
            m.addAction("请先打开应用").setEnabled(False)
        m.exec(QCursor.pos())
        m.deleteLater()

    def bind_program(self, i):
        if self.stream or self.busy or self.draft:
            return
        row = self.profiles[i]
        editor = profiles.Editor(None, row)
        profiles.themed(editor)
        editor.move(
            app.primaryScreen().availableGeometry().center() - editor.rect().center()
        )
        if not editor.exec():
            return
        if any(
            other is not row
            and other["name"].casefold() == editor.row["name"].casefold()
            for other in self.profile_rows
        ) or (len(self.profiles) == 1 and editor.row["hidden"]):
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(
                self, "无法保存", "请使用不同名称并至少保留一个可见项目。"
            )
            return
        row.update(editor.row)
        self.save_profiles()

    def save_profiles(self):
        self.settings.setValue(
            "agentProfiles", json.dumps(self.profile_rows, ensure_ascii=False)
        )
        self.settings.sync()
        self.bindings.clear()
        self.apply_profiles()
        self.refresh_agents()
        self.update()

    def choose_window(self, i, key, bind, title):
        if bind:
            self.bindings = {j: k for j, k in self.bindings.items() if k[0] != key}
            self.bindings[i] = (key, title)
        if not agents.activate(key, title):
            self.message = "请手动切换窗口"
            QTimer.singleShot(4000, self.clear_message)
        self.refresh_agents()
        self.update()

    def apply_profiles(self):
        self.clear_dial()
        self.profiles = [p for p in self.profile_rows if not p["hidden"]]
        self.focus_keys = [p["focus"] for p in self.profiles]
        self.icons = [
            QPixmap(p["icon"]).scaled(
                56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            if p["icon"] and Path(p["icon"]).is_file()
            else None
            for p in self.profiles
        ]
        self.page_count = max(1, (len(self.profiles) + 3) // 4)
        self.agent_page = min(self.agent_page, self.page_count - 1)

    def manage(self):
        if self.busy or self.stream:
            return
        dlg = profiles.Manager(self.profile_rows)
        dlg.move(app.primaryScreen().availableGeometry().center() - dlg.rect().center())
        if dlg.exec():
            self.profile_rows = dlg.rows
            self.save_profiles()

    def turn_agents(self, step):
        self.clear_dial()
        self.agent_page = (self.agent_page + step) % self.page_count
        self.update()

    def rotate_agent(self, step):
        if self.stream or self.busy:
            return
        self.refresh_agents()
        # Selection lives on the panel, independent of Windows foreground policy.
        self.guard_until = 0
        self.dial_count += 1
        current = self.dial_index
        if current is None:
            current = next(
                (
                    j
                    for j, g in enumerate(self.groups)
                    if self.foreground in g and j // 4 == self.agent_page
                ),
                None,
            )
        if current is None:
            start = self.agent_page * 4
            i = start if step > 0 else min(start + 4, len(self.profiles)) - 1
        else:
            i = (current + step) % len(self.profiles)
        group = self.groups[i]
        key = group[0] if group else None
        self.agent_page = i // 4
        self.dial_index, self.dial_key = i, key
        self.message = ""
        if key and key != self.foreground:
            agents.activate(key, self.items[key])
        self.refresh_agents()
        self.update()

    def disarm(self, note="已取消发送 · 保留文字"):
        if not self.draft:
            return
        self.draft = ""
        self.message = note
        self.destination = None
        QTimer.singleShot(3000, self.clear_message)
        self.update()

    def can_submit(self):
        return (
            self.auto
            and self.destination
            and self.submit_focus
            and time.monotonic() < self.confirm_until
            and paste.focus_token(self.destination) == self.submit_focus
            and app.clipboard().text() == self.draft
            and agents.windows().get(self.destination) == self.original_title
        )

    def confirm_send(self):
        if not self.draft or time.monotonic() < self.confirm_after:
            return
        if not self.can_submit():
            self.guard_until = time.monotonic() + 1.5
            self.disarm("目标已变 · 未发送")
            return
        keys = (17, 13) if self.submit_mode == 1 else (13,)
        ok = paste.chord(self.destination, keys)
        self.guard_until = time.monotonic() + 1.5
        self.disarm(
            ("已按 Ctrl+Enter" if self.submit_mode == 1 else "已按 Enter")
            if ok
            else "快捷键未送达"
        )
        self.double_candidate = False

    def knob_press(self):
        if self.draft:
            self.confirm_send()
            return
        if self.stream or self.busy:
            self.toggle()
            return
        self.refresh_agents()
        if self.dial_index is not None:
            i = self.dial_index
            key = self.dial_key
            if not key or key not in self.groups[i]:
                path = self.profiles[i]["launch"]
                if not self.groups[i] and path:
                    self.message = (
                        "启动后再按录音"
                        if profiles.launch(path)
                        else "启动失败，请检查配置"
                    )
                else:
                    self.message = "未匹配窗口，检查配置"
                QTimer.singleShot(3500, self.clear_message)
                return
            if key != self.foreground:
                agents.activate(key, self.items[key])
                self.refresh_agents()
            if key != self.foreground or key not in self.groups[i]:
                self.message = "未切到目标，已暂停"
                QTimer.singleShot(3500, self.clear_message)
                return
        if not self.auto:
            self.toggle()
            return
        key = self.foreground
        i = next((n for n, group in enumerate(self.groups) if key in group), None)
        if i is None:
            self.message = "请旋转选择 Agent"
            QTimer.singleShot(4000, self.clear_message)
            return
        title = self.items[key]
        self.agent_page = i // 4
        self.paste_mode = self.profiles[i]["mode"]
        self.submit_mode = profiles.submit_mode(self.profiles[i])
        self.confirm_name = self.profiles[i]["name"]
        if self.paste_mode == 3:
            self.toggle()
            return
        keys = paste.shortcut(self.focus_keys[i])
        if keys and not paste.chord(key, keys):
            self.message = "聚焦快捷键未送达"
            return
        self.toggle(expected=(key, title))

    def dictate_here(self):
        # A hold always follows the user's current caret. Never activate an app.
        self.clear_dial()
        self.guard_until = 0
        self.refresh_agents()
        key = self.foreground
        index = next((i for i, group in enumerate(self.groups) if key in group), None)
        self.paste_mode = 0
        self.submit_mode = 2
        self.confirm_name = "当前窗口"
        if index is not None:
            row = self.profiles[index]
            self.agent_page = index // 4
            self.paste_mode = row["mode"]
            self.submit_mode = profiles.submit_mode(row)
            self.confirm_name = row["name"]
        if not self.auto or self.paste_mode == 3 or not key or key not in self.items:
            self.toggle()
            return
        focus = paste.focus_token(key)
        if not focus:
            self.toggle()
            return
        self.toggle(expected=(key, self.items[key]), direct_focus=focus)

    def cancel_recording(self):
        stream, self.stream = self.stream, None
        self.hold_active = False
        self.destination = None
        if stream:
            try:
                stream.close()
            finally:
                self.chunks = []
        self.message = "已取消 · 未输入"
        QTimer.singleShot(3000, self.clear_message)
        self.update()

    def start_volume(self, now):
        if self.double_candidate and self.stream:
            self.cancel_recording()
        self.double_candidate = False
        self.volume_until = now + 5
        self.message = ""
        self.page = 2
        self.update()

    def dial_event(self, cmd, state, now):
        if cmd == 1:
            if self.stream:
                self.double_candidate = False
                dashboard.volume(2 if state == 1 else 0)
                return
            if self.busy or self.hold_since is not None:
                return
            self.double_candidate = False
            self.disarm()
            if now < self.volume_until or self.page != 2:
                dashboard.volume(2 if state == 1 else 0)
                if self.page == 2:
                    self.volume_until = now + 5
            else:
                self.rotate_agent(1 if state == 1 else -1)
            return
        if cmd != 2:
            return
        if state == 255:
            self.hold_since = None
            if self.hold_active and self.stream:
                self.hold_active = False
                self.last_press = now
                self.toggle()
            return
        if self.busy:
            return
        if state == 5:
            if self.hold_since is not None:
                return
            self.hold_since = now
            self.double_candidate = False
            self.volume_until = 0
            if self.draft:
                self.disarm()
            elif self.stream:
                self.cancel_recording()
            elif self.hold_mode:
                self.dictate_here()
                self.hold_active = self.stream is not None
            else:
                self.clear_dial()
                self.page = 0 if self.page == 2 else 2
                self.message = ""
            return
        if self.hold_since is not None:
            return
        if state == 2 and not self.stream and not self.draft:
            self.start_volume(now)
            return
        if state != 1:
            return
        if self.draft:
            if now - self.last_press >= 0.8 and now >= self.confirm_after:
                self.last_press = now
                self.confirm_send()
            return
        if now < self.guard_until:
            if self.guard_until - now > 1.5:
                self.message = "发送已取消 · 再按录音"
                self.guard_until = now + 0.8
            self.double_candidate = False
            return
        gap = now - self.last_press
        if gap < 0.8:
            if self.double_candidate and gap >= 0.12 and not self.draft:
                self.start_volume(now)
            return
        self.last_press = now
        self.double_candidate = False
        if now < self.volume_until:
            self.volume_until = 0
            return
        self.double_candidate = not self.stream and not self.draft
        self.knob_press()

    def tick(self):
        if (
            (self.stream or self.busy)
            and self.record_focus
            and self.destination
            and paste.focus_token(self.destination) != self.record_focus
        ):
            self.destination = None
            self.route = "焦点已变 · 仅复制"
            self.update()
        if self.draft and (
            time.monotonic() >= self.confirm_until
            or paste.focus_token(self.destination) != self.submit_focus
        ):
            self.guard_until = max(self.confirm_until, time.monotonic() + 1.5)
            self.disarm("焦点变化或超时 · 未发送")
        if self.volume_until and time.monotonic() >= self.volume_until:
            self.volume_until = 0
            self.update()
        if not self.preview:
            for cmd, state in self.hw.poll():
                if QApplication.activeModalWidget() or QApplication.activePopupWidget():
                    continue
                self.dial_event(cmd, state, time.monotonic())
                self.update()
            if (
                self.calibration
                and self.isFullScreen()
                and self.screen() == self.last_panel
            ):
                self.touch_reader.poll(self.hw.touch_reports)
                now = time.monotonic()
                if QApplication.activePopupWidget() or QApplication.activeModalWidget():
                    self.gesture.reset()
                else:
                    for point in self.touch_reader.contacts:
                        if point is None:
                            self.gesture.feed(None, now)
                            continue
                        x, y = touch.map_point(self.calibration, *point)
                        if self.flipped != self.settings.value(
                            "touchFlip", False, type=bool
                        ):
                            x, y = 1920 - x, 480 - y
                        self.gesture.feed((x, y), now)
                    self.handle_gesture(self.gesture.finish(now))
            if self.hold_since is not None and (
                not self.hw.ready
                or time.monotonic() - self.hold_since > (30 if self.hold_active else 3)
            ):
                self.hold_since = None
                if self.hold_active:
                    self.cancel_recording()
        if self.stream:
            if time.monotonic() - self.started >= 60:
                self.toggle()
            if time.monotonic() - self.last_frame >= 0.03:
                self.last_frame = time.monotonic()
                self.update()

    def focus(self):
        self.page = 0
        if self.end:
            self.remaining = max(0, math.ceil(self.end - time.monotonic()))
            self.end = None
        else:
            self.remaining = self.remaining or 1500
            self.end = time.monotonic() + self.remaining
        self.update()

    def audio(self, data):
        self.chunks.append(data)
        self.levels.append(
            min(1, max(map(abs, memoryview(data).cast("h")), default=0) / 3 / 2200)
        )

    def toggle(self, expected=None, direct_focus=None):
        if self.draft:
            self.disarm()
        self.volume_until = 0
        if self.busy:
            return
        if self.stream:
            self.hold_active = False
            self.double_candidate = False
            self.stream.stop()
            self.stream.close()
            self.stream = None
            self.busy = True
            self.message = "SenseVoice 转写中…"

            def run():
                try:
                    text = (
                        voice.recognize(b"".join(self.chunks), self.rate)
                        if self.chunks
                        else ""
                    )
                    self.result.emit(text, "")
                except Exception as e:  # noqa: BLE001 - isolate optional audio backends
                    self.result.emit("", str(e))
                finally:
                    self.chunks = []

            threading.Thread(target=run, daemon=True).start()
        else:
            try:
                devices = {self.mic_id: self.mic} if self.warm else voice.inputs()
                index = self.mic_id if devices.get(self.mic_id) == self.mic else None
                if index is None:
                    self.message = "右键选择麦克风" if devices else "未发现麦克风"
                    self.update()
                    return
                self.chunks = []
                self.refresh_agents()
                if expected and (
                    expected != (self.foreground, self.items.get(self.foreground))
                    or (not direct_focus and self.route == "仅剪贴板")
                    or (
                        direct_focus
                        and paste.focus_token(self.foreground) != direct_focus
                    )
                ):
                    self.message = "目标已变，请重新选择"
                    return
                self.record_focus = direct_focus
                if direct_focus:
                    self.route = "输入 → " + self.confirm_name
                self.destination = self.foreground if expected else None
                if not expected:
                    self.route = "仅剪贴板"
                self.original_title = self.items.get(self.destination)
                self.page = 2
                self.started = time.monotonic()
                self.stream, self.rate = (
                    self.warm.begin(self.audio)
                    if self.warm
                    else voice.capture(index, self.audio)
                )
                self.message = ""
            except Exception as e:  # noqa: BLE001 - isolate optional audio backends
                print(e)
                self.message = "麦克风不可用"
        self.update()

    def finish(self, text, error):
        self.busy = False
        if error:
            print(error)
        if text:
            app.clipboard().setText(text)
        focus = paste.focus_token(self.destination)
        sent = (
            text
            and self.auto
            and self.destination
            and (not self.record_focus or focus == self.record_focus)
            and agents.windows().get(self.destination) == self.original_title
            and app.clipboard().text() == text
            and (
                paste.send(self.destination)
                if not self.paste_mode
                else paste.chord(
                    self.destination, paste.shortcut(profiles.MODES[self.paste_mode])
                )
            )
        )
        if text and self.destination and self.submit_mode in (0, 1):
            self.guard_until = time.monotonic() + 30
        if (
            sent
            and self.submit_mode in (0, 1)
            and focus
            and paste.focus_token(self.destination) == focus
        ):
            self.guard_until = 0
            self.draft = text
            self.submit_focus = focus
            self.confirm_after = max(time.monotonic() + 0.45, self.last_press + 0.8)
            self.confirm_until = time.monotonic() + 30
            self.double_candidate = False
            self.page = 2
        self.message = (
            (("已请求粘贴 · " if sent else "已复制 · ") + text[:8])
            if text
            else ("识别失败" if error else "没听清，请重试")
        )
        QTimer.singleShot(12000, self.clear_message)
        self.update()

    def clear_message(self):
        if not self.busy:
            self.message = ""
            self.update()

    def full(self, s):
        self.showNormal()
        self.setScreen(s)
        self.move(s.geometry().topLeft())
        self.showFullScreen()

    def menu(self):
        m = QMenu(self)
        if not self.preview and display_target() is None:
            m.addAction("未找到独立的 Quake 副屏 · 检查 HDMI 和扩展模式").setEnabled(
                False
            )
        for s, w, h in screens():
            m.addAction(
                f"全屏  {s.model()} {s.name()}  {w} × {h}",
                lambda checked=False, s=s: self.full(s),
            )
        m.addAction("窗口模式", self.showNormal)
        if self.calibration:
            m.addAction("关闭专用触摸映射", self.disable_touch)
        m.addAction("画面翻转 180°  (R)", self.flip)
        fast = m.addAction("极速语音模式 · 本次运行麦克风常开（回录 0.8 秒）")
        fast.setCheckable(True)
        fast.setChecked(bool(self.warm))
        fast.setEnabled(not self.stream and not self.busy and not self.preview)
        fast.toggled.connect(self.set_fast)
        sub = m.addMenu("选择麦克风")
        sub.setEnabled(not self.stream)
        try:
            for i, name in voice.inputs().items():
                hint = "（候选）" if "usb pnp audio" in name.lower() else ""
                a = sub.addAction(
                    f"{i}  {name}{hint}",
                    lambda checked=False, name=name, i=i: self.select(name, i),
                )
                a.setCheckable(True)
                a.setChecked(name == self.mic and i == self.mic_id)
        except Exception as e:  # noqa: BLE001 - isolate optional audio backends
            sub.addAction(str(e)).setEnabled(False)
        if sub.isEmpty():
            sub.addAction("无录音设备").setEnabled(False)
        if sys.platform == "win32":
            m.addAction("清除本次窗口关联", self.bindings.clear)
            m.addAction("管理 Agent", self.manage)
            a = m.addAction("旋钮录音后自动输入到前台 Agent")
            a.setCheckable(True)
            a.setChecked(self.auto)
            a.toggled.connect(self.set_auto)
        hold = m.addAction("长按输入到当前窗口")
        hold.setCheckable(True)
        hold.setChecked(self.hold_mode)
        hold.setEnabled(not self.stream and not self.busy)
        hold.toggled.connect(self.set_hold_mode)
        if self.hw.ready:
            lights = m.addMenu("氛围灯（实验）")
            for mode in range(4):
                lights.addAction(
                    f"灯效 {mode}" if mode else "关灯",
                    lambda checked=False, v=mode: self.setting(6, v),
                )
            for value in (60, 150, 240):
                m.addAction(
                    f"屏幕亮度  {round(value / 255 * 100)}%",
                    lambda checked=False, v=value: self.setting(5, v),
                )
        m.addAction("重置 25 分钟", self.reset)
        m.addAction("退出", self.close)
        m.exec(QCursor.pos())
        m.deleteLater()

    def set_hold_mode(self, enabled):
        self.hold_mode = enabled
        self.settings.setValue("holdMode", enabled)

    def set_auto(self, enabled):
        self.auto = enabled
        self.settings.setValue("knobAuto", enabled)
        self.refresh_agents()

    def setting(self, cmd, v):
        try:
            if self.hw.ready:
                self.hw.port.write(packet(1, cmd, v))
        except OSError:
            self.hw.close()

    def reset(self):
        self.end = None
        self.remaining = 1500
        self.update()

    def set_fast(self, enabled):
        if self.stream or bool(self.warm) == enabled:
            return
        if enabled:
            try:
                if not self.mic or voice.inputs().get(self.mic_id) != self.mic:
                    self.message = "请先选择麦克风"
                else:
                    self.warm = voice.WarmMic(self.mic_id)
                    self.timer.setTimerType(Qt.PreciseTimer)
                    self.timer.start(10)
                    threading.Thread(target=voice.preload, daemon=True).start()
                    self.message = ""
            except Exception as exc:  # noqa: BLE001 - isolate optional audio backend
                print(exc)
                self.message = "极速语音启动失败"
        else:
            warm, self.warm = self.warm, None
            self.timer.start(50)
            try:
                warm.shutdown()
            except Exception as exc:  # noqa: BLE001 - isolate optional audio backend
                print(exc)
            self.message = ""
        self.update()

    def select(self, name, index):
        if self.stream:
            return
        if self.warm:
            self.set_fast(False)
        self.mic_id = index
        self.settings.setValue("index", index)
        self.mic = name
        self.settings.setValue("mic", name)
        self.message = "麦克风已选择"
        self.update()

    def keyPressEvent(self, e):
        if e.isAutoRepeat():
            return
        self.disarm()
        k = e.key()
        if k == Qt.Key_Escape:
            self.showNormal()
        elif k == Qt.Key_Space:
            self.toggle()
        elif k in (Qt.Key_Left, Qt.Key_Right):
            self.page = (self.page + (1 if k == Qt.Key_Right else -1)) % 3
        elif Qt.Key_1 <= k <= Qt.Key_4:
            self.page = 2
            index = self.agent_page * 4 + k - Qt.Key_1
            if index < len(self.profiles):
                self.switch_agent(index)
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown):
            self.turn_agents(1 if k == Qt.Key_PageDown else -1)
        elif k == Qt.Key_Return:
            self.focus()
        elif k == Qt.Key_R:
            self.flip()
        elif k == Qt.Key_M:
            self.menu()
        self.update()

    def flip(self):
        self.flipped = not self.flipped
        self.settings.setValue("flipped", self.flipped)
        self.update()

    def canvas_transform(self):
        w, h = self.width(), self.height()
        z = min(max(w, h) / 1920, min(w, h) / 480)
        t = QTransform()
        t.translate(w / 2, h / 2)
        t.rotate((90 if h > w else 0) + (180 if self.flipped else 0))
        t.scale(z, z)
        t.translate(-960, -240)
        return t

    def handle_gesture(self, action):
        if not action or time.monotonic() - self.last_touch < 0.26:
            return
        self.last_touch = time.monotonic()
        if action[0] in ("agents", "swipe"):
            self.disarm()
        if action[0] == "agents":
            if self.page == 2 and not self.stream and not self.busy:
                self.turn_agents(action[1])
        elif action[0] == "swipe":
            if not self.stream and not self.busy:
                self.page = (self.page + action[1]) % 3
        else:
            self.click_at(action[1], action[2], Qt.LeftButton)
        self.update()

    def event(self, e):
        if e.type() in (
            QEvent.TouchBegin,
            QEvent.TouchUpdate,
            QEvent.TouchEnd,
            QEvent.TouchCancel,
        ):
            now = time.monotonic()
            if (
                self.calibration
                and self.isFullScreen()
                and self.screen() == self.last_panel
                and self.touch_reader.port
            ):
                self.native.reset()
                e.accept()
                return True
            if e.type() in (QEvent.TouchBegin, QEvent.TouchCancel):
                self.native.reset()
            if e.type() != QEvent.TouchCancel:
                if len(e.points()) == 1:
                    pos = (
                        self.canvas_transform()
                        .inverted()[0]
                        .map(e.points()[0].position())
                    )
                    self.native.feed((pos.x(), pos.y()), now)
                elif e.points():
                    self.native.feed(None, now)
                if e.type() == QEvent.TouchEnd:
                    self.handle_gesture(self.native.finish(now, True))
            e.accept()
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        pos = self.canvas_transform().inverted()[0].map(e.position())
        if (
            e.source() != Qt.MouseEventNotSynthesized
            and time.monotonic() - self.last_touch < 0.35
        ):
            return
        self.click_at(pos.x(), pos.y(), e.button())

    def disable_touch(self):
        self.calibration = []
        self.settings.remove("touchMap")
        self.touch_reader.close()

    def read_tasks(self):
        self.tasks = {}
        file = Path(__file__).with_name("agent-status.json")
        try:
            if time.time() - file.stat().st_mtime < 300 and file.stat().st_size < 32768:
                data = json.loads(file.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    self.tasks = {
                        k: v for k, v in data.items() if isinstance(v, str) and v
                    }
        except (OSError, ValueError):
            pass

    def fetch_weather(self):
        self.weather_due = time.monotonic() + 1800
        self.weather_text = "更新天气中…"
        city = self.city

        def fetch():
            try:
                text = dashboard.weather(city)
            except (ValueError, KeyError, IndexError, TypeError, OSError):
                text = "天气不可用 · 点此重试"
            self.forecast.emit(city, text)

        threading.Thread(target=fetch, daemon=True).start()

    def weather_done(self, city, text):
        if city == self.city:
            self.weather_text, *self.weather_details = (
                text if isinstance(text, tuple) else (text,)
            )
            self.update()

    def agenda(self):
        today = datetime.now().date().isoformat()
        return (
            self.settings.value("agendaText", "").splitlines()
            if self.settings.value("agendaDay", "") == today
            else []
        )

    def launch_name(self, i):
        return (
            Path(self.settings.value(f"program{i}", "")).stem
            or ("计算器", "记事本", "文件管理器")[i]
        )

    def click_at(self, x, y, button):
        if not (0 <= x < 1920 and 0 <= y < 480):
            return
        if x >= touch.RAIL and button == Qt.LeftButton:
            row = int((y - 10) // 116)
            if row < 0 or row > 3 or (y - 10) % 116 >= 110:
                return
            if row == 3:
                dashboard.volume(1)
                QTimer.singleShot(100, self.refresh_sound)
            elif not self.stream and not self.busy:
                self.disarm()
                self.clear_dial()
                self.volume_until = 0
                self.page = dashboard.TABS[row][0]
                self.update()
            return
        x /= dashboard.SCALE
        hit = next(
            (
                (a, i)
                for (l, t, w, h), a, i in dashboard.actions(self.page)
                if l <= x < l + w and t <= y < t + h
            ),
            (None, None),
        )
        action, i = hit
        if self.draft:
            if button == Qt.LeftButton and action == "mic" and 221 <= y < 329:
                self.confirm_send()
                return
            if action == "mic":
                return
            self.disarm()
            if action == "cancel":
                return
        self.volume_until = 0
        if action == "agent":
            i += self.agent_page * 4
            if i >= len(self.profiles):
                if not self.stream and not self.busy:
                    self.manage()
                return
        if button == Qt.RightButton:
            if action == "agent":
                self.switch_agent(i, True)
            elif action == "launch":
                path, _ = QFileDialog.getOpenFileName(
                    self, "选择程序", "", "Windows 程序 (*.exe)"
                )
                if path:
                    self.settings.setValue(f"program{i}", path)
            else:
                self.menu()
        elif self.stream:
            if action == "cancel":
                self.cancel_recording()
            elif action == "mic":
                self.toggle()
        elif self.busy:
            return
        elif action == "manage":
            self.manage()
        elif action == "turn":
            self.turn_agents(i)
        elif action == "agent":
            self.switch_agent(i)
        elif action == "menu":
            self.menu()
        elif action == "mic":
            if not self.mic:
                self.menu()
            elif self.dial_index is not None or (
                self.auto and self.route.startswith("粘贴")
            ):
                self.knob_press()
            else:
                self.toggle()
        elif action == "focus":
            self.focus()
        elif action == "reset":
            self.reset()
        elif action == "weather":
            city, ok = QInputDialog.getText(
                self, "天气", "城市名将发送给 Open-Meteo，留空关闭", text=self.city
            )
            if ok:
                self.weather_details = ()
                self.city = city.strip()
                self.settings.setValue("weatherCity", self.city)
                self.weather_text = "点击设置天气"
                if self.city:
                    self.fetch_weather()
        elif action == "sources":
            self.schedule.manage()
        elif action == "all_events":
            self.schedule.show_all()
        elif action == "agenda":
            if 0 <= i < len(self.schedule.rows):
                self.schedule.detail(self.schedule.rows[i])
            else:
                self.schedule.edit()
        elif action == "control":
            row, k = i
            if row == 0:
                dashboard.volume(k)
                QTimer.singleShot(100, self.refresh_sound)
            elif self.hw.ready:
                self.setting(
                    5 if row == 1 else 6, (64, 128, 191, 255)[k] if row == 1 else k
                )
                if self.hw.ready:
                    self.chosen[row] = k
        elif action == "launch" and sys.platform == "win32":
            try:
                os.startfile(
                    self.settings.value(f"program{i}", "")
                    or str(
                        Path(os.environ["WINDIR"])
                        / ("System32/calc.exe", "System32/notepad.exe", "explorer.exe")[
                            i
                        ]
                    )
                )
            except OSError:
                self.settings.remove(f"program{i}")
                QApplication.beep()
        self.update()

    def closeEvent(self, e):
        if self.stream:
            self.stream.close()
        if self.warm:
            self.warm.shutdown()
        self.hw.close()
        self.touch_reader.close()
        super().closeEvent(e)

    def paintEvent(self, e):
        dashboard.paint(self)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    if "--manage" in sys.argv:
        settings = QSettings("DeskStrip", "Panel")
        dialog = profiles.Manager(profiles.load(settings))
        if dialog.exec():
            settings.setValue(
                "agentProfiles", json.dumps(dialog.rows, ensure_ascii=False)
            )
            settings.sync()
        sys.exit()
    if "--probe" in sys.argv:
        diagnose()
        sys.exit()
    demo = "--snapshot" in sys.argv or "--preview" in sys.argv
    panel = Desk(demo)
    if "--snapshot" in sys.argv:
        panel.resize(1920, 480)
        panel.flipped = False
        for page, name in [(2, "panel"), (0, "daily"), (1, "controls")]:
            panel.page = page
            panel.grab().save(name + ".png")
        sys.exit()
    if not panel.isVisible():
        panel.show()
    sys.exit(app.exec())
