"""Access to Moodle through the official app web service. Read-only."""
import asyncio
import base64
import hashlib
import html
import json
import os
import re
import time
from datetime import datetime
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx

TZ = ZoneInfo("Europe/Berlin")
MAX_FILE = 40 * 1024 * 1024
# The only functions the app may call. None of them changes anything in Moodle or marks anything as viewed
# (checked in the source code and against real Moodle, see tests_app/moodle/). Do NOT add: mod_assign_get_submission_status
# (fires feedback_viewed), gradereport_* (create grade items while reading) and any *_view_* function.
ALLOWED = {
    "core_webservice_get_site_info", "core_enrol_get_users_courses", "core_course_get_contents",
    "mod_assign_get_assignments", "mod_forum_get_forums_by_courses",
    "mod_forum_get_forum_discussions", "mod_quiz_get_quizzes_by_courses",
    "core_calendar_get_action_events_by_timesort", "message_popup_get_popup_notifications",
    "mod_glossary_get_glossaries_by_courses", "mod_glossary_get_entries_by_letter", "mod_glossary_get_entries_by_search",
}


class MoodleError(Exception):
    """Error with a message that is safe to show (never contains credentials)."""


MAINTENANCE = "Moodle is in maintenance mode right now. Please try again later; the app does not need a restart."
OFF_OR_EXPIRED = ("Moodle rejects the token: either it has expired (get a new token link and enter it) "
                  "or the school has not enabled the Moodle app web service.")
OFF = "The school has not enabled the Moodle app web service. Only the school can change that."
# Answers of login/token.php that do not change by themselves: no second attempt with the same credentials.
LOGIN = {
    "invalidlogin": "Wrong username or password, or the school only allows login through another site (SSO).",
    "enablewsdescription": OFF, "servicenotavailable": OFF, "servicerequireslogin": OFF,
    "sitepolicynotagreed": "Please log in to Moodle in a browser once and accept the site policy.",
    "forcepasswordchangenotice": "Please log in to Moodle in a browser once and change your password.",
    "passwordisexpired": "Your Moodle password has expired. Please set a new one in the browser.",
    "restoredaccountresetpassword": "Please reset your Moodle password in the browser first.",
    "usernotfullysetup": "Please log in to Moodle in a browser once and complete your profile.",
    "cannotcreatetoken": "The school does not allow this account to use the Moodle app.",
}
# Answers that only the browser or the school can fix.
CALL = {
    "accessexception": "This request is not allowed on this Moodle.",
    "invalidrecord": "This does not exist (anymore), or you have no access to it.",
    "requireloginerror": "No access to this course.", "coursehidden": "This course is hidden right now.",
    "sitemaintenance": MAINTENANCE, "servicenotavailable": OFF, "enablewsdescription": OFF,
    "sitepolicynotagreed": LOGIN["sitepolicynotagreed"], "usernotfullysetup": LOGIN["usernotfullysetup"],
    "forcepasswordchangenotice": LOGIN["forcepasswordchangenotice"],
}


def private_write(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def when(ts):
    return datetime.fromtimestamp(ts, TZ).strftime("%Y-%m-%d %H:%M") if ts else None


def plain(text):
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text or "")
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def parse_token(value):
    """Accepts a token or the whole moodlemobile://token=... link."""
    value = (value or "").strip()
    if "token=" in value:  # also with text copied around it, e.g. from the browser error message
        value = unquote(re.search(r"token=([A-Za-z0-9+/=%_-]*)", value)[1])
        try:
            parts = base64.b64decode(value + "=" * (-len(value) % 4)).decode().split(":::")
            value = parts[1]
        except (ValueError, IndexError):
            raise MoodleError("The pasted token link is incomplete.") from None
    return value


NOT_MOODLE = "There is no Moodle at this address. Use the address you open Moodle with in your browser."


def unreachable(url, e):
    host = urlsplit(url).netloc
    if "CERTIFICATE" in str(e).upper():
        return f"The security certificate of {host} is invalid, so the app does not connect."
    return f"{host} cannot be reached. Typo in the address, or is the internet down?"


def check_status(r, url):
    if r.is_redirect:
        host = urlsplit(urljoin(url, r.headers.get("location", ""))).netloc
        raise MoodleError(f"Moodle redirects to {host}. Please enter the exact address you open Moodle with in your browser.")
    if r.status_code == 503:
        raise MoodleError(MAINTENANCE)
    if r.status_code in (404, 410):
        raise MoodleError(NOT_MOODLE)
    if r.status_code in (401, 403):
        raise MoodleError(f"Moodle refuses access (status {r.status_code}). The school may block access from outside.")
    if r.status_code == 429:
        raise MoodleError("Moodle is limiting requests right now. Please try again in a minute.")
    if r.status_code >= 500:
        raise MoodleError(f"Moodle has a server error right now (status {r.status_code}). Please try again later.")
    if r.status_code != 200:
        raise MoodleError(f"Moodle answers with status {r.status_code}. Is the address right?")


class Moodle:
    def __init__(self, opts, data):
        url = (opts.get("moodle_url") or "").strip().rstrip("/")
        if url and "://" not in url:
            url = "https://" + url
        url = re.sub(r"/(login|my|course)(/.*)?$", "", url.split("?")[0].split("#")[0])
        url = re.sub(r"/index\.php$", "", url).rstrip("/")
        if url and not url.startswith("https://") and not os.environ.get("ALLOW_HTTP"):
            raise MoodleError("The Moodle address must start with https://")
        self.url, self.bases = url, {url} - {""}
        self.user = (opts.get("username") or "").strip()
        self.password = opts.get("password") or ""
        self.fixed = self.token = parse_token(opts.get("token"))
        self.blocked = self.info = None
        self.lock, self.memo, self.renewed = asyncio.Lock(), {}, -1e9
        self.http = httpx.AsyncClient(timeout=15, follow_redirects=False, limits=httpx.Limits(max_connections=6))
        self.cache = data / "token.json"
        if not self.token and self.cache.exists():
            try:
                c = json.loads(self.cache.read_text())
                if c.get("url") == url and c.get("user") == self.user:
                    self.token = c["token"]
            except (ValueError, KeyError):
                pass
        self.entered = url
        self.lockfile = data / "login_blocked.json"
        self.fingerprint = hashlib.sha256(f"{url}\0{self.user}\0{self.password}".encode()).hexdigest()
        if not self.fixed and self.lockfile.exists():
            try:
                lock = json.loads(self.lockfile.read_text())
                if lock.get("fp") == self.fingerprint:
                    self.blocked = lock["reason"]
            except (ValueError, KeyError):
                pass

    async def post(self, path, **kw):
        if not self.url:
            raise MoodleError("The Moodle address is missing in the app configuration.")
        try:
            r = await self.http.post(self.url + path, **kw)
        except httpx.TimeoutException:
            raise MoodleError("Moodle does not answer in time. Please try again in a moment.") from None
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise MoodleError(unreachable(self.url, e)) from None
        check_status(r, self.url)
        try:
            return r.json()
        except ValueError:
            raise MoodleError(NOT_MOODLE) from None

    async def login(self, old):
        async with self.lock:
            if self.token and self.token != old:
                return
            if self.blocked:
                raise MoodleError(self.blocked)
            if self.fixed:
                self.blocked = "The token is invalid or has expired. Please enter a new one and restart the app."
                raise MoodleError(self.blocked)
            if not self.url or not self.user or not self.password:
                raise MoodleError("Moodle address, username or password is missing in the app configuration.")
            d = await self.post("/login/token.php", data={
                "username": self.user, "password": self.password, "service": "moodle_mobile_app"})
            if not isinstance(d, dict):
                raise MoodleError(NOT_MOODLE)
            if not d.get("token"):
                code = str(d.get("errorcode") or "")
                if code == "sitemaintenance":
                    raise MoodleError(MAINTENANCE)
                if code not in LOGIN and not code:
                    raise MoodleError(NOT_MOODLE)
                # No second attempt with the same credentials, not even after a restart: protects the account from being locked.
                self.blocked = LOGIN.get(code, f"Moodle rejects the login ({code[:40]}).") + \
                    " The app only tries again after you change username or password in the app configuration."
                private_write(self.lockfile, json.dumps({"fp": self.fingerprint, "reason": self.blocked}))
                raise MoodleError(self.blocked)
            self.lockfile.unlink(missing_ok=True)
            self.token, self.renewed = d["token"], time.monotonic()
            private_write(self.cache, json.dumps({"url": self.entered, "user": self.user, "token": self.token}))

    async def renew(self, used, code):
        """New token after invalidtoken or accessexception. An expired token (Moodle default: 12 weeks) shows up
        as accessexception, just like a function that is not enabled. So log in again, but at most once an hour
        (otherwise a missing permission would cause a new login on every call)."""
        if code == "invalidtoken":
            await self.login(used)
            return True
        if code != "accessexception" or self.fixed or time.monotonic() - self.renewed < 3600:
            return False
        await self.login(used)
        return self.token != used

    async def call(self, fn, **args):
        if fn not in ALLOWED:
            raise MoodleError("This function is not allowed.")
        if not self.token:
            await self.login("")
        relogin, filters = True, "1"
        while True:
            used = self.token
            d = await self.post("/webservice/rest/server.php", data={
                "wstoken": used, "wsfunction": fn, "moodlewsrestformat": "json", "moodlewssettingfileurl": "1",
                "moodlewssettingfilter": filters, **args})
            if isinstance(d, dict) and d.get("exception"):
                code = d.get("errorcode")
                if relogin and await self.renew(used, code):
                    relogin = False
                    continue
                if code == "ex_unabletolock" and filters == "1":  # Moodle filters stuck: try once without
                    filters = "0"
                    continue
                if code == "accessexception" and fn == "core_webservice_get_site_info":
                    raise MoodleError(OFF_OR_EXPIRED if self.fixed else OFF)
                if code in CALL:
                    raise MoodleError(CALL[code])
                raise MoodleError(f"Moodle error: {code}: {plain(d.get('message'))[:200]}")
            return d

    async def cached(self, fn, **args):
        key = (fn, tuple(sorted(args.items())))
        hit = self.memo.get(key)
        if hit and time.monotonic() - hit[0] < 300:
            return hit[1]
        value = await self.call(fn, **args)
        if len(self.memo) > 300:
            self.memo.clear()
        self.memo[key] = (time.monotonic(), value)
        return value

    async def me(self, fresh=False):
        if fresh or not self.info:
            self.info = await self.call("core_webservice_get_site_info")
            site = (self.info.get("siteurl") or "").rstrip("/")
            # Same Moodle, different spelling (e.g. subfolder). Never take over another host.
            if site and urlsplit(site)[:2] == urlsplit(self.url)[:2]:
                self.bases.add(site)
                self.url = site
        return self.info

    async def courses(self):
        return await self.cached("core_enrol_get_users_courses", userid=(await self.me())["userid"])

    def file_id(self, url):
        """File id = path inside this Moodle. Links to other sites get none."""
        for base in self.bases:
            if (url or "").startswith(base + "/"):
                u = urlsplit(url[len(base):])
                path = unquote(u.path)
                if path.endswith("/pluginfile.php"):
                    path += parse_qs(u.query).get("file", [""])[0]
                if path.startswith(("/webservice/pluginfile.php/", "/pluginfile.php/")):
                    return path.replace("/webservice/", "/", 1)
        return None

    async def download(self, fid, deadline=None):
        path = "/webservice" + fid.replace("/webservice/pluginfile.php/", "/pluginfile.php/", 1)
        if not path.startswith("/webservice/pluginfile.php/") or ".." in path.split("/"):
            raise MoodleError("Invalid file id.")
        if not self.token:
            await self.login("")
        for attempt in (0, 1):
            used, buf = self.token, bytearray()
            try:
                async with self.http.stream("POST", self.url + quote(path), data={"token": used}) as r:
                    if r.status_code == 404:
                        raise MoodleError("This file no longer exists in Moodle.")
                    if r.status_code != 200:
                        check_status(r, self.url)
                    kind = r.headers.get("content-type", "")
                    async for chunk in r.aiter_bytes():
                        buf += chunk
                        if len(buf) > MAX_FILE:
                            raise MoodleError("The file is larger than 40 MB. Please open it in Moodle.")
                        if deadline and time.monotonic() > deadline:
                            raise MoodleError("The file downloads too slowly. Please try again or open it in Moodle.")
            except httpx.TimeoutException:
                raise MoodleError("Moodle does not deliver the file in time. Please try again in a moment.") from None
            except httpx.HTTPError as e:
                raise MoodleError(f"Download failed ({type(e).__name__}).") from None
            if "json" in kind and b'"errorcode"' in buf[:3000]:
                code = "invalidtoken" if b"invalidtoken" in buf else "accessexception" if b"accessexception" in buf else ""
                if not attempt and await self.renew(used, code):
                    continue
                raise MoodleError("Moodle does not allow access to this file.")
            return bytes(buf)
