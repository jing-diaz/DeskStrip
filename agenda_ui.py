import base64
import json
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import requests
from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
)

import agenda


def protect(text):
    if sys.platform == "win32":
        import win32crypt

        return base64.b64encode(
            win32crypt.CryptProtectData(text.encode(), None, None, None, None, 1)
        ).decode()
    raise RuntimeError("仅支持 Windows 加密存储")


def restore(value):
    import win32crypt

    return json.loads(
        win32crypt.CryptUnprotectData(base64.b64decode(value), None, None, None, 1)[1]
    )


class Schedule(QObject):
    done = Signal(str, object, str)

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.settings = panel.settings
        self.sources = {}
        self.status = {}
        self.running = set()
        self.alerted = set()
        self.rows = []
        self.events = []
        self.next_sync = 0
        self.day = None
        self.rebuild = True
        self.remind = self.settings.value("agendaReminder", True, type=bool)
        self.done.connect(self.received)
        self.locked = False
        if not panel.preview:
            for key in self.settings.allKeys():
                if key.startswith("calendarSources/"):
                    try:
                        self.sources[key] = restore(self.settings.value(key))
                    except Exception:  # noqa: BLE001 - isolate each source and keep secrets out of errors
                        self.locked = True

    def save(self, key):
        self.settings.setValue(key, protect(json.dumps(self.sources[key])))
        self.settings.sync()
        if self.settings.status() != self.settings.Status.NoError:
            raise OSError("日程保存失败")

    def refresh(self, key, interactive=False):
        if key in self.running:
            return
        self.running.add(key)
        self.status[key] = "授权中" if interactive else "同步中"
        config = self.sources[key].copy()
        day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

        def worker():
            try:
                config["events"] = agenda.fetch(config, day, interactive)
                config["date"] = day.date().isoformat()
                status = "已同步 " + datetime.now().strftime("%H:%M")
            except PermissionError:
                status = "需要重新授权"
            except requests.HTTPError as exc:
                status = f"请求失败 {exc.response.status_code}"
            except requests.RequestException:
                status = "网络异常"
            except ImportError:
                status = "缺少日程依赖"
            except Exception:  # noqa: BLE001 - isolate each source and keep secrets out of errors
                status = "检查配置或数据格式"
            self.done.emit(key, config, status)

        threading.Thread(target=worker, daemon=True).start()

    def received(self, key, config, status):
        self.running.discard(key)
        if key not in self.sources:
            return
        self.sources[key] = config
        self.status[key] = status
        if sys.platform == "win32" and not self.panel.preview:
            try:
                self.save(key)
            except Exception:  # noqa: BLE001 - platform-specific DPAPI errors
                self.status[key] = "缓存写入失败"
        self.rebuild = True
        self.tick()
        self.panel.update()

    def tick(self):
        now = datetime.now()
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if day != self.day:
            self.alerted.clear()
            self.day = day
            self.rebuild = True
            self.next_sync = 0
        if time.monotonic() >= self.next_sync:
            self.next_sync = time.monotonic() + 300
            for key in self.sources:
                self.refresh(key)
        if self.rebuild:
            items = list(agenda.manual(self.panel.agenda(), day))
            for c in self.sources.values():
                if c.get("date") == day.date().isoformat():
                    items.extend(agenda.parse(i, c["name"]) for i in c["events"])
            self.events = agenda.merge(items, day)
            self.rebuild = False
        self.rows = agenda.visible(self.events, now)
        for e in self.events:
            marker = (e.title, e.start)
            if (
                self.remind
                and not self.panel.preview
                and not e.all_day
                and 0 < (e.start - now).total_seconds() <= 300
                and marker not in self.alerted
            ):
                self.alerted.add(marker)
                QApplication.beep()

    def add(self, kind):
        if kind.endswith("文件"):
            loc, _ = QFileDialog.getOpenFileName(
                self.panel,
                "选择日程文件",
                "",
                "*.ics" if kind.startswith("ICS") else "*.json",
            )
            if not loc:
                return
        else:
            prompt = {
                "Outlook": "应用程序 ID（桌面回调 http://localhost）",
                "飞书": "App ID（回调 http://127.0.0.1:18763/callback）",
            }.get(kind, "订阅地址（HTTPS 或本机服务）")
            loc, ok = QInputDialog.getText(self.panel, kind, prompt)
            if not ok or not loc.strip():
                return
        token = ""
        if kind in ("飞书", "API"):
            token, ok = QInputDialog.getText(
                self.panel,
                kind,
                "App Secret" if kind == "飞书" else "Bearer Token（可留空）",
                QLineEdit.Password,
            )
            if not ok or (kind == "飞书" and not token):
                return
        name, ok = QInputDialog.getText(
            self.panel,
            "日程来源",
            "显示名称",
            text=Path(loc).stem if kind.endswith("文件") else kind,
        )
        if not ok:
            return
        key = "calendarSources/" + uuid.uuid4().hex
        self.sources[key] = {
            "kind": kind,
            "name": name.strip() or kind,
            "location": loc.strip(),
            "token": token.strip(),
        }
        if sys.platform == "win32" and not self.panel.preview:
            try:
                self.save(key)
            except Exception:  # noqa: BLE001 - isolate each source and keep secrets out of errors
                del self.sources[key]
                QMessageBox.warning(
                    self.panel, "日程", "无法加密保存，请检查 pywin32 安装。"
                )
                return
        self.refresh(key, kind in ("Outlook", "飞书"))

    def manage(self):
        menu = QMenu(self.panel)
        if self.locked:
            menu.addAction("部分来源无法解密，请检查 Windows 账户或依赖").setEnabled(
                False
            )
        if sys.platform != "win32" or self.panel.preview:
            menu.addAction("预览或非 Windows 环境仅在本次会话加载").setEnabled(False)
        for key, c in self.sources.items():
            sub = menu.addMenu(c["name"] + " · " + self.status.get(key, "等待同步"))
            sub.addAction("立即刷新", lambda checked=False, k=key: self.refresh(k))
            if c["kind"] in ("飞书", "Outlook"):
                sub.addAction(
                    "重新授权", lambda checked=False, k=key: self.refresh(k, True)
                )
            sub.addAction("移除来源与缓存", lambda checked=False, k=key: self.remove(k))
        add = menu.addMenu("添加日程来源")
        for kind in ("ICS 订阅", "ICS 文件", "JSON 文件", "API", "Outlook", "飞书"):
            add.addAction(kind, lambda checked=False, k=kind: self.add(k))
        menu.addAction("编辑本地日程", self.edit)
        reminder = menu.addAction("提前 5 分钟提示音")
        reminder.setCheckable(True)
        reminder.setChecked(self.remind)
        menu.exec(self.panel.mapToGlobal(self.panel.rect().center()))
        self.remind = reminder.isChecked()
        self.settings.setValue("agendaReminder", self.remind)
        menu.deleteLater()

    def remove(self, key):
        self.sources.pop(key, None)
        self.status.pop(key, None)
        self.settings.remove(key)
        self.rebuild = True
        self.tick()

    def edit(self):
        text, ok = QInputDialog.getMultiLineText(
            self.panel,
            "今日日程",
            "每行一项，例如 09:30-10:30 评审会，或直接输入待办",
            "\n".join(self.panel.agenda()),
        )
        if ok:
            self.settings.setValue("agendaDay", datetime.now().date().isoformat())
            self.settings.setValue("agendaText", text.strip())
            self.rebuild = True
            self.tick()

    def detail(self, e):
        dialog = QMessageBox(self.panel)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setWindowTitle(e.source)
        dialog.setText(e.title)
        info = "全天" if e.all_day else f"{e.start:%H:%M} – {e.end:%H:%M}"
        dialog.setInformativeText(
            info + ("\n" + urlsplit(e.url).hostname if e.url else "")
        )
        dialog.setStandardButtons(QMessageBox.Close)
        join = dialog.addButton("加入会议", QMessageBox.AcceptRole) if e.url else None
        dialog.exec()
        if join and dialog.clickedButton() == join:
            QDesktopServices.openUrl(QUrl(e.url))

    def show_all(self):
        menu = QMenu(self.panel)
        for e in self.events:
            prefix = "全天" if e.all_day else e.start.strftime("%H:%M")
            menu.addAction(
                f"{prefix}   {e.title}   ·   {e.source}",
                lambda checked=False, item=e: self.detail(item),
            )
        menu.addAction("编辑本地日程", self.edit)
        menu.exec(self.panel.mapToGlobal(self.panel.rect().center()))
        menu.deleteLater()
