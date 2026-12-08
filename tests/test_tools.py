"""The read-only tools against a fake Moodle (no Home Assistant needed)."""
import time

import httpx
import pytest

from custom_components.course_bridge import reader
from custom_components.course_bridge.moodle import ALLOWED, AuthFailed, Moodle, MoodleError, parse_token
from custom_components.course_bridge.tools import CourseTools

from .fake_moodle import FILES, Fake, sso


@pytest.fixture
async def http(socket_enabled):
    async with httpx.AsyncClient() as c:
        yield c


@pytest.fixture
def f(socket_enabled):
    fake = Fake()
    yield fake
    fake.close()


def tools(fake, http, **kw):
    args = {"username": "u", "password": "pw"} | kw
    return CourseTools(Moodle(http, fake.url, **args))


async def test_everything_once(http, f):
    t = tools(f, http)
    assert (await t.status())["connected"]
    assert (await t.courses())[0]["name"] == "Bio & EF"
    o = await t.overview(30)
    assert set(o) == {"new_materials", "assignments", "deadlines", "announcements", "unread_notifications"}
    assert all("not_available" not in str(v)[:30] for v in o.values())
    new = (await t.new_materials(30))["new"]
    pdf = next(x for x in new if x["name"].endswith(".pdf"))
    r = await t.read_file(pdf["file_id"])
    assert "Diffusion" in r["text"]
    assert (await t.search("diffusion"))["count"] >= 1
    assert f.logins == 1
    assert set(f.calls) <= ALLOWED


async def test_wrong_password_only_one_attempt(http, f):
    t = tools(f, http, password="geheim123")
    for _ in range(3):
        with pytest.raises(AuthFailed) as err:
            await t.courses()
        assert "geheim123" not in str(err.value)
    assert f.logins == 1


async def test_expired_token_is_renewed(http, f):
    t = tools(f, http, token="abgelaufen")  # Moodle reports an expired token as accessexception
    assert (await t.courses())[0]["name"] == "Bio & EF"
    assert f.logins == 1


async def test_sso_token(http, f):
    t = tools(f, http, username="", password="", token=parse_token(sso("good")), fixed_token=True)
    assert (await t.status())["connected"] and f.logins == 0
    t = tools(f, http, username="", password="", token=parse_token(sso("abgelaufen")), fixed_token=True)
    with pytest.raises(AuthFailed, match="expired"):
        await t.status()


def test_token_link_from_browser_error():
    link = sso("good")
    assert parse_token(f"Failed to launch '{link}' because the scheme does not have a registered handler.") == "good"


async def test_maintenance_and_wrong_address(http, f):
    f.mode = "wartung"
    with pytest.raises(MoodleError, match="maintenance"):
        await tools(f, http).courses()
    f.mode = "kein_moodle"
    with pytest.raises(MoodleError, match="no Moodle"):
        await tools(f, http).courses()


async def test_only_allowed_functions(http):
    with pytest.raises(MoodleError, match="not allowed"):
        await Moodle(http, "https://x.example", "u", "pw").call("mod_assign_submit_for_grading")


@pytest.mark.parametrize("name,part", [("text.docx", "Zwei & drei"), ("tabelle.xlsx", "Wort | 42"),
                                       ("folien.pptx", "Slide 3"), ("windows.txt", "Übung für Größen"),
                                       ("ohne_endung", "Diffusion"), ("Blatt ä #1.pdf", "Page 1 of 6")])
def test_formats(name, part):
    assert part in reader.read_file(name, FILES[name])[0]


@pytest.mark.parametrize("name,text", [("geschützt.pdf", "password"), ("halb.pdf", "damaged"), ("leer.pdf", "empty"),
                                       ("kaputt.docx", "damaged"), ("scan.png", "text recognition")])
def test_hard_files_clear_message(name, text):
    with pytest.raises(MoodleError, match=text):
        reader.read_file(name, FILES[name])


def test_scanned_pdf_points_to_app():
    assert "text recognition" in reader.read_file("gedreht.pdf", FILES["gedreht.pdf"])[0]


def test_huge_sheet_fast_and_in_parts():
    import io
    import zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", '<workbook xmlns="x"><sheets><sheet name="Data"/></sheets></workbook>')
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="x"><sheetData>' + "".join(
            f'<row r="{r}"><c r="A{r}"><v>{r}</v></c><c r="C{r}" t="inlineStr"><is><t>Row {r}</t></is></c></row>'
            for r in range(1, 200001)) + "</sheetData></worksheet>")
    start = time.monotonic()
    text, hint = reader.read_file("big.xlsx", b.getvalue())
    assert time.monotonic() - start < 2 and "Sheet Data" in text and "1 |  | Row 1" in text and "start=2" in hint
