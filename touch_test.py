import json
import sys
import time
from pathlib import Path

import hid
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QApplication

import desk
import touch


class TestWindow(desk.Desk):
    def __init__(self, log):
        super().__init__(True)
        self.timer.stop()
        self.clock.stop()
        self.log = log
        self.points = []
        self.native = 0
        self.mouse = 0
        self.done = False
        self.start = time.monotonic()
        self.last_point = -1
        self.setAttribute(Qt.WA_AcceptTouchEvents)
        self.status = "请单指轻点圆心，抬手后等下一个点"
        self.poller = QTimer(self, timeout=self.check)
        self.poller.start(25)

    def event(self, e):
        if e.type() in (QEvent.TouchBegin, QEvent.TouchUpdate, QEvent.TouchEnd):
            if e.type() == QEvent.TouchBegin:
                self.native += 1
                self.status = "已收到 Windows 触摸，请再点两次"
            e.accept()
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        self.mouse += 1
        self.status = "收到鼠标兼容事件，请继续用手指测试"

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
        elif e.key() == Qt.Key_R:
            self.points = []
            self.flip()

    def check(self):
        self.hw.poll()
        now = time.monotonic()
        point = self.touch_reader.poll(self.hw.touch_reports)
        if point and not self.done and now - self.last_point > 0.55:
            self.last_point = now
            self.points.append(point)
            self.log(f"专用触点 {len(self.points)}: {point}")
            if len(self.points) == 4:
                if touch.valid(self.points):
                    self.settings.setValue("touchMap", json.dumps(self.points))
                    self.settings.setValue("touchFlip", self.flipped)
                    self.status = "已校准 · 请重新启动 DeskStrip"
                    self.done = True
                    self.log(self.status)
                    QTimer.singleShot(2200, self.close)
                else:
                    self.log("验证不通过，未保存")
                    self.status = "位置不符，请重新依次点圆心"
                    self.points = []
        if now - self.start >= 35:
            self.close()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#102027"))
        p.setRenderHint(QPainter.Antialiasing)
        p.setTransform(self.canvas_transform())
        if not self.done:
            x, y = touch.TARGETS[len(self.points)]
            p.setPen(Qt.NoPen)
            for r, color in [(70, "#215054"), (45, "#71ebcc"), (12, "#102027")]:
                p.setBrush(QColor(color))
                p.drawEllipse(x - r, y - r, 2 * r, 2 * r)
        for y, text, size in [
            (170, f"触摸检测   {len(self.points)} / 4", 44),
            (254, self.status, 46),
            (
                332,
                f"Windows 触摸 {self.native}    鼠标 {self.mouse}    HID 报文 {self.touch_reader.frames}    剩余 {max(0, 35 - int(time.monotonic() - self.start))} 秒",
                30,
            ),
        ]:
            f = QFont("Segoe UI")
            f.setPixelSize(size)
            p.setFont(f)
            p.setPen(QColor("#edf9ef"))
            p.drawText(250, y - 55, 1420, 75, Qt.AlignCenter, text)
        p.end()

    def closeEvent(self, e):
        self.poller.stop()
        r = self.touch_reader
        self.log(f"{self.hw.status}，{r.error}，报文数={r.frames}，样本={r.sample}")
        self.log(
            f"副屏 Windows 触摸={self.native}，鼠标兼容事件={self.mouse}，校准成功={self.done}"
        )
        super().closeEvent(e)


def main(log):
    desk.app = QApplication(sys.argv)
    target = desk.display_target()
    for s, w, h in desk.screens():
        log(f"{s.model()} {w}×{h}")
    for d in hid.enumerate():
        page = d.get("usage_page") or 0
        if (
            page in (13, 0xFF73)
            or d["vendor_id"] in (0x712, 0x4158, 0x5012)
            or "touch" in (d.get("product_string") or "").lower()
        ):
            log(
                f"{d['vendor_id']:04X}:{d['product_id']:04X} {d.get('product_string')} page={page:04X} usage={d.get('usage', 0):04X}"
            )
    if not target:
        log("未找到独立 Quake 屏幕，请检查扩展模式。")
        return
    panel = TestWindow(log)
    panel.full(target)
    desk.app.exec()


if __name__ == "__main__":
    with Path("touch-report.txt").open("w", encoding="utf-8-sig") as report:

        def output(msg):
            print(msg, flush=True)
            print(msg, file=report, flush=True)

        main(output)
