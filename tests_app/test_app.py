import asyncio
import os
import sys
from pathlib import Path

import pytest

os.environ["ALLOW_HTTP"] = "1"
for p in (Path(__file__).parent, Path(os.environ.get("APP_DIR", Path(__file__).parent.parent / "course_bridge_app"))):
    sys.path.insert(0, str(p))
import client  # noqa: E402
import reader  # noqa: E402
import server  # noqa: E402
from fake_moodle import FILES, Fake, sso  # noqa: E402

OPTS = {"username": "u", "password": "pw"}


def use(fake, tmp, **opts):
    server.moodle = client.Moodle({**OPTS, "moodle_url": fake.url, **opts}, tmp)
    return server.moodle


def go(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize("sub", ["", "/moodle"])
def test_alles_auf_einmal(tmp_path, sub):
    f = Fake(sub)
    use(f, tmp_path, moodle_url=f.url + "/login/index.php")
    r = go(server.overview(3))
    assert sorted(x["name"] for x in r["new_materials"]["new"]) == ["Blatt ä #1.pdf", "Die Zelle", "Lernseite Osmose", "Zellkern"]
    fertig, offen = r["assignments"]["assignments"]
    assert fertig["status"].startswith("done") and offen["status"] == "open" and offen["files"][0]["file_id"]
    assert [n["title"] for n in r["unread_notifications"]] == ["Neu"]
    assert [x["what"] for x in r["deadlines"]["deadlines"]] == ["Quiz: Zellen", "Abgabe ist fällig"]
    assert [x["title"] for x in r["announcements"]["announcements"]] == ["EVA"]
    assert set(f.calls) <= client.ALLOWED and f.logins == 1
    # löst in Moodle "Rückmeldung angesehen" aus bzw. legt beim Lesen Bewertungsaspekte an
    assert not {"mod_assign_get_submission_status", "gradereport_user_get_grade_items"} & client.ALLOWED


def test_teil_fehlt_rest_bleibt(tmp_path):
    f = Fake()
    f.off = {"mod_forum_get_forums_by_courses", "mod_quiz_get_quizzes_by_courses"}
    use(f, tmp_path)
    r = go(server.overview())
    assert "not allowed" in r["announcements"]["not_available"]
    assert r["deadlines"]["hint"] and r["deadlines"]["deadlines"] and r["assignments"]["assignments"]


def test_kurs_suche_bewertung(tmp_path):
    use(Fake(), tmp_path)

    async def run():
        files = (await server.course_content(1, "Woche 1"))["sections"][0]["activities"][0]["files"]
        assert {"link": "https://example.org/a?b=1&c=2"} in files
        assert any(x.get("name") == "scan.png" for x in files) and not any("fremd" in str(x) for x in files)
        assert (await server.search("bio diffusion"))["count"] == 1 and (await server.search("gibtsnicht"))["count"] == 0
        assert (await server.notifications())[0]["read"] is False
    go(run())


def test_datei_ueber_moodle(tmp_path):
    use(Fake(), tmp_path)

    async def run():
        fid = (await server.new_materials())["new"][0]["file_id"]
        r = await server.read_file(fid)
        assert "Diffusion" in r["text"] and "Gescannte Aufgabe zwei" in r["text"] and r["hint"] == "Continue with start=5."
        for bad in ("http://fremd/a.pdf", "/pluginfile.php/../../config.php", "/webservice/rest/server.php"):
            with pytest.raises(client.MoodleError, match="Invalid"):
                await server.read_file(bad)
        with pytest.raises(client.MoodleError, match="damaged"):
            await server.read_file("/pluginfile.php/1/kaputt.docx")
    go(run())


@pytest.mark.parametrize("name,part", [("text.docx", "Zwei & drei"), ("bild.docx", "Gescannte Aufgabe"), ("scan.png", "Gescannte Aufgabe"), ("tabelle.xlsx", "Wort | 42")])
def test_formate(name, part):
    assert part in reader.read_file(name, FILES[name])[0]


def test_folien_reihenfolge():
    t = reader.read_file("folien.pptx", FILES["folien.pptx"])[0]
    assert t.index("Nummer 2") < t.index("Nummer 10")


def test_unbekannter_typ():
    with pytest.raises(client.MoodleError):
        reader.read_file("film.mp4", b"x")


def test_falsches_passwort_nur_ein_versuch(tmp_path):
    f = Fake()
    use(f, tmp_path, password="falsch")

    async def run():
        for _ in range(3):
            with pytest.raises(client.MoodleError, match="Wrong username") as e:
                await server.courses()
            assert "pw" not in str(e.value)
    go(run())
    assert f.logins == 1


def test_abgelaufener_token_wird_erneuert(tmp_path):
    f = Fake()
    use(f, tmp_path).token = "alt"
    assert go(server.courses())[0]["name"] == "Bio & EF"
    assert oct((tmp_path / "token.json").stat().st_mode)[-3:] == "600"


def test_nach_12_wochen_abgelaufener_token(tmp_path):
    f = Fake()
    m = use(f, tmp_path)
    m.token = "abgelaufen"  # Moodle meldet das als accessexception, nicht als invalidtoken
    assert go(server.courses())[0]["name"] == "Bio & EF" and f.logins == 1
    datei = go(server.new_materials(30))["new"][0]["file_id"]
    m.token, m.renewed = "abgelaufen", -1e9  # 12 Wochen später, diesmal beim Download
    assert go(server.read_file(datei))["text"] and f.logins == 2


def test_fehlende_freigabe_nicht_dauernd_anmelden(tmp_path):
    f = Fake()
    f.mode = "kein_rest"
    m = use(f, tmp_path)
    for _ in range(3):
        with pytest.raises(client.MoodleError, match="web service"):
            go(m.me(fresh=True))
    assert f.logins == 1


def test_sso_token_abgelaufen(tmp_path):
    f = Fake()
    use(f, tmp_path, username="", password="", token=sso("abgelaufen"))
    with pytest.raises(client.MoodleError, match="expired"):
        go(server.status())
    assert f.logins == 0


def test_sso_link_aus_browser_fehlermeldung():
    link = sso("good")
    assert client.parse_token(f"Failed to launch '{link}' because the scheme does not have a registered handler.") == "good"
    assert client.parse_token("  " + link.rstrip("=") + "%3D" * (len(link) - len(link.rstrip("="))) + "\n") == "good"
    assert client.parse_token("0123456789abcdef0123456789abcdef") == "0123456789abcdef0123456789abcdef"


def test_sso_link(tmp_path):
    f = Fake()
    use(f, tmp_path, username="", password="", token=sso("good"))
    assert go(server.status())["connected"] and f.logins == 0


def test_weiterleitung_schickt_nichts_weiter(tmp_path):
    f = Fake("/moodle")
    use(f, tmp_path, moodle_url=f.url.replace("/moodle", "/weg"))
    with pytest.raises(client.MoodleError, match="anderes.example"):
        go(server.courses())


def test_nur_https_und_nur_erlaubtes(tmp_path, monkeypatch):
    m = use(Fake(), tmp_path)
    with pytest.raises(client.MoodleError):
        go(m.call("mod_assign_submit_for_grading"))
    monkeypatch.delenv("ALLOW_HTTP")
    with pytest.raises(client.MoodleError, match="https"):
        client.Moodle({"moodle_url": "http://x.de"}, tmp_path)


def test_werkzeuge_sind_lesend():
    tools = go(server.app.list_tools())
    assert len(tools) == 12 and all(t.annotations.readOnlyHint and t.description for t in tools)
    assert "file_id" in next(t for t in tools if t.name == "moodle_read_file").inputSchema["properties"]


async def get(ip, path="/"):
    out = []

    async def send(m):
        out.append(m)
    await server.web({"type": "http", "client": (ip, 1), "path": path}, None, send)
    return out


def test_statusseite_nur_ueber_home_assistant(tmp_path):
    use(Fake(), tmp_path)
    assert go(get("10.0.0.9"))[0]["status"] == 403
    use(Fake(), tmp_path)
    ok = go(get(server.INGRESS))
    assert ok[0]["status"] == 200 and "connected" in ok[1]["body"].decode()


@pytest.mark.parametrize("mode,text", [("wartung", "maintenance"), ("wartung_ws", "maintenance"), ("kaputt", "server error")])
def test_wartung_sperrt_nicht(tmp_path, mode, text):
    f = Fake()
    f.mode = mode
    use(f, tmp_path)
    with pytest.raises(client.MoodleError, match=text):
        go(server.courses())
    f.mode = ""  # Wartung vorbei: ohne Neustart weiter
    assert go(server.courses())[0]["name"] == "Bio & EF"


@pytest.mark.parametrize("mode,text", [("kein_moodle", "no Moodle"), ("html", "no Moodle")])
def test_falsche_adresse(tmp_path, mode, text):
    f = Fake()
    f.mode = mode
    use(f, tmp_path)
    with pytest.raises(client.MoodleError, match=text):
        go(server.courses())


def test_falsches_passwort_auch_nach_neustart_kein_versuch(tmp_path):
    f = Fake()
    use(f, tmp_path, password="geheim123")
    with pytest.raises(client.MoodleError, match="Wrong username"):
        go(server.courses())
    use(f, tmp_path, password="geheim123")  # App neu gestartet, Passwort gleich
    with pytest.raises(client.MoodleError, match="Wrong username"):
        go(server.courses())
    assert f.logins == 1
    assert "geheim123" not in (tmp_path / "login_blocked.json").read_text()
    use(f, tmp_path)  # Passwort korrigiert
    assert go(server.courses()) and f.logins == 2


def test_nicht_erreichbar(tmp_path):
    m = client.Moodle({**OPTS, "moodle_url": "http://127.0.0.1:1"}, tmp_path)
    with pytest.raises(client.MoodleError, match="cannot be reached"):
        go(m.me())


@pytest.mark.parametrize("name,part", [
    ("gedreht.pdf", "Gescannte Aufgabe"), ("foto.heic", "Gescannte Aufgabe"), ("handy.jpg", "Gescannte Aufgabe"),
    ("ohne_endung", "Diffusion"), ("windows.txt", "Übung für Größen")])
def test_schwierige_dateien(name, part):
    assert part in reader.read_file(name, FILES[name])[0]


@pytest.mark.parametrize("name,text", [("geschützt.pdf", "password"), ("halb.pdf", "damaged"), ("leer.pdf", "empty"),
                                       ("kaputt.docx", "damaged")])
def test_kaputte_dateien_klare_meldung(name, text):
    with pytest.raises(client.MoodleError, match=text):
        reader.read_file(name, FILES[name])


def test_zeitgrenze_wird_eingehalten():
    import time
    start = time.monotonic()
    text, hint = reader.read_file("Blatt ä #1.pdf", FILES["Blatt ä #1.pdf"], deadline=time.monotonic() + 2)
    assert time.monotonic() - start < 4 and "Diffusion" in text and "start=" in hint


@pytest.mark.parametrize("name", ["Blatt ä #1.pdf", "100% fertig?.docx", "a b+c&d=e.pdf", "Ärger (1).PDF"])
def test_seltsame_dateinamen(tmp_path, name):
    f = Fake()
    fid = use(f, tmp_path).file_id(f.file(name)["fileurl"])
    assert fid and fid.endswith("/" + name)
    FILES[name] = FILES["text.docx"] if name.endswith("docx") else FILES["Blatt ä #1.pdf"]
    assert go(server.read_file(fid))["name"] == name


def test_seiten_buecher_glossare(tmp_path):
    use(Fake(), tmp_path)

    async def run():
        acts = {a.get("name"): a for a in (await server.course_content(1, "Woche 1"))["sections"][0]["activities"]}
        assert [f["name"] for f in acts["Buch Zelle"]["files"]] == ["Die Zelle", "Zellkern"]
        page = acts["Lernseite Osmose"]["files"][0]
        assert page["name"] == "Lernseite Osmose"
        r = await server.read_file(page["file_id"])
        assert "Osmose ist Diffusion" in r["text"] and {"link": "https://example.org/o"} in r["files"]
        g = await server.glossary(1)
        assert [e["term"] for e in g[0]["entries"]] == ["Diffusion", "Osmose"] and g[0]["entries"][0]["definition"] == "Ausbreitung von Teilchen."
        assert [e["term"] for e in (await server.glossary(1, "osmose"))[0]["entries"]] == ["Osmose"]
    go(run())


def test_filter_haengt_und_kein_rest(tmp_path):
    f = Fake()
    f.mode = "filter_haengt"
    use(f, tmp_path)
    assert go(server.courses())[0]["name"] == "Bio & EF"
    f.mode = "kein_rest"
    with pytest.raises(client.MoodleError, match="Moodle app web service"):
        go(use(f, tmp_path).me())


def test_kurs_abschnitte_und_gesperrtes(tmp_path):
    use(Fake(), tmp_path)

    async def run():
        r = await server.course_content(1)
        assert "Large course" in r["hint"] and r["sections"][1]["activities"][0]["files"] == 0
        r = await server.course_content(1, "woche 1")
        acts = r["sections"][0]["activities"]
        assert "hint" not in r and len(r["sections"]) == 1
        assert {"type": "quiz", "name": "Klausur", "locked": "Ab 10.12. verfügbar"}.items() <= next(a for a in acts if a.get("name") == "Klausur").items()
        assert next(a for a in acts if a["type"] == "text") == {"type": "text", "text": "Heft mitbringen!"}
        assert len((await server.course_content(1, "2"))["sections"][0]["activities"]) == 45
        with pytest.raises(client.MoodleError, match="No section"):
            await server.course_content(1, "Ferien")
    go(run())


@pytest.mark.parametrize("opts,mode,text", [
    ({"password": "geheim123"}, "", "Wrong username"), ({}, "wartung", "try again later"), ({}, "kein_rest", "Only the school"),
    ({}, "kein_moodle", "copy the address up to"), ({"username": "", "password": ""}, "", "Configuration"),
    ({"username": "", "password": "", "token": sso("alt")}, "", "moodlemobile://token=")])
def test_statusseite_hilft_bei_jedem_fehler(tmp_path, opts, mode, text):
    f = Fake()
    f.mode = mode
    use(f, tmp_path, **opts)
    page = go(get(server.INGRESS))[1]["body"].decode()
    assert "Not connected yet" in page and text in page and "geheim123" not in page and "prefers-color-scheme:dark" in page


def test_health_ohne_moodle(tmp_path):
    f = Fake()
    use(f, tmp_path)
    r = go(get("10.1.2.3", "/health"))
    assert r[0]["status"] == 200 and r[1]["body"] == b"ok" and f.logins == 0


def test_langsame_kurse_fehlen_nur(tmp_path):
    async def run():
        async def slow(x):
            await asyncio.sleep(5 if x == 2 else 0)
            return x
        res, errors = await server.pool(slow, [1, 2, 3], limit=0.5)
        assert res == [1, 3] and "1 of 3" in errors[0]
    go(run())


def test_unerwartete_antwort_ohne_interna(tmp_path):
    f = Fake()
    use(f, tmp_path)
    f.off = set()
    tools = {t.name: t for t in server.app._tool_manager.list_tools()}
    server.moodle.memo[("mod_assign_get_assignments", ())] = (1e18, {"kaputt": True})
    with pytest.raises(Exception) as e:
        go(tools["moodle_assignments"].run({}))
    assert "unexpected" in str(e.value) and "KeyError" not in str(e.value)


def test_bild_ohne_text_sagt_das():
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("L", (800, 600), 255).save(b, "PNG")
    assert "No text recognized" in reader.read_file("leer.png", b.getvalue())[0]


def test_riesige_tabelle_schnell_und_in_teilen():
    import io
    import time
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns="x"><sheets><sheet name="Daten"/></sheets></workbook>')
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="x"><sheetData>' + "".join(
            f'<row r="{r}"><c r="A{r}"><v>{r}</v></c><c r="C{r}" t="inlineStr"><is><t>Zeile {r}</t></is></c></row>'
            for r in range(1, 200001)) + "</sheetData></worksheet>")
    start = time.monotonic()
    text, hint = reader.read_file("gross.xlsx", b.getvalue())
    assert time.monotonic() - start < 2 and "Sheet Daten" in text and "1 |  | Zeile 1" in text and "start=2" in hint
    text, hint = reader.read_file("gross.xlsx", b.getvalue(), start=3)
    assert "Zeile" in text and "start=4" in hint
    with pytest.raises(reader.OutOfTime):
        reader.read_file("gross.xlsx", b.getvalue(), start=500, deadline=time.monotonic() + 0.2)
