"""Read-only Moodle tools for the LLM (Assist, Claude, ChatGPT, Gemini, Ollama ...)."""
from __future__ import annotations

import asyncio
import html
import json
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

from .moodle import Moodle, MoodleError, plain
from .reader import OutOfTime, read_file

TYPES = {"resource": "file", "folder": "folder", "page": "page", "book": "book", "url": "link", "label": "text",
         "assign": "assignment", "quiz": "quiz", "forum": "forum", "glossary": "glossary", "lesson": "lesson",
         "h5pactivity": "H5P", "choice": "choice", "feedback": "feedback", "workshop": "workshop", "data": "database",
         "wiki": "wiki", "lti": "external tool", "scorm": "SCORM package", "subsection": "subsection",
         "bigbluebuttonbn": "video conference"}


def clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, "", [], {})}


def days(n: Any, hi: int = 365) -> int:
    return max(0, min(int(n), hi)) * 86400


def about(text: str | None, limit: int = 1500) -> str:
    t = plain(text)
    return t[:limit] + (" …" if len(t) > limit else "")


async def pool(fn: Callable[[Any], Awaitable[Any]], items: list, n: int = 6, limit: float = 18) -> tuple[list, list]:
    """Run fn for all items, at most n at a time. One error does not stop the rest, and what is not
    there after `limit` seconds is left out (with a note) instead of failing everything."""
    sem = asyncio.Semaphore(n)

    async def one(x):
        async with sem:
            try:
                return await fn(x), None
            except MoodleError as err:
                return None, str(err)
    tasks = [asyncio.ensure_future(one(x)) for x in items]
    if not tasks:
        return [], []
    done, late = await asyncio.wait(tasks, timeout=limit)
    for t in late:
        t.cancel()
    res = [t.result() for t in tasks if t in done]
    errors = sorted({e for _, e in res if e})
    if late:
        errors.append(f"{len(late)} of {len(tasks)} requests were too slow and are missing. Asking again is faster.")
    return [r for r, e in res if e is None], errors


class CourseTools:
    """All tools. Every method only reads."""

    def __init__(self, moodle: Moodle) -> None:
        self.m = moodle

    # helpers -------------------------------------------------------------------------------------
    def files_of(self, items: list | None) -> list[dict]:
        out = []
        for f in items or []:
            if fid := self.m.file_id(f.get("fileurl")):
                out.append(clean({"name": f.get("filename"), "file_id": fid, "modified": self.m.when(f.get("timemodified"))}))
            elif f.get("type") == "url" and str(f.get("fileurl")).startswith(("https://", "http://")):
                out.append({"name": f.get("filename"), "link": f["fileurl"]})
        return out

    def module_files(self, m: dict) -> list[tuple[int, dict]]:
        """Files of an activity with readable names: pages are named like the page, book chapters like the
        chapter (in book order)."""
        items, order = m.get("contents") or [], {}
        for f in items:
            if f.get("type") == "content" and f.get("filename") == "structure":
                try:
                    flat, todo = [], json.loads(f.get("content") or "[]")
                    while todo:
                        x = todo.pop(0)
                        flat.append(x.get("href"))
                        todo[:0] = x.get("subitems") or []
                    order = {h: i for i, h in enumerate(flat)}
                except (ValueError, AttributeError, TypeError):
                    pass
        out = []
        for f in items:
            if f.get("filename") == "index.html" and m.get("modname") in ("page", "book"):
                f = f | {"filename": plain(f.get("content")) if m["modname"] == "book" and f.get("content") else plain(m["name"])}
            for item in self.files_of([f]):
                key = order.get((f.get("filepath") or "/").strip("/") + "/index.html", len(order))
                out.append((key, f.get("timemodified") or 0, item))
        out.sort(key=lambda x: x[0])
        return [(t, x) for _, t, x in out]

    def linked(self, text: str | None) -> list[dict]:
        """Files and links inside a description text."""
        out, seen = [], set()
        for url in re.findall(r"""(?i)(?:href|src)\s*=\s*["']([^"']+)""", text or ""):
            url = html.unescape(url)
            fid = self.m.file_id(url)
            item = {"name": fid.rsplit("/", 1)[-1], "file_id": fid} if fid else {"link": url}
            if url not in seen and (fid or url.startswith(("https://", "http://"))):
                seen.add(url)
                out.append(item)
        return out[:20]

    async def names(self) -> dict[int, str]:
        return {c["id"]: plain(c["fullname"]) for c in await self.m.courses()}

    async def contents(self, course: dict) -> tuple[dict, list]:
        return course, await self.m.cached("core_course_get_contents", courseid=course["id"])

    def activity(self, m: dict, short: bool = False) -> dict:
        files = [x for _, x in self.module_files(m)] + self.linked(m.get("description"))
        item = {"name": plain(m["name"]), "type": TYPES.get(m.get("modname"), m.get("modname")), "link": m.get("url")}
        if m.get("modname") == "label":  # text block: the name is only the start of the text
            item = {"type": item["type"]}
        if m.get("uservisible") is False:
            item["locked"] = plain(m.get("availabilityinfo")) or "not available yet"
        if short:
            return clean(item | {"files": len(files)})
        return clean(item | {"text": about(m.get("description")), "files": files})

    # tools ---------------------------------------------------------------------------------------
    async def status(self) -> dict:
        i = await self.m.me(fresh=True)
        return {"connected": True, "site": i.get("sitename"), "name": i.get("fullname"), "moodle_version": i.get("release")}

    async def overview(self, days_back: int = 3) -> dict:
        async def part(coro):
            try:
                return await asyncio.wait_for(coro, 24)
            except MoodleError as err:
                return {"not_available": str(err)}
            except TimeoutError:
                return {"not_available": "Moodle was too slow."}
        await self.m.courses()
        new, asg, dl, ann, notes = await asyncio.gather(
            part(self.new_materials(days_back, 20)), part(self.assignments(14, 7)), part(self.deadlines(14)),
            part(self.announcements(days_back)), part(self.notifications(10)))
        if isinstance(notes, list):
            notes = [n for n in notes if not n["read"]] or "no unread notifications"
        return {"new_materials": new, "assignments": asg, "deadlines": dl, "announcements": ann,
                "unread_notifications": notes}

    async def courses(self) -> list[dict]:
        return [clean({"course_id": c["id"], "name": plain(c["fullname"]),
                       "link": f"{self.m.url}/course/view.php?id={c['id']}"}) for c in await self.m.courses()]

    async def course_content(self, course_id: int, section: str = "") -> dict:
        secs = await self.m.cached("core_course_get_contents", courseid=int(course_id))
        want = str(section or "").strip().lower()
        if want:
            secs = [s for i, s in enumerate(secs) if want == str(s.get("section", i)) or want in plain(s.get("name")).lower()]
            if not secs:
                raise MoodleError(f"No section '{section}' found.")
        short = not want and sum(len(s.get("modules", [])) for s in secs) > 40
        out = []
        for s in secs:
            acts = [self.activity(m, short) for m in s.get("modules", [])]
            if acts or s.get("summary"):
                out.append(clean({"section": plain(s["name"]), "number": s.get("section"),
                                  "text": about(s.get("summary"), 300 if short else 1500),
                                  "files": self.linked(s.get("summary")), "activities": acts}))
        hint = "Large course: overview only. Call again with section=<number> for texts and file_id." if short else None
        return clean({"hint": hint, "sections": out})

    async def new_materials(self, days_back: int = 3, limit: int = 40) -> dict:
        since = time.time() - max(86400, days(days_back, 60))
        res, errors = await pool(self.contents, await self.m.courses())
        new = [(t, {"course": plain(c["fullname"]), "activity": plain(m["name"]), **f})
               for c, secs in res for s in secs for m in s.get("modules", []) for t, f in self.module_files(m)
               if t >= since and m.get("uservisible") is not False]
        new.sort(key=lambda x: -x[0])
        return clean({"new": [x for _, x in new[:max(1, min(int(limit), 100))]], "not_readable": errors}) | {"count": len(new)}

    async def search(self, query: str) -> dict:
        words = str(query or "").lower().split()
        if not words:
            raise MoodleError("Please give a search term.")
        res, errors = await pool(self.contents, await self.m.courses())
        hits = []
        for c, secs in res:
            for s in secs:
                for m in s.get("modules", []):
                    files = [x for _, x in self.module_files(m)] + self.linked(m.get("description"))
                    hay = " ".join([c["fullname"], s["name"], m["name"], plain(m.get("description")),
                                    *(f.get("name") or "" for f in files)]).lower()
                    if all(w in hay for w in words):
                        hits.append(clean({"course": plain(c["fullname"]), "section": plain(s["name"]), "name": plain(m["name"]),
                                           "text": about(m.get("description"), 300), "files": files[:15], "link": m.get("url")}))
        return clean({"count": len(hits), "results": hits[:30], "not_readable": errors}) | {"count": len(hits)}

    async def assignments(self, days_ahead: int = 14, days_back: int = 7) -> dict:
        now = time.time()
        lo, hi = now - days(days_back), now + days(days_ahead)
        out = []
        for c in (await self.m.cached("mod_assign_get_assignments"))["courses"]:
            for a in c["assignments"]:
                if lo <= (a.get("duedate") or a.get("timemodified") or 0) <= hi:
                    out.append((a.get("duedate") or 9e12, a["cmid"], clean({
                        "course": plain(c["fullname"]), "name": plain(a["name"]), "due": self.m.when(a.get("duedate")),
                        "text": about(a.get("intro"), 3000),
                        "files": self.files_of(a.get("introattachments")) + self.linked(a.get("intro")),
                        "link": f"{self.m.url}/mod/assign/view.php?id={a['cmid']}"})))
        out.sort(key=lambda x: x[:2])
        total, out = len(out), out[:25]
        # Status from the calendar: Moodle shows "Add submission" only until something is submitted.
        # (mod_assign_get_submission_status would be more exact, but fires "feedback viewed" in Moodle.)
        cal = await self.m.cached("core_calendar_get_action_events_by_timesort", timesortfrom=int(lo) // 300 * 300,
                                  timesortto=int(hi) // 300 * 300 + 300, limitnum=50)
        events = {}  # by course module id, taken from the event link
        for e in cal.get("events") or []:
            m = re.search(r"[?&]id=(\d+)", e.get("url") or "")
            if e.get("modulename") == "assign" and m:
                events[int(m[1])] = e
        complete = len(cal.get("events") or []) < 50
        result = []
        for due, cmid, item in out:
            if cmid in events:
                act = events[cmid].get("action") or {}
                item["status"] = "open" if act.get("actionable", True) else "open, submitting in Moodle is not possible right now"
            elif complete and lo <= due <= hi:
                item["status"] = "done (submitted or marked as done)"
            result.append(item)
        return clean({"assignments": result, "more_not_shown": max(0, total - 25),
                      "hint": "Grades and teacher feedback are in the notifications."})

    async def deadline_events(self, start: int, end: int) -> list[dict]:
        """Raw deadlines between two timestamps (calendar events plus quiz closing times), oldest first."""
        d = await self.m.cached("core_calendar_get_action_events_by_timesort", timesortfrom=start // 300 * 300,
                                timesortto=end // 300 * 300 + 300, limitnum=50)
        out = [{"ts": e["timesort"], "what": plain(e["name"]), "course": plain((e.get("course") or {}).get("fullname")),
                "link": e.get("url"), "uid": f"event-{e.get('id')}"} for e in d["events"] if start <= e["timesort"] <= end]
        known = {e.get("instance") for e in d["events"] if e.get("modulename") == "quiz"}
        kn = await self.names()
        for q in (await self.m.cached("mod_quiz_get_quizzes_by_courses"))["quizzes"]:
            if q.get("coursemodule") not in known and q["id"] not in known and start <= (q.get("timeclose") or 0) <= end:
                out.append({"ts": q["timeclose"], "what": "Quiz: " + plain(q["name"]), "course": kn.get(q["course"]),
                            "link": f"{self.m.url}/mod/quiz/view.php?id={q['coursemodule']}", "uid": f"quiz-{q['id']}"})
        return sorted(out, key=lambda x: x["ts"])

    async def deadlines(self, days_ahead: int = 14) -> dict:
        now = int(time.time())
        end = now + days(days_ahead)
        d = await self.m.cached("core_calendar_get_action_events_by_timesort", timesortfrom=now // 300 * 300,
                                timesortto=end // 300 * 300, limitnum=50)
        out = [(e["timesort"], clean({"what": plain(e["name"]), "course": plain((e.get("course") or {}).get("fullname")),
                                      "when": self.m.when(e["timesort"]), "link": e.get("url")})) for e in d["events"]]
        known, warn = {e.get("instance") for e in d["events"] if e.get("modulename") == "quiz"}, None
        try:
            kn = await self.names()
            for q in (await self.m.cached("mod_quiz_get_quizzes_by_courses"))["quizzes"]:
                if q.get("coursemodule") not in known and q["id"] not in known and now <= (q.get("timeclose") or 0) <= end:
                    out.append((q["timeclose"], clean({"what": "Quiz: " + plain(q["name"]), "course": kn.get(q["course"]),
                                                       "when": self.m.when(q["timeclose"]),
                                                       "link": f"{self.m.url}/mod/quiz/view.php?id={q['coursemodule']}"})))
        except MoodleError as err:
            warn = f"Quizzes: {err}"
        return clean({"hint": warn}) | {"deadlines": [x for _, x in sorted(out, key=lambda x: x[0])]}

    async def announcements(self, days_back: int = 7) -> dict:
        since, kn = time.time() - max(86400, days(days_back, 120)), await self.names()
        forums = [f for f in await self.m.cached("mod_forum_get_forums_by_courses") if f.get("type") == "news" and f["course"] in kn]

        async def one(f):
            d = await self.m.cached("mod_forum_get_forum_discussions", forumid=f["id"], page=0, perpage=10)
            return [(p.get("created") or 0, clean({"course": kn[f["course"]], "title": plain(p.get("name")), "by": p.get("userfullname"),
                                                   "when": self.m.when(p.get("created")), "text": about(p.get("message"), 2500),
                                                   "files": self.files_of(p.get("attachments")) + self.linked(p.get("message"))}))
                    for p in d["discussions"] if max(p.get("created") or 0, p.get("modified") or 0) >= since]
        res, errors = await pool(one, forums)
        out = sorted((x for r in res for x in r), key=lambda x: -x[0])
        return clean({"announcements": [x for _, x in out[:30]], "not_readable": errors}) | {"announcements": [x for _, x in out[:30]]}

    async def glossary(self, course_id: int, query: str = "") -> list[dict]:
        course_id, query = int(course_id), str(query or "").strip()
        gl = (await self.m.cached("mod_glossary_get_glossaries_by_courses", **{"courseids[0]": course_id}))["glossaries"]

        async def one(g):
            if query:
                d = await self.m.cached("mod_glossary_get_entries_by_search", id=g["id"], query=query, fullsearch=1, limit=30)
            else:
                d = await self.m.cached("mod_glossary_get_entries_by_letter", id=g["id"], letter="ALL", limit=100)
            return clean({"glossary": plain(g["name"]), "count": d.get("count"), "entries": [
                clean({"term": plain(e.get("concept")), "definition": about(e.get("definition"), 800),
                       "files": self.files_of(e.get("attachments")) + self.linked(e.get("definition"))})
                for e in d.get("entries") or []]})
        res, errors = await pool(one, [g for g in gl if g.get("course") in (None, course_id)])
        if errors and not res:
            raise MoodleError(errors[0])
        return res

    async def notifications(self, limit: int = 15) -> list[dict]:
        d = await self.m.call("message_popup_get_popup_notifications", useridto=0, newestfirst=1,
                              limit=max(1, min(int(limit), 50)), offset=0)
        return [clean({"title": plain(n.get("subject")), "text": about(n.get("smallmessage") or n.get("text"), 600),
                       "when": self.m.when(n.get("timecreated")), "link": n.get("contexturl")}) | {"read": bool(n.get("read"))}
                for n in d["notifications"]]

    async def read_file(self, file_id: str, start: int = 1, executor=None) -> dict:
        deadline = time.monotonic() + 24
        raw = await self.m.download(str(file_id), deadline - 8)
        name = str(file_id).rsplit("/", 1)[-1]
        loop = asyncio.get_running_loop()
        try:
            text, hint = await loop.run_in_executor(executor, read_file, name, raw, max(1, int(start)), deadline)
        except OutOfTime:
            raise MoodleError("Reading takes too long (very large file). Please open it in Moodle.") from None
        except MoodleError:
            raise
        except Exception:  # noqa: BLE001  odd files must never break the conversation
            raise MoodleError("This file could not be read. Please open it in Moodle.") from None
        return clean({"name": name, "text": text, "hint": hint})
