import time

import hid


def matches(d):
    return (
        (d["vendor_id"], d["product_id"]) in {(0x5012, 0x6817), (0x4158, 0x514B)}
        and d.get("usage_page") == 0xFF60
        and d.get("usage") == 0x61
    )


def packet(flag, *data):
    return bytes([0, 163, len(data) + 1, flag, *data, (flag + sum(data)) % 255]).ljust(
        33, b"\0"
    )


def parse(raw):
    if raw and raw[0] == 0:
        raw = raw[1:]
    if len(raw) < 6 or raw[0] != 163:
        return
    n = raw[1]
    for size in (n, n - 1):
        if (
            3 <= size <= 29
            and len(raw) > size + 2
            and sum(raw[2 : 2 + size]) % 255 == raw[2 + size]
        ):
            return tuple(raw[2:5])


class Quake:
    def __init__(self):
        self.port = None
        self.touch_reports = []
        self.next_scan = self.ping = self.verify_until = 0
        self.status = "搜索旋钮"

    @property
    def ready(self):
        return self.port is not None and not self.verify_until

    def wake(self):
        self.port.write(packet(1, 4, 1))
        self.port.write(packet(2, 5))
        self.check_backlight = True
        self.verify_until = self.ping = 0
        self.status = "旋钮已连接"

    def close(self):
        if self.port:
            self.port.close()
        self.port = None

    def poll(self):
        now = time.monotonic()
        self.touch_reports.clear()
        events = []
        try:
            if not self.port and now >= self.next_scan:
                self.next_scan = now + 5
                items = list(filter(matches, hid.enumerate()))
                if len(items) != 1:
                    self.status = "旋钮未连接" if not items else "发现多个旋钮"
                    return events
                port = hid.device()
                port.open_path(items[0]["path"])
                port.set_nonblocking(True)
                self.port = port
                if "QUAKE" in (items[0].get("product_string") or "").upper():
                    self.wake()
                else:
                    # Some Windows descriptors omit the product name.
                    self.verify_until = now + 2
                    self.status = "验证控制器"
                    self.port.write(packet(2, 46))
            if self.port:
                if self.verify_until and now >= self.verify_until:
                    self.close()
                    self.status = "控制器未响应"
                    return events
                if self.ready and now >= self.ping:
                    self.port.write(packet(2, 239))
                    self.ping = now + 12
                for _ in range(24):
                    raw = self.port.read(33)
                    if not raw:
                        break
                    if self.ready and (
                        raw[:1] == [163]
                        and raw[3:4] == [26]
                        or raw[1:2] == [163]
                        and raw[4:5] == [26]
                    ):
                        self.touch_reports.append(raw)
                        continue
                    event = parse(raw)
                    if self.verify_until:
                        if event and event[:2] == (0x55, 46):
                            self.wake()
                        continue
                    if event and event[:2] == (85, 5) and self.check_backlight:
                        self.check_backlight = False
                        if event[2] == 0:
                            self.port.write(packet(1, 5, 180))
                    if event and event[0] == 3:
                        events.append(event[1:])
        except (OSError, ValueError) as error:
            self.close()
            self.status = "旋钮连接失败"
            print(error)
        return events
