"""Read-only access to Moodle through the official mobile app web service."""
from __future__ import annotations

import asyncio
import base64
import html
import re
import time
from collections.abc import Callable
from datetime import datetime, tzinfo
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

import httpx

MAX_FILE = 40 * 1024 * 1024
ALLOW_HTTP = False  # only for tests against a local fake Moodle
# The only web service functions this integration may call. None of them changes anything in Moodle or marks
# anything as viewed (checked against the Moodle source and a real Moodle 4.1-5.0, see tests/moodle).
# Never add: mod_assign_get_submission_status (fires feedback_viewed), gradereport_* (create grade items
# while reading) and any *_view_* function (marks things as viewed).
ALLOWED = frozenset({
    "core_webservice_get_site_info", "core_enrol_get_users_courses", "core_course_get_contents",
    "mod_assign_get_assignments", "mod_forum_get_forums_by_courses", "mod_forum_get_forum_discussions",
    "mod_quiz_get_quizzes_by_courses", "core_calendar_get_action_events_by_timesort",
    "message_popup_get_popup_notifications", "mod_glossary_get_glossaries_by_courses",
    "mod_glossary_get_entries_by_letter", "mod_glossary_get_entries_by_search",
})


class MoodleError(Exception):
    """Error with a message that is safe to show (never contains credentials)."""


class AuthFailed(MoodleError):
    """Login failed for a reason that does not fix itself. Never retry with the same credentials."""


class CannotConnect(MoodleError):
    """Moodle is unreachable, in maintenance or temporarily broken. Retrying later is fine."""


MAINTENANCE = "Moodle is in maintenance mode right now. Please try again later."
OFF = "The school has not enabled the Moodle app web service. Only the school can change that."
OFF_OR_EXPIRED = ("Moodle rejects the token: either it has expired (get a new token link) "
                  "or the school has not enabled the Moodle app web service.")
NOT_MOODLE = "There is no Moodle at this address. Use the address you open Moodle with in your browser."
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
CALL = {
    "accessexception": "This request is not allowed on this Moodle.",
    "invalidrecord": "This does not exist (anymore), or you have no access to it.",
    "requireloginerror": "No access to this course.", "coursehidden": "This course is hidden right now.",
    "sitemaintenance": MAINTENANCE, "servicenotavailable": OFF, "enablewsdescription": OFF,
    "sitepolicynotagreed": LOGIN["sitepolicynotagreed"], "usernotfullysetup": LOGIN["usernotfullysetup"],
    "forcepasswordchangenotice": LOGIN["forcepasswordchangenotice"],
}


def plain(text: str | None) -> str:
    """HTML to plain text."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text or "")
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def normalize_url(url: str, allow_http: bool = False) -> str:
    """Turn what people copy from the browser into the Moodle base address."""
    url = (url or "").strip().rstrip("/")
    if url and "://" not in url:
        url = "https://" + url
    url = re.sub(r"/(login|my|course)(/.*)?$", "", url.split("?")[0].split("#")[0])
    url = re.sub(r"/index\.php$", "", url).rstrip("/")
    if not url or not urlsplit(url).netloc:
        raise MoodleError("Please enter the Moodle address.")
    if not url.startswith("https://") and not (allow_http or ALLOW_HTTP):
        raise MoodleError("The Moodle address must start with https://")
    return url


def parse_token(value: str | None) -> str:
    """Accept a plain token or the whole moodlemobile://token=... link (even with text around it)."""
    value = (value or "").strip()
    if "token=" in value:
        value = unquote(re.search(r"token=([A-Za-z0-9+/=%_-]*)", value)[1])
        try:
            value = base64.b64decode(value + "=" * (-len(value) % 4)).decode().split(":::")[1]
        except (ValueError, IndexError):
            raise MoodleError("The pasted token link is incomplete.") from None
    return value


def unreachable(url: str, err: Exception) -> str:
    host = urlsplit(url).netloc
    if "CERTIFICATE" in str(err).upper():
        return f"The security certificate of {host} is invalid, so no connection is made."
    return f"{host} cannot be reached. Typo in the address, or is the internet down?"


def check_status(r: httpx.Response, url: str) -> None:
    if r.is_redirect:
        host = urlsplit(urljoin(url, r.headers.get("location", ""))).netloc
        raise MoodleError(f"Moodle redirects to {host}. Please enter the exact address you open Moodle with.")
    if r.status_code == 503:
        raise CannotConnect(MAINTENANCE)
    if r.status_code in (404, 410):
        raise MoodleError(NOT_MOODLE)
    if r.status_code in (401, 403):
        raise MoodleError(f"Moodle refuses access (status {r.status_code}). The school may block access from outside.")
    if r.status_code == 429:
        raise CannotConnect("Moodle is throttling requests. Please try again in a minute.")
    if r.status_code >= 500:
        raise CannotConnect(f"Moodle has a server error (status {r.status_code}). Please try again later.")
    if r.status_code != 200:
        raise MoodleError(f"Moodle answers with status {r.status_code}. Is the address right?")


class Moodle:
    """Moodle client. Logs in once, keeps the token, renews it only when Moodle rejects it."""

    def __init__(self, http: httpx.AsyncClient, url: str, username: str = "", password: str = "",
                 token: str = "", fixed_token: bool = False, tz: tzinfo | None = None,
                 on_token: Callable[[str], None] | None = None) -> None:
        self.http, self.url, self.bases = http, url, {url}
        self.username, self.password = username.strip(), password
        self.token, self.fixed = token, fixed_token
        self.tz, self.on_token = tz, on_token
        self.blocked: str | None = None
        self.info: dict | None = None
        self.lock, self.memo, self.renewed = asyncio.Lock(), {}, -1e9

    def when(self, ts: int | None) -> str | None:
        return datetime.fromtimestamp(ts, self.tz).strftime("%Y-%m-%d %H:%M") if ts else None

    async def post(self, path: str, **kw) -> object:
        try:
            r = await self.http.post(self.url + path, timeout=15, follow_redirects=False, **kw)
        except httpx.TimeoutException:
            raise CannotConnect("Moodle does not answer in time. Please try again shortly.") from None
        except (httpx.HTTPError, httpx.InvalidURL) as err:
            raise CannotConnect(unreachable(self.url, err)) from None
        check_status(r, self.url)
        try:
            return r.json()
        except ValueError:
            raise MoodleError(NOT_MOODLE) from None

    async def login(self, old: str) -> None:
        async with self.lock:
            if self.token and self.token != old:
                return
            if self.blocked:
                raise AuthFailed(self.blocked)
            if self.fixed:
                self.blocked = "The token is invalid or has expired. Please enter a new one."
                raise AuthFailed(self.blocked)
            if not self.username or not self.password:
                raise AuthFailed("Username or password is missing.")
            d = await self.post("/login/token.php", data={
                "username": self.username, "password": self.password, "service": "moodle_mobile_app"})
            if not isinstance(d, dict):
                raise MoodleError(NOT_MOODLE)
            if not d.get("token"):
                code = str(d.get("errorcode") or "")
                if code == "sitemaintenance":
                    raise CannotConnect(MAINTENANCE)
                if not code:
                    raise MoodleError(NOT_MOODLE)
                # No second attempt with the same credentials: protects the account from being locked.
                self.blocked = LOGIN.get(code, f"Moodle rejects the login ({code[:40]}).")
                raise AuthFailed(self.blocked)
            self.token, self.renewed = d["token"], time.monotonic()
            if self.on_token:
                self.on_token(self.token)

    async def renew(self, used: str, code: str) -> bool:
        """New token after invalidtoken or accessexception. An expired token (Moodle default: 12 weeks)
        is reported as accessexception, exactly like a missing permission. So log in again, at most once
        an hour (otherwise a missing permission would cause a new login on every call)."""
        if code == "invalidtoken":
            await self.login(used)
            return True
        if code != "accessexception" or self.fixed or time.monotonic() - self.renewed < 3600:
            return False
        await self.login(used)
        return self.token != used

    async def call(self, fn: str, **args) -> object:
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
                    raise AuthFailed(OFF_OR_EXPIRED) if self.fixed else MoodleError(OFF)
                if code == "sitemaintenance":
                    raise CannotConnect(MAINTENANCE)
                if code in CALL:
                    raise MoodleError(CALL[code])
                raise MoodleError(f"Moodle error: {code}: {plain(d.get('message'))[:200]}")
            return d

    async def cached(self, fn: str, **args) -> object:
        key = (fn, tuple(sorted(args.items())))
        hit = self.memo.get(key)
        if hit and time.monotonic() - hit[0] < 300:
            return hit[1]
        value = await self.call(fn, **args)
        if len(self.memo) > 300:
            self.memo.clear()
        self.memo[key] = (time.monotonic(), value)
        return value

    async def me(self, fresh: bool = False) -> dict:
        if fresh or not self.info:
            self.info = await self.call("core_webservice_get_site_info")
            site = (self.info.get("siteurl") or "").rstrip("/")
            # Same Moodle, different spelling (e.g. sub folder). Never take over a foreign host.
            if site and urlsplit(site)[:2] == urlsplit(self.url)[:2]:
                self.bases.add(site)
                self.url = site
        return self.info

    async def courses(self) -> list[dict]:
        return await self.cached("core_enrol_get_users_courses", userid=(await self.me())["userid"])

    def file_id(self, url: str | None) -> str | None:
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

    async def download(self, fid: str, deadline: float | None = None) -> bytes:
        path = "/webservice" + fid.replace("/webservice/pluginfile.php/", "/pluginfile.php/", 1)
        if not path.startswith("/webservice/pluginfile.php/") or ".." in path.split("/"):
            raise MoodleError("Invalid file id.")
        if not self.token:
            await self.login("")
        for attempt in (0, 1):
            used, buf = self.token, bytearray()
            try:
                async with self.http.stream("POST", self.url + quote(path), data={"token": used}, timeout=15,
                                            follow_redirects=False) as r:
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
                raise CannotConnect("Moodle does not deliver the file in time. Please try again shortly.") from None
            except httpx.HTTPError as err:
                raise CannotConnect(f"Download failed ({type(err).__name__}).") from None
            if "json" in kind and b'"errorcode"' in buf[:3000]:
                code = "invalidtoken" if b"invalidtoken" in buf else "accessexception" if b"accessexception" in buf else ""
                if not attempt and await self.renew(used, code):
                    continue
                raise MoodleError("Moodle does not allow access to this file.")
            return bytes(buf)
        raise MoodleError("Moodle does not allow access to this file.")
