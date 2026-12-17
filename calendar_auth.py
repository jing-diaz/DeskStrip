"""User-delegated, read-only calendar access."""

import base64
import hashlib
import secrets
import time
import webbrowser
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import requests

FEISHU = "https://open.feishu.cn/open-apis"
REDIRECT = "http://127.0.0.1:18763/callback"


def authorize(client):
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    params = {
        "client_id": client,
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "state": state,
        "scope": "calendar:calendar:readonly offline_access",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            if url.path != "/callback" or query.get("state") != [state]:
                self.send_error(400)
                return
            result["code"] = query.get("code", [""])[0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Return to DeskStrip. You may close this window.")

    with HTTPServer(("127.0.0.1", 18763), Callback) as server:
        server.timeout = 1
        deadline = time.monotonic() + 180
        webbrowser.open(
            "https://accounts.feishu.cn/open-apis/authen/v1/authorize?"
            + urlencode(params)
        )
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if not result.get("code"):
        raise PermissionError
    return {
        "grant_type": "authorization_code",
        "code": result["code"],
        "code_verifier": verifier,
        "redirect_uri": REDIRECT,
    }


def request(method, url, **kwargs):
    response = requests.request(
        method, url, timeout=15, allow_redirects=False, **kwargs
    )
    response.raise_for_status()
    body = response.json()
    if body.get("code", 0) != 0 or body.get("error"):
        raise PermissionError
    return body


def feishu(c, start, end, interactive):
    if interactive or time.time() >= c.get("expiry", 0):
        if interactive:
            grant = authorize(c["location"])
        elif c.get("refresh"):
            grant = {"grant_type": "refresh_token", "refresh_token": c["refresh"]}
        else:
            raise PermissionError
        token = request(
            "POST",
            FEISHU + "/authen/v2/oauth/token",
            json=dict(client_id=c["location"], client_secret=c["token"], **grant),
        )
        c.update(
            access=token["access_token"],
            refresh=token.get("refresh_token", c.get("refresh", "")),
            expiry=time.time() + int(token["expires_in"]) - 120,
        )
    headers = {"Authorization": "Bearer " + c["access"]}
    base = FEISHU + "/calendar/v4/calendars/"
    primary = request("POST", base + "primary", headers=headers, json={})
    calendar = primary["data"]["calendars"][0]["calendar"]["calendar_id"]
    data = request(
        "GET",
        base + quote(calendar, safe="") + "/events/instance_view",
        headers=headers,
        params={"start_time": int(start.timestamp()), "end_time": int(end.timestamp())},
    )

    def stamp(t):
        if t.get("date"):
            return t["date"]
        from datetime import datetime

        return datetime.fromtimestamp(int(t["timestamp"])).isoformat()

    for item in data["data"].get("items") or []:
        if (
            item.get("status") != "cancelled"
            and item.get("self_rsvp_status") != "decline"
        ):
            yield {
                "title": item.get("summary"),
                "start": stamp(item["start_time"]),
                "end": stamp(item["end_time"]),
                "url": (item.get("vchat") or {}).get("meeting_url"),
            }


def outlook(c, start, end, interactive):
    import msal

    cache = msal.SerializableTokenCache()
    if not interactive:
        cache.deserialize(c.get("cache", ""))
    app = msal.PublicClientApplication(c["location"], token_cache=cache, timeout=15)
    scopes = ["Calendars.Read"]
    accounts = app.get_accounts()
    if interactive:
        result = app.acquire_token_interactive(scopes, timeout=180)
    else:
        result = (
            app.acquire_token_silent(scopes, account=accounts[0]) if accounts else None
        )
    if not result or not result.get("access_token"):
        raise PermissionError
    c["cache"] = cache.serialize()
    headers = {"Authorization": "Bearer " + result["access_token"]}
    url = "https://graph.microsoft.com/v1.0/me/calendarView"
    params = dict(
        startDateTime=start.astimezone().isoformat(),
        endDateTime=end.astimezone().isoformat(),
        **{
            "$select": "subject,start,end,isAllDay,isCancelled,onlineMeeting,responseStatus",
            "$top": 100,
        },
    )
    while url:
        if (
            urlsplit(url).scheme != "https"
            or urlsplit(url).hostname != "graph.microsoft.com"
        ):
            raise ValueError
        page = request("GET", url, headers=headers, params=params)
        for item in page["value"]:
            if (
                item.get("isCancelled")
                or (item.get("responseStatus") or {}).get("response") == "declined"
            ):
                continue

            whole = item.get("isAllDay")

            def stamp(t, all_day=whole):
                value = t["dateTime"]
                return value[:10] if all_day else value.rstrip("Z") + "Z"

            yield {
                "title": item.get("subject"),
                "start": stamp(item["start"]),
                "end": stamp(item["end"]),
                "url": (item.get("onlineMeeting") or {}).get("joinUrl"),
            }
        url = page.get("@odata.nextLink")
        params = None


def events(config, day, interactive):
    adapter = outlook if config["kind"] == "Outlook" else feishu
    return adapter(config, day, day + timedelta(days=1), interactive)
