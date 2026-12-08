"""Turn worksheets into text, in pure Python (runs inside Home Assistant, no system tools).

Every reader gets a deadline (time.monotonic()). What is not done by then continues with `start`,
so that no tool call runs into the time limit of the conversation agent.
Scans and photos need text recognition (OCR): that is only in the Course Bridge app.
"""
from __future__ import annotations

import io
import re
import time
import zipfile
from xml.etree import ElementTree

from .moodle import MoodleError, plain

MAX_TEXT, PDF_PAGES = 20000, 30
IMAGES = ("png", "jpg", "jpeg", "webp", "tif", "tiff", "bmp", "gif", "heic", "heif")
OFFICE = ("docx", "pptx", "xlsx", "odt", "odp", "ods", "docm", "pptm", "xlsm")
BROKEN = "The file is damaged and cannot be read. Please open it in Moodle."
NEEDS_OCR = ("This is a picture or scan. Reading text from pictures needs the Course Bridge app "
             "(text recognition). Please open it in Moodle.")


class OutOfTime(Exception):
    """The deadline has passed."""


def pdf(raw: bytes, start: int, deadline: float) -> tuple[str, str | None]:
    from pypdf import PdfReader  # pylint: disable=import-outside-toplevel
    from pypdf.errors import FileNotDecryptedError, PdfReadError  # pylint: disable=import-outside-toplevel

    try:
        doc = PdfReader(io.BytesIO(raw))
        if doc.is_encrypted and not doc.decrypt(""):
            raise MoodleError("This PDF is password protected. Please open it in Moodle.")
        pages = len(doc.pages)
    except (PdfReadError, FileNotDecryptedError, ValueError, KeyError, OSError):
        raise MoodleError(BROKEN) from None
    if start > pages:
        raise MoodleError(f"The PDF only has {pages} pages.")
    out, done, empty = [], start - 1, 0
    for n in range(start, min(pages, start + PDF_PAGES - 1) + 1):
        if out and time.monotonic() > deadline:
            break
        try:
            text = (doc.pages[n - 1].extract_text() or "").strip()
        except Exception:  # noqa: BLE001  pypdf raises many kinds of errors on odd pages
            text = "(page not readable, please look at it in Moodle)"
        if len(text) < 30:
            empty += 1
            text = text or "(no text on this page: probably a scan or picture)"
        if out and sum(map(len, out)) + len(text) > MAX_TEXT:
            break
        out.append(f"--- Page {n} of {pages} ---\n{text[:MAX_TEXT]}")
        done = n
    if not out:
        raise OutOfTime
    if empty == len(out):
        out.append(NEEDS_OCR)
    return "\n".join(out), f"Continue with start={done + 1}." if done < pages else None


def col(ref: str | None) -> int:
    n = 0
    for ch in re.match(r"[A-Z]*", ref or "")[0]:
        n = n * 26 + ord(ch) - 64
    return max(n - 1, 0)


def sheet(z: zipfile.ZipFile, limit: int, deadline: float) -> str:
    """Read spreadsheets row by row (large Excel files would need lots of memory and time otherwise)."""
    def local(e):
        return e.tag.rsplit("}", 1)[-1]

    def texts(e):
        return "".join(x.text or "" for x in e.iter() if local(x) == "t")

    def each(name, tag):
        with z.open(name) as f:
            for _, e in ElementTree.iterparse(f):
                if local(e) == tag:
                    yield e
                    e.clear()
    shared = [texts(e) for e in each("xl/sharedStrings.xml", "si")] if "xl/sharedStrings.xml" in z.namelist() else []
    titles = []
    if "xl/workbook.xml" in z.namelist():
        titles = [e.get("name") for e in ElementTree.fromstring(z.read("xl/workbook.xml")).iter() if local(e) == "sheet"]
    names = sorted((n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                   key=lambda n: int(re.findall(r"\d+", n)[-1]))
    out, size = [], 0
    for i, name in enumerate(names):
        out.append(f"--- Sheet {titles[i] if len(titles) == len(names) else i + 1} ---")
        for n, row in enumerate(each(name, "row")):
            cells = []
            for c in (e for e in row if local(e) == "c"):
                v = next((x.text or "" for x in c if local(x) == "v"), "")
                v = shared[int(v)] if c.get("t") == "s" and v else texts(c) if c.get("t") == "inlineStr" else v
                cells += [""] * max(0, col(c.get("r")) - len(cells))  # empty cells keep columns in place
                cells.append(v)
            if any(cells):
                out.append(" | ".join(cells).rstrip(" |"))
                size += len(out[-1]) + 1
            if size > limit:
                return "\n".join(out)
            if n % 500 == 0 and time.monotonic() > deadline:
                if size <= limit - MAX_TEXT:
                    raise OutOfTime
                return "\n".join(out) + "\n(The sheet is very large. Please look at the rest in Moodle.)"
    return "\n".join(out)


def word_xml(xml: str) -> str:
    xml = re.sub(r"(?s)<mc:Fallback>.*?</mc:Fallback>", "", xml)  # text boxes would appear twice
    xml = re.sub(r"(?s)<w:(delText|instrText)\b[^>]*>.*?</w:\1>", "", xml)  # deleted text, field codes
    xml = re.sub(r"<(w:tab|text:tab)\b[^>]*/>", "\t", xml)
    xml = re.sub(r"<w:br\b[^>]*/>|<text:line-break/>", "<br>", xml)
    return re.sub(r"</w:tc>", " | ", xml)


def office(raw: bytes, ext: str, deadline: float, limit: int) -> str:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sum(i.file_size for i in z.infolist()) > 150 * 1024 * 1024:
            raise MoodleError("The content of this file is too large.")
        if ext.startswith("xls"):
            return sheet(z, limit, deadline)
        if ext.startswith("ppt"):
            names = sorted((n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                           key=lambda n: int(re.findall(r"\d+", n)[-1]))
        elif ext.startswith("doc"):
            names = ["word/document.xml"] + [n for n in ("word/footnotes.xml", "word/endnotes.xml") if n in z.namelist()]
        else:
            names = ["content.xml"]
        parts = []
        for i, n in enumerate(names, 1):
            text = plain(re.sub(r"</(w:p|a:p|text:p|text:h|w:tr|table:table-row)>", "<br>",
                                word_xml(z.read(n).decode("utf-8", "replace"))))
            if ext.startswith("ppt"):
                text = f"--- Slide {i} ---\n{text}"
            elif "notes" in n and text:
                text = "--- Footnotes ---\n" + text
            parts.append(text)
        text = "\n".join(p for p in parts if p)
        if len(text) < 300 and any("media/" in i or i.startswith("Pictures/") for i in z.namelist()):
            text += "\n(The file mainly contains pictures. " + NEEDS_OCR.split(". ", 1)[1]
        return text


def rtf(raw: bytes) -> str:
    t = raw.decode("latin-1")
    t = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]).decode("cp1252", "replace"), t)
    t = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m[1]) % 65536), t)
    t = re.sub(r"\{\\\*[^{}]*\}|\{\\(fonttbl|colortbl|stylesheet|info)[^{}]*(\{[^{}]*\}[^{}]*)*\}", "", t)
    t = re.sub(r"\\(par|line)\b ?", "\n", t)
    t = re.sub(r"\\tab\b ?", "\t", t)
    t = re.sub(r"\\[a-zA-Z]+-?\d* ?|[{}]", "", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")  # text files from Windows


def sniff(name: str, raw: bytes) -> str:
    """File type from the name, or from the content (files without or with a wrong extension)."""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if b"%PDF-" in raw[:1024]:
        return "pdf"
    if raw[:4] == b"PK\x03\x04" and ext not in OFFICE:
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                n = z.namelist()
                mime = z.read("mimetype").decode(errors="replace") if "mimetype" in n else ""
        except (zipfile.BadZipFile, KeyError, OSError):
            return ext
        for marker, kind in (("word/document.xml", "docx"), ("xl/workbook.xml", "xlsx"), ("ppt/presentation.xml", "pptx")):
            if marker in n:
                return kind
        for marker, kind in (("text", "odt"), ("spreadsheet", "ods"), ("presentation", "odp")):
            if mime.endswith(marker):
                return kind
        return "zip"
    if raw[:5] == b"{\\rtf":
        return "rtf"
    if ext not in IMAGES and (raw[:8] == b"\x89PNG\r\n\x1a\n" or raw[:3] == b"\xff\xd8\xff" or raw[4:12] in (b"ftypheic", b"ftypmif1")):
        return "png"
    return ext


def read_file(name: str, raw: bytes, start: int = 1, deadline: float | None = None) -> tuple[str, str | None]:
    """Return (text, hint). Blocking: run it in an executor."""
    deadline = deadline or time.monotonic() + 20
    if not raw:
        raise MoodleError("The file is empty.")
    ext = sniff(name, raw)
    if ext == "pdf":
        return pdf(raw, start, deadline)
    if ext in OFFICE:
        try:
            text = office(raw, ext, deadline, start * MAX_TEXT + 1)
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, EOFError):
            raise MoodleError(BROKEN) from None
    elif ext in ("doc", "xls", "ppt", "pps"):
        raise MoodleError(f"The old .{ext} format cannot be read here. Please open it in Moodle.")
    elif ext in IMAGES:
        raise MoodleError(NEEDS_OCR)
    elif ext in ("html", "htm"):
        text = plain(decode(raw))
    elif ext in ("txt", "csv", "md", "text"):
        text = decode(raw)
    elif ext == "rtf":
        text = rtf(raw)
    elif ext == "zip":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                text = "The ZIP contains (open them one by one in Moodle):\n" + "\n".join(
                    i.filename for i in z.infolist()[:200] if not i.is_dir())
        except zipfile.BadZipFile:
            raise MoodleError(BROKEN) from None
    else:
        kind = f"of type .{ext}" if ext else "of this kind"
        raise MoodleError(f"Files {kind} cannot be read. Please open it in Moodle.")
    part = text[(start - 1) * MAX_TEXT:start * MAX_TEXT]
    if not part and start > 1:
        raise MoodleError("There is no more text in this file.")
    return part, f"Continue with start={start + 1}." if len(text) > start * MAX_TEXT else None
