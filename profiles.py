"""Per-user Agent profiles. Save only after confirming the manager."""

import json
import ntpath
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import psutil
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

import agents
import paste

COLORS = ("#79e7c5", "#a7b5ff", "#ffb781", "#77d2f7", "#ff9ab6", "#f7d76b")
MODES = ("自动选择", "Ctrl+V", "Ctrl+Shift+V", "仅复制")
WORDS = (
    "Codex",
    "T3 Code|T3Code|T3-Code",
    "千问|Qwen",
    "WorkBuddy|Work Buddy|Work-Buddy",
)


def profile(name="", words="", color=0, focus=""):
    return {
        "name": name,
        "words": words,
        "exe": "",
        "launch": "",
        "icon": "",
        "color": color,
        "mode": 0,
        "focus": focus,
        "hidden": False,
    }


def load(settings):
    raw = settings.value("agentProfiles", "")
    if raw:
        try:
            rows = json.loads(raw)
            if (
                isinstance(rows, list)
                and rows
                and all(
                    isinstance(p, dict)
                    and profile().keys() <= p.keys()
                    and p["color"] in range(len(COLORS))
                    and p["mode"] in range(len(MODES))
                    for p in rows
                )
            ):
                return [upgrade(p) for p in rows]
        except ValueError:
            pass
    return [
        profile(name, WORDS[i], i, settings.value(f"focus{i}", ""))
        for i, name in enumerate(agents.NAMES)
    ]


def is_t3(row):
    return (
        row["name"].casefold().replace(" ", "").replace("-", "") == "t3code"
        or basename(row["exe"]).casefold() in DEFAULT_EXES["T3 Code"]
    )


def submit_mode(row):
    if is_t3(row) and not row.get("submitConfigured") and row.get("submit") != 2:
        return 1
    return row.get("submit", 0)


def normalized(path):
    return ntpath.normcase(ntpath.normpath(path.strip().strip('"')))


def upgrade(p):
    if not p.get("bindingVersion"):
        launch = p["launch"]
        exe = basename(p["exe"]).casefold()
        if (
            ntpath.isabs(launch)
            and launch.lower().endswith(".exe")
            and (not exe or basename(launch).casefold() == exe)
            and basename(launch).casefold() not in SHARED
        ):
            p["exe"] = launch
            p["words"] = ""
        elif exe in DEFAULT_EXES.get(p["name"], ()):
            p["words"] = ""
        p["bindingVersion"] = 1
    return p


def process(pid):
    try:
        return psutil.Process(pid).name()
    except psutil.Error:
        return ""


SHARED = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
    "browser.exe",
    "windowsterminal.exe",
    "wezterm-gui.exe",
    "alacritty.exe",
    "conhost.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
    "wsl.exe",
    "ubuntu.exe",
    "code.exe",
    "cursor.exe",
    "electron.exe",
    "python.exe",
    "pythonw.exe",
    "javaw.exe",
    "applicationframehost.exe",
    "explorer.exe",
    "msedgewebview2.exe",
}
DEFAULT_EXES = {
    "Codex": {"codex.exe"},
    "T3 Code": {"t3 code.exe", "t3code.exe", "t3-code.exe"},
    "千问办公": {"qwen.exe", "千问办公.exe"},
    "WorkBuddy": {"workbuddy.exe"},
}


def basename(value):
    return ntpath.basename(value.strip().strip('"'))


def process_path(pid):
    try:
        return psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        return ""


def classify(items, bindings, rows):
    result = [[] for _ in rows]
    pinned = {key: i for i, key in bindings.items() if key in items}
    original = dict(zip(agents.NAMES, WORDS, strict=True))
    cache = {}
    paths = {}
    for key, title in items.items():
        if key in pinned:
            result[pinned[key]].append(key)
            continue
        if key[1] not in cache:
            cache[key[1]] = process(key[1]).casefold()
        exe = cache[key[1]]
        hits = []
        for i, p in enumerate(rows):
            wanted = basename(p["exe"]).casefold()
            exact = ntpath.isabs(p["exe"])
            if exact:
                if key[1] not in paths:
                    paths[key[1]] = process_path(key[1])
                if not paths[key[1]] or normalized(paths[key[1]]) != normalized(
                    p["exe"]
                ):
                    continue
            elif wanted and wanted != exe:
                continue
            known = (
                not wanted
                and original.get(p["name"]) == p["words"]
                and exe in DEFAULT_EXES.get(p["name"], ())
            )
            title_hit = any(
                w.strip().casefold() in title.casefold()
                for w in p["words"].split("|")
                if w.strip()
            )
            if wanted:
                if (p["words"] or wanted in SHARED) and not title_hit:
                    continue
                score = (4 if exact else 2) + int(bool(p["words"]))
            elif known:
                score = 2
            elif title_hit:
                score = 1
            else:
                continue
            hits.append((score, i))
        if hits:
            best = max(score for score, _ in hits)
            winners = [i for score, i in hits if score == best]
            if len(winners) == 1 and winners[0] not in pinned.values():
                result[winners[0]].append(key)
    return result


def web(url):
    try:
        u = urlsplit(url)
        return u.scheme in ("http", "https") and bool(u.hostname)
    except ValueError:
        return False


def program(path):
    return (
        Path(path).is_absolute()
        and path.lower().endswith(".exe")
        and Path(path).is_file()
    )


def launch(path):
    if web(path):
        return QDesktopServices.openUrl(QUrl(path))
    if sys.platform == "win32" and program(path):
        try:
            os.startfile(path)
            return True
        except OSError:
            return False
    return False


def button(text, fn):
    b = QPushButton(text)
    b.clicked.connect(fn)
    return b


def themed(d):
    d.setStyleSheet("""
    QDialog { background:#101b22; color:white; }
    QLabel,QCheckBox {color:#d8e6e8; font-size:14px}
    QPushButton,QComboBox,QListWidget,QLineEdit {background:#20353e;color:#f3f8f7;border:1px solid #38505a;padding:8px;border-radius:6px;font-size:14px}
    QPushButton:hover {background:#31545c}
    QPushButton:default {background:#79e7c5;color:#102027}
    QListWidget::item {padding:10px}
    QListWidget::item:selected {background:#305451;color:#8ef2d4}
    QComboBox QAbstractItemView {background:#20353e;color:white}
    """)


class Editor(QDialog):
    def __init__(self, parent, row):
        super().__init__(parent)
        self.setWindowTitle("Agent 配置")
        self.resize(650, 450)
        self.row = row.copy()
        layout = QFormLayout(self)
        layout.setSpacing(12)
        self.windows = QComboBox()
        self.windows.setMinimumWidth(425)
        self.windows.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.windows.addItem("从运行中的应用绑定 EXE…")
        for key, title in agents.windows().items():
            exe = process(key[1])
            self.windows.addItem(f"{exe}   ·   {title[:52]}", (title, exe, key[1]))
        layout.addRow("窗口扫描", self.windows)
        self.fields = {}
        for key, label, hint in [
            ("name", "显示名称", "例如 Claude Code"),
            ("exe", "程序路径", "浏览选择 EXE，或填写完整路径"),
            ("words", "标题关键词", "独立应用留空，浏览器或终端填写固定关键词"),
            ("launch", "启动地址", "可选，程序路径或 https:// 网页"),
            ("icon", "图标", "可选，PNG 或 JPG 文件"),
            ("focus", "聚焦快捷键", "可选，留空沿用当前光标"),
        ]:
            edit = QLineEdit(row[key])
            edit.setPlaceholderText(hint)
            self.fields[key] = edit
            line = QHBoxLayout()
            line.addWidget(edit)
            if key in ("launch", "icon", "exe"):
                line.addWidget(
                    button("浏览", lambda checked=False, k=key: self.browse(k))
                )
            layout.addRow(label, line)
        self.windows.activated.connect(self.scan)
        self.by_exe = QCheckBox("按程序匹配，忽略对话标题")
        self.by_exe.toggled.connect(self.fields["words"].setDisabled)
        self.by_exe.setChecked(bool(row["exe"] and not row["words"]))
        self.fields["exe"].textEdited.connect(
            lambda text: self.by_exe.setChecked(
                bool(text and basename(text).casefold() not in SHARED)
            )
        )
        layout.insertRow(4, "匹配方式", self.by_exe)
        self.mode = QComboBox()
        self.mode.addItems(MODES)
        self.mode.setCurrentIndex(row["mode"])
        layout.addRow("语音转写后", self.mode)
        self.submit = QComboBox()
        self.submit.addItems(
            ["单击发送 · Enter", "单击发送 · Ctrl+Enter", "不发送，仅输入"]
        )
        self.submit.setCurrentIndex(submit_mode(row))
        layout.addRow("输入后再按", self.submit)
        self.color = QComboBox()
        for i, c in enumerate(("薄荷绿", "薰衣草", "杏橙", "天蓝", "玫瑰粉", "浅金")):
            self.color.addItem(c)
            self.color.setItemData(i, QColor(COLORS[i]), Qt.ForegroundRole)
        self.color.setCurrentIndex(row["color"])
        layout.addRow("卡片颜色", self.color)
        self.hidden = QCheckBox("隐藏此 Agent，保留配置")
        self.hidden.setChecked(row["hidden"])
        layout.addRow(self.hidden)
        note = QLabel(
            "优先按完整路径匹配。只填写文件名时按进程名匹配。多个应用共用浏览器或终端时，用稳定的标题关键词区分。"
        )
        note.setWordWrap(True)
        layout.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("确定")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def use_exe(self, exe, path="", title=""):
        name = basename(exe)
        self.fields["exe"].setText(
            path if path and basename(path).casefold() == name.casefold() else name
        )
        if (
            name.casefold() in DEFAULT_EXES["T3 Code"]
            and not self.row.get("submitConfigured")
            and self.submit.currentIndex() != 2
        ):
            self.submit.setCurrentIndex(1)
        dedicated = bool(name) and name.casefold() not in SHARED
        self.by_exe.setChecked(dedicated)
        self.fields["words"].setText("" if dedicated else title.split("|")[0].strip())
        if not self.fields["name"].text():
            self.fields["name"].setText(
                ntpath.splitext(name)[0] if dedicated else title.split("|")[0][:24]
            )
        if (
            dedicated
            and path
            and program(path)
            and basename(path).casefold() == name.casefold()
        ):
            self.fields["launch"].setText(path)

    def scan(self, index):
        if index:
            title, exe, pid = self.windows.itemData(index)
            self.use_exe(exe, process_path(pid), title)

    def browse(self, k):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "打开",
            "",
            "程序 (*.exe)" if k in ("launch", "exe") else "图片 (*.png *.jpg *.jpeg)",
        )
        if path:
            if k == "exe" or (k == "launch" and not self.fields["exe"].text()):
                self.use_exe(path, path)
            self.fields[k].setText(path)

    def accept(self):
        p = {k: f.text().strip() for k, f in self.fields.items()}
        if self.by_exe.isChecked():
            p["words"] = ""
        if p["exe"]:
            if program(p["exe"]) and not p["launch"]:
                p["launch"] = p["exe"]
            p["exe"] = p["exe"].strip(chr(34))
        elif program(p["launch"]) and not p["words"]:
            p["exe"] = p["launch"]
        p.update(
            bindingVersion=1,
            submitConfigured=True,
            submit=self.submit.currentIndex(),
            color=self.color.currentIndex(),
            mode=self.mode.currentIndex(),
            hidden=self.hidden.isChecked(),
        )
        try:
            paste.shortcut(p["focus"])
        except ValueError:
            QMessageBox.warning(
                self, "无法保存", "聚焦快捷键格式不正确，例如 Ctrl+Shift+L。"
            )
            return
        if p["exe"] and (
            not p["exe"].lower().endswith(".exe")
            or (ntpath.dirname(p["exe"]) and not ntpath.isabs(p["exe"]))
        ):
            QMessageBox.warning(self, "路径无效", "请填写完整的 EXE 路径或进程文件名。")
            return
        if not p["name"] or not (p["exe"] or p["words"].strip("| ")):
            QMessageBox.warning(
                self, "无法保存", "请填写名称，以及标题关键词或进程名。"
            )
            return
        if basename(p["exe"]).casefold() in SHARED and not p["words"].strip("| "):
            QMessageBox.warning(
                self,
                "请补充匹配条件",
                "浏览器、终端和编辑器会共用进程，请填写能区分该 Agent 的窗口标题关键词。",
            )
            return
        if p["launch"] and not (web(p["launch"]) or program(p["launch"])):
            QMessageBox.warning(
                self, "无法保存", "请选择存在的 .exe 文件或填写 HTTP / HTTPS 地址。"
            )
            return
        self.row = p
        super().accept()


class Manager(QDialog):
    def __init__(self, rows):
        super().__init__()
        self.setWindowTitle("DeskStrip  ·  Agent 管理")
        self.resize(670, 520)
        themed(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 22, 22, 22)
        layout.addWidget(
            QLabel("拖动调整顺序，每页显示四个。双击编辑，隐藏的项目不会参与窗口匹配。")
        )
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        layout.addWidget(self.list)
        for p in rows:
            self.put(p)
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda *_: self.edit(False))
        bar = QHBoxLayout()
        for label, fn in [
            ("＋ 添加", lambda: self.edit(True)),
            ("编辑", lambda: self.edit(False)),
            ("置顶", self.top),
            ("删除", self.remove),
        ]:
            bar.addWidget(button(label, fn))
        bar.addStretch()
        bar.addWidget(button("取消", self.reject))
        save = button("保存布局", self.accept)
        save.setDefault(True)
        bar.addWidget(save)
        layout.addLayout(bar)

    def put(self, p, item=None):
        if item is None:
            item = QListWidgetItem(self.list)
        item.setText(
            ("已隐藏    " if p["hidden"] else "")
            + p["name"]
            + "     ·     "
            + MODES[p["mode"]]
            + (
                "    ·    " + basename(p["exe"]) + (" + 标题" if p["words"] else "")
                if p["exe"]
                else ""
            )
        )
        item.setForeground(QColor(COLORS[p["color"]]))
        item.setData(Qt.UserRole, p)
        item.setIcon(QIcon(p["icon"]) if p["icon"] else QIcon())
        self.list.setCurrentItem(item)

    def edit(self, new):
        item = None if new else self.list.currentItem()
        if not new and not item:
            return
        editor = Editor(
            self,
            profile(color=self.list.count() % 6) if new else item.data(Qt.UserRole),
        )
        if editor.exec():
            self.put(editor.row, item)

    def top(self):
        if self.list.currentRow() > 0:
            item = self.list.takeItem(self.list.currentRow())
            self.list.insertItem(0, item)
            self.list.setCurrentRow(0)

    def remove(self):
        if (
            self.list.currentItem()
            and QMessageBox.question(
                self, "删除", "从面板移除这个 Agent？不会卸载应用。"
            )
            == QMessageBox.Yes
        ):
            self.list.takeItem(self.list.currentRow())

    def accept(self):
        self.rows = [
            self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
        ]
        if not any(not p["hidden"] for p in self.rows) or len(
            {p["name"].casefold() for p in self.rows}
        ) != len(self.rows):
            QMessageBox.warning(
                self, "无法保存", "请至少保留一个可见项目，并使用不同名称。"
            )
            return
        super().accept()
