"""Läuft gegen ein echtes Test-Moodle aus tests_app/moodle (nie gegen ein Schul-Moodle). Ohne MOODLE_TEST_URL übersprungen."""
import asyncio
import os
import sys
from pathlib import Path

import pytest

URL = os.environ.get("MOODLE_TEST_URL")
pytestmark = pytest.mark.skipif(not URL, reason="kein Test-Moodle (MOODLE_TEST_URL)")
os.environ["ALLOW_HTTP"] = "1"
sys.path.insert(0, os.environ.get("APP_DIR", str(Path(__file__).parent.parent / "course_bridge_app")))
import client  # noqa: E402
import server  # noqa: E402


def use(tmp, **opts):
    server.moodle = client.Moodle({"moodle_url": URL, "username": "schueler", "password": "Schueler-Test-1", **opts}, tmp)
    return server.moodle


def go(coro):
    return asyncio.run(coro)


def test_alles_lesbar(tmp_path):
    use(tmp_path)

    async def run():
        assert (await server.status())["connected"]
        kurse = await server.courses()
        assert len(kurse) == 30
        bio = next(k["course_id"] for k in kurse if k["name"] == "Biologie EF")
        r = await server.overview(3)
        auf = {a["name"]: a for a in r["assignments"]["assignments"]}
        assert auf["Steckbrief Zelle"]["status"].startswith("done") and auf["Protokoll Versuch"]["status"] == "open"
        assert [a["title"] for a in r["announcements"]["announcements"]] == ["Hausaufgabe"]
        assert any("Test Zellen" in f["what"] for f in r["deadlines"]["deadlines"])
        acts = {a.get("name"): a for s in (await server.course_content(bio))["sections"] for a in s["activities"]}
        assert {"page", "book", "folder", "link", "text", "glossary", "assignment", "quiz", "file"} <= {a["type"] for a in acts.values()}
        assert sorted(f["name"] for f in acts["Buch Zellbiologie"]["files"]) == ["Die Zelle", "Zellkern"]
        texts = {}
        for a in acts.values():
            for f in a.get("files") or []:
                if f.get("file_id"):
                    texts[f["name"]] = (await server.read_file(f["file_id"]))["text"]
        assert "Diffusion" in texts["Blatt ä #1.pdf"] and "Gescannte Aufgabe" in texts["Tafel.heic"]
        assert "Membran" in texts["Lernseite Osmose"] and "Zellkern" in texts["Zellkern"]
        assert "Wort | 42" in texts["tabelle.xlsx"] and "Zwei & drei" in texts["text.docx"]
        g = await server.glossary(bio, "membran")
        assert [e["term"] for e in g[0]["entries"]] == ["Osmose"]
        assert (await server.search("osmose"))["count"] >= 1
        assert len((await server.new_materials(3, 100))["new"]) >= 60
        await server.notifications()
    go(run())


def test_falsches_passwort(tmp_path):
    use(tmp_path, password="falsch-falsch")
    for _ in range(2):
        with pytest.raises(client.MoodleError, match="Wrong username"):
            go(server.courses())
