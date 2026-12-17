"""Quake single-contact reports and logical canvas calibration."""

import time

import hid

RAIL = 1728
TARGETS = ((150, 90), (1770, 90), (150, 390), (1770, 390))


def decode(raw):
    if len(raw) > 1 and raw[0] != 163 and raw[1] == 163:
        raw = raw[1:]
    if len(raw) < 5 or raw[0] != 163 or raw[3] != 26:
        return None
    count = raw[4]
    if count > 5 or len(raw) < 5 + 5 * count:
        return None
    return [
        (raw[i], raw[i + 3] + 256 * raw[i + 4], raw[i + 1] + 256 * raw[i + 2])
        for i in range(5, 5 + 5 * count, 5)
    ]


def map_point(points, x, y):
    (a, b), (c, d), (e, f) = points[:3]
    det = (c - a) * (f - b) - (d - b) * (e - a)
    if abs(det) < 1000:
        raise ValueError("触点过近")
    u = ((x - a) * (f - b) - (y - b) * (e - a)) / det
    v = ((y - b) * (c - a) - (x - a) * (d - b)) / det
    return 150 + 1620 * u, 90 + 300 * v


def valid(points):
    if len(points) != 4:
        return False
    try:
        x, y = map_point(points, *points[3])
    except ValueError:
        return False
    return abs(x - 1770) < 85 and abs(y - 390) < 55


def candidate(d):
    return (d["vendor_id"], d["product_id"], d.get("usage_page"), d.get("usage")) == (
        0x712,
        0x10,
        0xFF73,
        0x71,
    )


class Reader:
    def __init__(self):
        self.port = None
        self.next_scan = 0
        self.last = -1
        self.error = ""
        self.frames = 0
        self.sample = []
        self.contacts = []

    def close(self):
        if self.port:
            self.port.close()
            self.port = None

    def poll(self, extra):
        now = time.monotonic()
        reports = list(extra)
        self.contacts.clear()
        try:
            if not self.port and now >= self.next_scan:
                self.next_scan = now + 5
                items = [d for d in hid.enumerate(0x712, 0x10) if candidate(d)]
                self.error = f"专用接口数量 {len(items)}"
                if len(items) == 1:
                    port = hid.device()
                    port.open_path(items[0]["path"])
                    self.port = port
                    port.set_nonblocking(True)
                    self.error = "已打开专用接口"
            if self.port:
                for _ in range(48):
                    raw = self.port.read(64)
                    if not raw:
                        break
                    reports.append(raw)
        except (ValueError, OSError) as exc:
            self.error = str(exc)
            self.close()
        point = None
        for raw in reports:
            self.frames += 1
            if len(self.sample) < 4:
                self.sample.append(bytes(raw[:12]).hex())
            data = decode(raw)
            if data is None:
                continue
            if data:
                self.contacts.append(data[0][1:] if len(data) == 1 else None)
            if len(data) == 1 and now - self.last > 0.32:
                point = data[0][1:]
            self.last = now
        return point


class Gesture:
    """Stream rail volume steps and classify other gestures on release."""

    def __init__(self, volume=None):
        self.volume = volume
        self.reset()

    def reset(self):
        self.start = self.end = None
        self.anchor = None
        self.travel = 0
        self.blocked = False
        self.last = 0

    def feed(self, point, now):
        self.last = now
        if point is None:
            self.blocked = True
            return
        if not self.start:
            self.start = point
        self.end = point
        self.travel = max(
            self.travel, abs(point[0] - self.start[0]), abs(point[1] - self.start[1])
        )

        if self.blocked or not self.volume or self.start[0] < RAIL:
            return
        dx, dy = point[0] - self.start[0], point[1] - self.start[1]
        if self.anchor is None:
            if abs(dy) < 40 or abs(dy) <= 1.5 * abs(dx):
                return
            self.anchor = self.start[1]
        steps = int((self.anchor - point[1]) / 40)
        self.anchor -= steps * 40
        for _ in range(abs(steps)):
            self.volume(2 if steps > 0 else 0)

    def finish(self, now, force=False):
        if not force and now - self.last < 0.16:
            return None
        result = None
        if self.start and not self.blocked and self.anchor is None:
            x, y = self.start
            dx, dy = self.end[0] - x, self.end[1] - y
            if abs(dx) >= 150 and abs(dx) > 2 * abs(dy):
                result = ("swipe", 1 if dx < 0 else -1)
            elif 414 <= x <= 1247 and abs(dy) >= 95 and abs(dy) > 1.5 * abs(dx):
                result = ("agents", 1 if dy < 0 else -1)
            elif self.travel < (22 if x >= RAIL else 55):
                result = ("tap", x, y)
        self.reset()
        return result
