"""Today-only calendar adapters. All comparisons use local wall time."""

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import requests

DAY = timedelta(days=1)


@dataclass
class Event:
    title: str
    start: datetime
    end: datetime
    source: str
    url: str = ""
    all_day: bool = False
    color: str = ""

    def dump(self):
        return dict(
            asdict(self), start=self.start.isoformat(), end=self.end.isoformat()
        )


def local(value):
    dt = datetime.fromisoformat(value)
    return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt


def parse(item, source):
    start = local(item["start"])
    whole = item.get("all_day", len(item["start"]) == 10)
    end = (
        local(item["end"])
        if item.get("end")
        else start + (DAY if whole else timedelta(minutes=30))
    )
    title = str(item.get("title") or "未命名日程").strip()
    url = str(item.get("url") or "")
    if urlsplit(url).scheme != "https" or not urlsplit(url).hostname:
        url = ""
    color = str(item.get("color", ""))
    return Event(
        title,
        start,
        end,
        str(item.get("source") or source),
        url,
        whole,
        color if re.fullmatch("#[a-fA-F0-9]{6}", color) else "",
    )


def manual(lines, day):
    for line in lines:
        if not line.strip():
            continue
        match = re.match(
            r"^([01]?\d|2[0-3]):([0-5]\d)(?:\s*[-–]\s*([01]?\d|2[0-3]):([0-5]\d))?\s+(.+)",
            line.strip(),
        )
        if not match:
            yield Event(line, day, day + DAY, "本地", all_day=True)
            continue
        h, m, h2, m2, title = match.groups()
        start = day.replace(hour=int(h), minute=int(m))
        end = (
            day.replace(hour=int(h2), minute=int(m2))
            if h2
            else start + timedelta(minutes=30)
        )
        yield Event(title, start, end if end > start else end + DAY, "本地")


def merge(events, day):
    found = {}
    for e in events:
        if e.start >= day + DAY or e.end <= day or e.end <= e.start:
            continue
        key = (e.title.strip().casefold(), e.start, e.all_day)
        if key not in found or (e.url and not found[key].url):
            found[key] = e
    return sorted(found.values(), key=lambda e: e.start)


CAPACITY = 6


def visible(events, now):
    timed = [e for e in events if not e.all_day]
    current = [e for e in timed if e.end > now]
    whole = [e for e in events if e.all_day]
    past = [e for e in timed if e.end <= now]
    rows = (current + whole)[:CAPACITY]
    return past[-(CAPACITY - len(rows)) :] + rows if len(rows) < CAPACITY else rows


def ics(data, day):
    import recurring_ical_events
    from icalendar import Calendar
    from tzlocal import get_localzone

    zone = get_localzone()
    start = day.replace(tzinfo=zone)
    for item in recurring_ical_events.of(Calendar.from_ical(data)).between(
        start, start + DAY
    ):
        if str(item.get("STATUS", "")).upper() == "CANCELLED":
            continue
        yield {
            "title": str(item.get("SUMMARY", "")),
            "start": item.decoded("DTSTART").isoformat(),
            "end": item.decoded("DTEND").isoformat() if "DTEND" in item else None,
            "url": str(item.get("URL", "")),
        }


def fetch(config, day, interactive=False):
    kind = config["kind"]
    if kind in ("Outlook", "飞书"):
        import calendar_auth

        items = calendar_auth.events(config, day, interactive)
    else:
        location = config["location"]
        if kind in ("API", "ICS 订阅"):
            location = location.replace("webcal://", "https://", 1)
            u = urlsplit(location)
            if u.scheme != "https" and not (
                u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")
            ):
                raise ValueError("需要 HTTPS")
            headers = (
                {"Authorization": "Bearer " + config["token"]}
                if config.get("token")
                else {}
            )
            response = requests.get(location, headers=headers, timeout=12)
            response.raise_for_status()
            data = response.content
        else:
            data = Path(location).read_bytes()
        if kind.startswith("ICS"):
            items = ics(data, day)
        else:
            obj = json.loads(data)
            items = obj.get("events", [obj]) if isinstance(obj, dict) else obj
    return [e.dump() for e in merge((parse(i, config["name"]) for i in items), day)]
