import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import agenda

DAY = datetime(2026, 12, 17)


class CalendarTests(unittest.TestCase):
    def test_compact_rows(self):
        events = list(
            agenda.manual([f"{i}:00 工作{i}" for i in range(8, 17)] + ["待办"], DAY)
        )
        rows = agenda.visible(events, DAY.replace(hour=10, minute=5))
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0].title, "工作10")
        self.assertEqual(agenda.visible(events, DAY.replace(hour=20))[-1].title, "待办")

    def test_merge(self):
        e = list(agenda.manual(["9:00-10:00 同步", "全天安排"], DAY))
        e.append(
            agenda.parse(
                {
                    "title": "同步",
                    "start": "2026-12-17T09:00",
                    "url": "https://example.com",
                },
                "API",
            )
        )
        e.append(agenda.parse({"title": "昨天", "start": "2026-12-16"}, "API"))
        merged = agenda.merge(e, DAY)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[1].url, "https://example.com")
        self.assertEqual(
            agenda.parse({"start": "2026-12-17", "url": "file:///a"}, "API").url, ""
        )

    def test_recurrence(self):
        raw = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:event1
DTSTART:20261216T090000
DTEND:20261216T100000
RRULE:FREQ=DAILY;COUNT=3
SUMMARY:Standup
END:VEVENT
END:VCALENDAR"""
        items = list(agenda.ics(raw, DAY))
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["start"].startswith("2026-12-17T09:00"))

    def test_file(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "today.json"
            file.write_text(
                json.dumps(
                    {
                        "events": [
                            {
                                "title": "跨夜",
                                "start": "2026-12-16T23:00",
                                "end": "2026-12-17T01:00",
                            }
                        ]
                    }
                )
            )
            items = agenda.fetch(
                {"kind": "JSON 文件", "name": "AI", "location": str(file)}, DAY
            )
            self.assertEqual(items[0]["source"], "AI")

    @patch("requests.get")
    def test_api(self, get):
        get.return_value.content = b'{"title":"plan","start":"2026-12-17"}'
        config = {
            "kind": "API",
            "name": "AI",
            "location": "https://example.org",
            "token": "test",
        }
        self.assertTrue(agenda.fetch(config, DAY)[0]["all_day"])
        self.assertEqual(
            get.call_args.kwargs["headers"]["Authorization"], "Bearer test"
        )

    @patch("calendar_auth.request")
    def test_feishu(self, request):
        request.side_effect = [
            {"access_token": "access", "refresh_token": "new", "expires_in": 7200},
            {"data": {"calendars": [{"calendar": {"calendar_id": "id"}}]}},
            {
                "data": {
                    "items": [
                        {
                            "summary": "meeting",
                            "start_time": {"timestamp": str(int(DAY.timestamp()))},
                            "end_time": {"timestamp": str(int(DAY.timestamp() + 3600))},
                            "vchat": {"meeting_url": "https://example.com"},
                        }
                    ]
                }
            },
        ]
        config = {
            "kind": "飞书",
            "location": "app",
            "token": "secret",
            "refresh": "old",
            "name": "飞书",
        }
        self.assertEqual(agenda.fetch(config, DAY)[0]["url"], "https://example.com")
        self.assertEqual(config["refresh"], "new")

    @patch("msal.PublicClientApplication")
    @patch("calendar_auth.request")
    def test_outlook(self, request, app):
        app.return_value.acquire_token_interactive.return_value = {
            "access_token": "access"
        }
        request.side_effect = [
            {
                "value": [{"isCancelled": True}],
                "@odata.nextLink": "https://graph.microsoft.com/next",
            },
            {
                "value": [
                    {
                        "subject": "meeting",
                        "isAllDay": True,
                        "start": {"dateTime": "2026-12-17T00:00:00"},
                        "end": {"dateTime": "2026-12-18T00:00:00"},
                    }
                ]
            },
        ]
        items = agenda.fetch(
            {"kind": "Outlook", "name": "Office", "location": "id"}, DAY, True
        )
        self.assertEqual(items[0]["title"], "meeting")
        self.assertTrue(items[0]["all_day"])


class ScheduleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import desk

        desk.app = desk.QApplication.instance() or desk.QApplication([])

    def setUp(self):
        import desk

        self.panel = desk.Desk(True)
        self.panel.agenda = list
        self.panel.page = 0
        self.schedule = self.panel.schedule
        self.addCleanup(self.panel.close)

    def test_offline_and_stale(self):
        schedule = self.schedule
        day = datetime.now().date().isoformat()
        config = {
            "name": "test",
            "date": day,
            "events": [{"start": day, "title": "cached"}],
        }
        schedule.sources["demo"] = config
        schedule.received("demo", config, "网络异常")
        self.assertEqual(schedule.rows[0].title, "cached")
        schedule.received("demo", dict(config, date="2000-01-01"), "网络异常")
        self.assertEqual(schedule.rows, [])
        schedule.sources.clear()
        schedule.received("demo", config, "已同步")
        self.assertEqual(schedule.rows, [])

    def test_buttons(self):
        from PySide6.QtCore import Qt

        import dashboard

        with (
            patch.object(self.schedule, "manage") as manage,
            patch.object(self.schedule, "edit") as edit,
            patch.object(self.schedule, "show_all") as show,
        ):
            for x in (1220, 1340, 565):
                self.panel.click_at(x * dashboard.SCALE, 92, Qt.LeftButton)
            manage.assert_called_once()
            edit.assert_called_once()
            show.assert_called_once()
