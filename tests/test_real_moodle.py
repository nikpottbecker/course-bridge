"""Runs against a real test Moodle from tests_app/moodle (never against a school's Moodle).
Skipped without MOODLE_TEST_URL. All data there is made up."""
import os

import httpx
import pytest

from custom_components.course_bridge.moodle import AuthFailed, Moodle
from custom_components.course_bridge.tools import CourseTools

URL = os.environ.get("MOODLE_TEST_URL")
needs_moodle = pytest.mark.skipif(not URL, reason="no test Moodle (MOODLE_TEST_URL)")


@pytest.fixture
async def http(socket_enabled):
    # IPv4 only: the test framework allows 127.0.0.1, and localhost may resolve to ::1 first
    async with httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(local_address="0.0.0.0")) as c:
        yield c


@needs_moodle
async def test_everything_readable(http):
    t = CourseTools(Moodle(http, URL, "schueler", "Schueler-Test-1"))
    assert (await t.status())["connected"]
    courses = await t.courses()
    assert len(courses) == 30
    bio = next(c["course_id"] for c in courses if c["name"] == "Biologie EF")
    o = await t.overview(3)
    asg = {a["name"]: a for a in o["assignments"]["assignments"]}
    assert asg["Steckbrief Zelle"]["status"].startswith("done") and asg["Protokoll Versuch"]["status"] == "open"
    assert [a["title"] for a in o["announcements"]["announcements"]] == ["Hausaufgabe"]
    assert any("Test Zellen" in d["what"] for d in o["deadlines"]["deadlines"])
    acts = {a.get("name"): a for s in (await t.course_content(bio))["sections"] for a in s["activities"]}
    assert {"page", "book", "folder", "link", "text", "glossary", "assignment", "quiz", "file"} <= {a["type"] for a in acts.values()}
    assert sorted(f["name"] for f in acts["Buch Zellbiologie"]["files"]) == ["Die Zelle", "Zellkern"]
    texts = {}
    for a in acts.values():
        for f in a.get("files") or []:
            if f.get("file_id") and not f["name"].endswith((".png", ".heic", ".jpg")):
                texts[f["name"]] = (await t.read_file(f["file_id"]))["text"]
    assert "Diffusion" in texts["Blatt ä #1.pdf"] and "Membran" in texts["Lernseite Osmose"]
    assert "Wort | 42" in texts["tabelle.xlsx"] and "Zwei & drei" in texts["text.docx"]
    g = await t.glossary(bio, "membran")
    assert [e["term"] for e in g[0]["entries"]] == ["Osmose"]
    assert (await t.search("osmose"))["count"] >= 1
    await t.notifications()


@needs_moodle
async def test_wrong_password(http):
    t = CourseTools(Moodle(http, URL, "schueler", "falsch-falsch"))
    for _ in range(2):
        with pytest.raises(AuthFailed, match="Wrong username or password"):
            await t.courses()


def test_same_allowed_functions_as_app():
    import ast
    import re
    from pathlib import Path

    from custom_components.course_bridge.moodle import ALLOWED
    src = (Path(__file__).parent.parent / "course_bridge_app" / "client.py").read_text()
    app = ast.literal_eval(re.search(r"ALLOWED = (\{.*?\})", src, re.S)[1])
    assert set(ALLOWED) == app
