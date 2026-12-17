import ctypes
import sys
import time
from datetime import datetime
from uuid import UUID

import requests
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen

import profiles
from agenda import CAPACITY
from touch import RAIL

SCALE = RAIL / 1920

MINT = "#79e7c5"
WHITE = "#f6f3e9"
MUTED = "#a2b9bf"
AMBER = "#ffaf70"
DARK = "#0d181e"
PANEL = "#192a32"
TABS = ((2, "智能体"), (0, "日常"), (1, "控制"))
COLORS = (MINT, "#a7b5ff", "#ffb781", "#77d2f7")
ROWS = (
    ("系统音量", ("−", "静音", "＋")),
    ("屏幕亮度", ("25%", "50%", "75%", "100%")),
    ("氛围灯", ("关", "灯效 1", "灯效 2", "灯效 3")),
)


def weather(city):
    r = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1, "language": "zh"},
        timeout=5,
    )
    r.raise_for_status()
    loc = r.json()["results"][0]
    r = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": loc["latitude"],
            "longitude": loc["longitude"],
            "current": "temperature_2m,weather_code,relative_humidity_2m,apparent_temperature",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": 1,
            "timezone": "auto",
        },
        timeout=5,
    )
    r.raise_for_status()
    payload = r.json()
    data = payload["current"]
    daily = payload.get("daily", {})
    code = data["weather_code"]
    desc = next(
        name
        for limit, name in [
            (0, "晴"),
            (2, "少云"),
            (3, "阴"),
            (48, "雾"),
            (67, "雨"),
            (77, "雪"),
            (82, "阵雨"),
            (86, "阵雪"),
            (999, "雷雨"),
        ]
        if code <= limit
    )

    def fmt(val, unit="°"):
        return f"{round(val)}{unit}" if val is not None else "—"

    def today(key, unit="°"):
        return fmt((daily.get(key) or [None])[0], unit)

    return (
        f"{loc['name']}  {round(data['temperature_2m'])}°  {desc}",
        f"今日  {today('temperature_2m_min')} / {today('temperature_2m_max')}     体感  {fmt(data.get('apparent_temperature'))}",
        f"湿度  {fmt(data.get('relative_humidity_2m'), '%')}     降水概率  {today('precipitation_probability_max', '%')}",
    )


def output_muted():
    """Read the current Windows multimedia endpoint. Qt initializes COM on the UI thread."""
    if sys.platform != "win32":
        return None

    ptr = ctypes.c_void_p

    def guid(value):
        return (ctypes.c_byte * 16).from_buffer_copy(UUID(value).bytes_le)

    def method(obj, slot, *args):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ptr))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ptr, *args)(table[slot])

    devices, endpoint, volume_api = ptr(), ptr(), ptr()
    try:
        create = ctypes.windll.ole32.CoCreateInstance
        if create(
            guid("bcde0395-e52f-467c-8e3d-c4579291692e"),
            None,
            1,
            guid("a95664d2-9614-4f35-a746-de8db63617e6"),
            ctypes.byref(devices),
        ):
            return None
        # IMMDeviceEnumerator.GetDefaultAudioEndpoint(eRender, eMultimedia)
        if method(devices, 4, ctypes.c_int, ctypes.c_int, ptr)(
            devices, 0, 1, ctypes.byref(endpoint)
        ):
            return None
        # IMMDevice.Activate(IAudioEndpointVolume)
        if method(endpoint, 3, ptr, ctypes.c_ulong, ptr, ptr)(
            endpoint,
            guid("5cdf2c82-841e-4546-9722-0cf74078229a"),
            1,
            None,
            ctypes.byref(volume_api),
        ):
            return None
        muted = ctypes.c_int()
        if not method(volume_api, 15, ptr)(volume_api, ctypes.byref(muted)):
            return bool(muted.value)
    finally:
        for obj in (volume_api, endpoint, devices):
            if obj:
                method(obj, 2)(obj)
    return None


def volume(index):
    if sys.platform != "win32":
        return
    key = (174, 173, 175)[index]
    for flag in (1, 3):
        ctypes.windll.user32.keybd_event(key, 0, flag, 0)


def actions(page):
    yield (0, 0, 435, 480), "weather", 0
    yield (1790, 0, 130, 94), "menu", 0
    if page == 2:
        yield (800, 0, 170, 94), "manage", 0
        yield (978, 0, 112, 94), "turn", -1
        yield (1260, 0, 123, 94), "turn", 1
        for i in range(4):
            yield (465 + i % 2 * 465, 96 + i // 2 * 185, 449, 170), "agent", i
        yield (1420, 100, 470, 235), "mic", 0
        yield (1420, 340, 470, 125), "cancel", 0
    elif page == 0:
        yield (465, 63, 696, 64), "all_events", 0
        yield (1161, 63, 132, 64), "sources", 0
        yield (1293, 63, 92, 64), "agenda", -1
        for i in range(CAPACITY):
            yield (465, 127 + i * 57, 920, 57), "agenda", i
        yield (1420, 105, 480, 254), "focus", 0
        yield (1420, 368, 480, 92), "reset", 0
    else:
        for j, (_, buttons) in enumerate(ROWS):
            width = 862 / len(buttons)
            for i in range(len(buttons)):
                yield (
                    (660 + i * width, 40 + j * 146, width - 14, 115),
                    "control",
                    (j, i),
                )
        for i in range(3):
            yield (1550, 104 + i * 122, 335, 108), "launch", i


def paint(d):
    p = QPainter(d)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillRect(d.rect(), QColor(DARK))
    p.setTransform(d.canvas_transform())

    p.scale(SCALE, 1)

    def label(x, y, w, h, text, size, color=WHITE, bold=False, center=False):
        f = QFont("Segoe UI" if sys.platform == "win32" else "DejaVu Sans")
        f.setPixelSize(size)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(
            QRectF(x, y, w, h),
            Qt.AlignCenter if center else Qt.AlignLeft | Qt.AlignVCenter,
            p.fontMetrics().elidedText(text, Qt.ElideRight, int(w)),
        )

    def box(rect, color, r=22):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(*rect), r, r)

    def line(x, y, a, b, c, w=3):
        p.setPen(QPen(QColor(c), w, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(int(x), int(y), int(a), int(b))

    def sound_button(rect):
        x, y, w, h = rect
        muted = d.output_muted
        color = AMBER if muted else MINT if muted is False else MUTED
        box(rect, "#422e26" if muted else "#173839" if muted is False else PANEL)
        p.save()
        p.translate(x + w / 2, y + h / 2 - 17)
        speaker = QPainterPath()
        speaker.moveTo(-25, -8)
        for point in ((-15, -8), (-3, -19), (-3, 19), (-15, 8), (-25, 8)):
            speaker.lineTo(*point)
        p.fillPath(speaker, QColor(color))
        if muted:
            line(8, -8, 24, 8, color, 4)
            line(8, 8, 24, -8, color, 4)
        elif muted is False:
            p.setPen(QPen(QColor(color), 4, Qt.SolidLine, Qt.RoundCap))
            for r in (13, 23):
                p.drawArc(QRectF(-r, -r, 2 * r, 2 * r), -42 * 16, 84 * 16)
        else:
            label(3, -20, 28, 40, "?", 28, color, True, True)
        p.restore()
        title = "已静音" if muted else "声音开启" if muted is False else "切换静音"
        label(x, y + h / 2 + 7, w, 40, title, 25, color, True, True)

    now = datetime.now()
    sky = QLinearGradient(0, 0, 0, 480)
    sky.setColorAt(0, QColor("#142d39"))
    sky.setColorAt(1, QColor("#5a9891"))
    p.fillRect(0, 0, 435, 480, sky)
    box((303, 245, 82, 82), AMBER, 41)
    for j, col in enumerate(("#3a656d", "#254c57", "#17353f", "#10262f")):
        path = QPainterPath()
        path.moveTo(0, 480)
        for x, y in enumerate(
            (
                (262, 225, 238, 275, 254, 232, 247, 207),
                (268, 255, 205, 235, 270, 281, 259, 238),
                (254, 275, 292, 273, 290, 256, 270, 255),
                (300, 310, 287, 301, 319, 298, 304, 275),
            )[j]
        ):
            path.lineTo(min(435, x * 63), y + 52)
        path.lineTo(435, 480)
        p.fillPath(path, QColor(col))
    shade = QLinearGradient(0, 0, 0, 480)
    shade.setColorAt(0.38, QColor("#550d181e"))
    shade.setColorAt(0.57, QColor("#000d181e"))
    shade.setColorAt(0.76, QColor("#990d181e"))
    shade.setColorAt(1, QColor("#ba0d181e"))
    p.fillRect(0, 0, 435, 480, shade)
    label(
        32,
        14,
        387,
        52,
        f"{now.month}月{now.day}日   星期" + "一二三四五六日"[now.weekday()],
        23 if d.warm else 29,
    )
    if d.warm:
        label(245, 14, 185, 52, "● 麦克风常开", 23, AMBER, True, True)
    label(24, 51, 408, 124, now.strftime("%H:%M"), 112, WHITE, True)
    label(32, 167, 380, 45, d.weather_text, 26, MINT)
    if d.city:
        label(32, 210, 380, 31, "Open-Meteo", 18, WHITE)
    if d.weather_details:
        for i, detail in enumerate(d.weather_details):
            label(32, 354 + 52 * i, 387, 52, detail, 26, WHITE if not i else MINT, True)
    else:
        label(
            28,
            360,
            390,
            104,
            "点击更改城市" if d.city else "设置城市查看今日预报",
            26,
            MUTED,
        )
    label(1790, 0, 130, 86, "•••", 32, MUTED, True, True)
    regions = list(actions(d.page))
    if d.page == 2:
        label(469, 0, 525, 94, "Agent 工作台", 36, WHITE, True)
        label(800, 0, 170, 94, "＋ 管理", 28, MINT, True, True)
        label(978, 0, 112, 94, "‹", 54, MUTED, True, True)
        label(
            1090,
            0,
            170,
            94,
            f"{d.agent_page + 1} / {d.page_count}",
            29,
            WHITE,
            True,
            True,
        )
        label(1260, 0, 123, 94, "›", 54, MUTED, True, True)
        for rect, action, i in regions:
            if action != "agent":
                continue
            x, y, w, h = rect
            i += 4 * d.agent_page
            if i >= len(d.profiles):
                if i == len(d.profiles):
                    box(rect, PANEL)
                    label(x, y, w, h, "＋ 添加 Agent", 31, MUTED, False, True)
                continue
            profile = d.profiles[i]
            keys = d.groups[i]
            active = d.foreground in keys
            selected = i == d.dial_index
            highlight = selected or (d.dial_index is None and active)
            c = profiles.COLORS[profile["color"]]
            box(rect, c if highlight else PANEL)
            fg = DARK if highlight else c
            icon = d.icons[i]
            offset = 0
            if icon and not icon.isNull():
                p.drawPixmap(x + 26, y + 22, icon)
                offset = 72
            label(
                x + 30 + offset, y + 15, 330 - offset, 69, profile["name"], 39, fg, True
            )
            text = (
                "当前窗口"
                if active
                else f"{len(keys)} 个窗口"
                if len(keys) > 1
                else "已打开"
                if keys
                else "点击启动"
                if profile["launch"]
                else "关联窗口"
            )
            if selected:
                if d.dial_key in keys:
                    number = (
                        f" {sorted(keys).index(d.dial_key) + 1}/{len(keys)}"
                        if len(keys) > 1
                        else ""
                    )
                    text = (
                        "已选 · 当前窗口"
                        if d.dial_key == d.foreground
                        else "已选 · 按下重试"
                    ) + number
                else:
                    text = (
                        "已选 · 按下启动" if profile["launch"] else "已选 · 未匹配窗口"
                    )
            label(
                x + 32,
                y + 89,
                368,
                60,
                text if selected else d.tasks.get(profile["name"], text),
                28,
                DARK if highlight else MUTED,
            )
            line(x + 377, y + 54, x + 400, y + 31, fg, 4)
            line(x + 378, y + 31, x + 400, y + 31, fg, 4)
            line(x + 400, y + 31, x + 400, y + 53, fg, 4)
        label(
            1420,
            0,
            365,
            94,
            "系统音量"
            if d.volume_until
            else "确认发送"
            if d.draft
            else d.route
            if d.stream
            else "极速语音"
            if d.warm
            else "SenseVoice",
            34,
            WHITE,
            True,
        )
        if d.draft:
            label(
                1420,
                93,
                465,
                54,
                d.confirm_name
                + ("  ·  Ctrl+Enter" if d.submit_mode == 1 else "  ·  Enter"),
                26,
                MUTED,
            )
            label(1420, 149, 465, 65, d.draft, 33, WHITE, True)
            box((1420, 221, 470, 108), MINT)
            label(
                1420,
                221,
                470,
                108,
                "请核对文字"
                if time.monotonic() < d.confirm_after
                else f"单击发送  ·  {max(0, int(d.confirm_until - time.monotonic()) + 1)}s",
                33,
                DARK,
                True,
                True,
            )
            box((1420, 345, 470, 110), PANEL)
            label(1420, 345, 470, 110, "取消发送 · 保留文字", 28, AMBER, True, True)
        elif d.volume_until:
            label(1420, 93, 470, 105, "旋转调音量", 45, MINT, True, True)
            label(1420, 196, 470, 96, "单击返回 Agent", 32, WHITE, True, True)
            label(
                1420,
                305,
                470,
                88,
                f"{max(1, int(d.volume_until - time.monotonic()) + 1)} 秒后自动返回",
                26,
                MUTED,
                False,
                True,
            )
        else:
            c = AMBER if d.stream else MINT
            box((1420, 96, 470, 233), "#332a23" if d.stream else "#153636")
            for i, v in enumerate(list(d.levels)):
                h = (
                    5 + int(v * 54)
                    if d.stream
                    else (5, 8, 15, 27, 41, 26, 12, 8, 5)[i % 9]
                    if 9 <= i < 27
                    else 4
                )
                line(1462 + i * 11, 178 - h, 1462 + i * 11, 178 + h, c, 6)
            msg = (
                f"录音 {int(time.monotonic() - d.started):02d}s  ·  "
                + ("松开结束" if d.hold_active else "再按转写")
                if d.stream
                else d.message or ("点击录音" if d.mic else "选择麦克风")
            )
            label(1430, 236, 450, 73, msg, 30, c, True, True)
            if d.stream:
                box((1420, 352, 470, 100), PANEL)
                label(1420, 352, 470, 100, "取消录音", 31, AMBER, True, True)
            else:
                label(1428, 342, 460, 55, d.route, 29, WHITE, True)
                label(
                    1428,
                    398,
                    460,
                    55,
                    d.hw.status + f"  ·  转动 {d.dial_count}  ·  双击调音量",
                    26,
                    MUTED,
                )
    elif d.page == 0:
        schedule = d.schedule
        for i, (name, val) in enumerate([("CPU", d.cpu[-1]), ("内存", d.mem)]):
            x = 473 + i * 318
            label(x, 8, 145, 50, f"{name}  {val:.0f}%", 23, MUTED)
            line(x + 148, 34, x + 274, 34, PANEL, 7)
            if val:
                line(x + 148, 34, x + 148 + 1.26 * val, 34, MINT if not i else AMBER, 7)
        failed = schedule.locked or any(
            not s.startswith(("已同步", "同步中", "授权中"))
            for s in schedule.status.values()
        )
        status = (
            "同步异常"
            if failed
            else "同步中"
            if schedule.running
            else "已同步"
            if schedule.sources
            else "本地"
        )
        label(1180, 8, 200, 50, status, 22, AMBER if failed else MUTED, False, True)
        line(470, 62, 1380, 62, PANEL, 2)
        label(473, 63, 290, 64, f"今日日程  {len(schedule.events)}  ›", 30, WHITE, True)
        upcoming = next(
            (e for e in schedule.events if not e.all_day and e.start > now), None
        )
        if upcoming:
            minutes = int((upcoming.start - now).total_seconds() + 59) // 60
            label(780, 63, 365, 64, f"下一项 · {max(1, minutes)} 分钟后", 23, AMBER)
        label(1161, 63, 132, 64, "⚙ 来源", 24, MUTED, False, True)
        label(1293, 63, 92, 64, "＋", 34, MINT, True, True)
        if not schedule.rows:
            label(475, 127, 890, 57, "点击添加今天的安排", 28, MUTED)
        for i, e in enumerate(schedule.rows):
            y = 127 + i * 57
            active = not e.all_day and e.start <= now < e.end
            past = e.end <= now
            if active:
                box((465, y + 1, 920, 55), "#173839", 13)
            color = MUTED if past else MINT if active else WHITE
            label(
                480,
                y,
                114,
                57,
                "全天" if e.all_day else e.start.strftime("%H:%M"),
                26,
                color,
                active,
            )
            box(
                (596, y + 23, 10, 10),
                MUTED
                if past
                else e.color or (MINT if active else AMBER if e.url else "#77d2f7"),
                5,
            )
            label(626, y, 535, 57, e.title, 27, color, active)
            label(
                1170,
                y,
                207,
                57,
                ("入会 · " if e.url else "") + e.source,
                22,
                MINT if active else MUTED,
                False,
                True,
            )
        label(1420, 0, 355, 95, "专注计时", 34, WHITE, True)
        box((1420, 103, 462, 247), PANEL)
        label(
            1420,
            113,
            462,
            143,
            f"{d.remaining // 60:02d}:{d.remaining % 60:02d}",
            98,
            WHITE,
            True,
            True,
        )
        label(
            1420, 250, 462, 82, "暂停" if d.end else "开始 / 继续", 32, MINT, True, True
        )
        label(1420, 359, 462, 100, "重置 25 分钟", 29, MUTED, False, True)
    else:
        for j, (name, _) in enumerate(ROWS):
            label(466, 40 + j * 146, 190, 115, name, 33, WHITE, True)
        label(1550, 0, 240, 94, "常用程序", 34, WHITE, True)
        for rect, action, i in regions:
            x, y, w, h = rect
            if action == "control":
                row, k = i
                if (row, k) == (0, 1):
                    sound_button(rect)
                    continue
                selected = d.chosen.get(row) == k
                box(rect, MINT if selected else PANEL)
                label(
                    x,
                    y,
                    w,
                    h,
                    ROWS[row][1][k],
                    34,
                    DARK if selected else WHITE if not row or d.hw.ready else MUTED,
                    True,
                    True,
                )
            elif action == "launch":
                box(rect, "#1b3639")
                label(x + 8, y, w - 16, h, d.launch_name(i), 30, MINT, True, True)
        if not d.hw.ready:
            label(470, 444, 970, 32, "旋钮未连接，亮度和灯效不可用", 23, AMBER)
    p.setTransform(d.canvas_transform())
    for i, (n, title) in enumerate(TABS):
        rect = (RAIL + 8, 10 + 116 * i, 170, 110)
        active = n == d.page
        box(rect, MINT if active else PANEL)
        label(*rect, title, 32, DARK if active else WHITE, True, True)
    sound_button((RAIL + 8, 358, 170, 110))
    p.end()
