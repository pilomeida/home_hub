"""PLAN step 14: an email with no file is itself the paper. Its text (a forwarded message's own header and text
included) is laid out as a plain PDF the Hub makes, so it travels the one path every paper takes: Inbox, guess,
approval, the text layer, search, the name it is filed under. No library beyond the standard one: the PDF uses the
built-in Helvetica in the Windows-1252 code page (Portuguese accents and the euro sign), and the same email always
gives the same bytes, so a second copy is caught as a duplicate."""

from __future__ import annotations

import html
import re
import textwrap
from email.message import EmailMessage
from typing import Optional

MIN_TEXT_CHARS = 40                 # under this an email has nothing worth keeping ("hello", "see attached")
LONG_TEXT_CHARS = 400               # an email this long is a paper in its own right (an order, a booking)
_FORWARD_PREFIX = re.compile(r"^\s*((fwd?|enc|re|res|tr|wg)\s*:\s*)+", re.IGNORECASE)
_LOOKS_HTML = re.compile(r"<!doctype html|<html\b|<body\b|<table\b", re.IGNORECASE)
_UNSAFE = re.compile(r"[^\w\s.,()&'+-]", re.UNICODE)


# --- the email's text ------------------------------------------------------------------------------------------------

def html_to_text(markup: str) -> str:
    text = re.sub(r"(?is)<(style|head|script|title)\b.*?</\1>", "", markup)
    text = re.sub(r"(?s)<!--.*?-->", "", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|tr|div|h\d|li|table)>", "\n", text)
    text = re.sub(r"(?i)</t[dh]>", " ", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\n{2,}", "\n", tidy(text))      # HTML mail nests blocks: one line each, no gaps


def tidy(text: str) -> str:
    lines = (re.sub(r"[ \t ​‌‍﻿]+", " ", line).strip() for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _part_text(part) -> str:
    try:
        content = part.get_content()
    except (LookupError, ValueError):
        content = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    markup = part.get_content_type() == "text/html" or _LOOKS_HTML.search(content[:5000])
    return html_to_text(content) if markup else tidy(content)     # some shops put HTML in the plain part


def body_text(msg: EmailMessage) -> str:
    """The message's own text: its plain part, or its HTML part read as text when the plain one is missing or
    shorter (some shops send an empty plain part); then any message forwarded as an attachment, with its header."""
    plain, rich = msg.get_body(preferencelist=("plain",)), msg.get_body(preferencelist=("html",))
    texts = [_part_text(p) for p in (plain, rich) if p is not None]
    text = max(texts, key=len) if texts else ""
    for part in msg.walk():
        if part.get_content_type() == "message/rfc822":
            for inner in part.iter_parts():
                text += "\n\n---------- Forwarded message ----------\n" + header_lines(inner) + "\n\n" + body_text(inner)
    return text.strip()


def header_lines(msg) -> str:
    return "\n".join(f"{name}: {msg[name]}" for name in ("From", "Date", "Subject", "To") if msg[name])


def paper_filename(subject: str) -> str:
    """The name the paper comes in with: its subject without "Fwd:"/"Enc:", only safe characters."""
    name = _UNSAFE.sub(" ", _FORWARD_PREFIX.sub("", subject or ""))
    name = re.sub(r"\s+", " ", name).strip(" .")[:90].strip()
    return f"{name or 'Email'}.pdf"


def email_paper(msg: EmailMessage) -> Optional[tuple[str, bytes]]:
    """(filename, PDF) for an email with enough text to keep; None otherwise."""
    text = body_text(msg)
    if len(re.sub(r"\s", "", text)) < MIN_TEXT_CHARS:
        return None
    return paper_filename(str(msg.get("Subject", ""))), text_pdf(header_lines(msg), text)


# --- the PDF ---------------------------------------------------------------------------------------------------------

_PAGE_W, _PAGE_H, _MARGIN, _SIZE, _LEADING, _WRAP = 595, 842, 50, 10, 13, 95


def _pdf_string(line: str) -> str:
    raw = line.encode("cp1252", errors="ignore")
    out = []
    for byte in raw:
        ch = chr(byte)
        out.append("\\" + ch if ch in "\\()" else ch if 32 <= byte < 127 else f"\\{byte:03o}")
    return "(" + "".join(out) + ")"


def _lines(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        out.extend(textwrap.wrap(line, _WRAP, break_long_words=True, break_on_hyphens=False) or [""])
    return out


def text_pdf(header: str, body: str) -> bytes:
    """A plain A4 PDF: the header lines in bold, then the body; as many pages as it takes."""
    rows = [("F2", l) for l in _lines(header)] + [("F1", "")] + [("F1", l) for l in _lines(body)]
    per_page = (_PAGE_H - 2 * _MARGIN) // _LEADING
    pages = [rows[i:i + per_page] for i in range(0, len(rows), per_page)] or [[]]

    objects: list[bytes] = []                  # object n is objects[n - 1]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"")                        # the page tree, filled in once the pages are numbered
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    kids = []
    for page in pages:
        ops = [f"BT {_LEADING} TL {_MARGIN} {_PAGE_H - _MARGIN} Td"]
        font = None
        for f, line in page:
            if f != font:
                ops.append(f"/{f} {_SIZE} Tf")
                font = f
            ops.append(f"{_pdf_string(line)} Tj T*")
        ops.append("ET")
        stream = "\n".join(ops).encode("latin-1")
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        content_no = len(objects)
        objects.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /Font << /F1 3 0 R "
                        "/F2 4 0 R >> >> /Contents %d 0 R >>" % (_PAGE_W, _PAGE_H, content_no)).encode())
        kids.append(len(objects))
    objects[1] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(f"{k} 0 R" for k in kids), len(kids))).encode()

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body_bytes in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body_bytes + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)
