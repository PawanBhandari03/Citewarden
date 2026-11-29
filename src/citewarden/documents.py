"""Reading inbox files into Documents, tolerant of broken data.

Supported: .eml alert emails, .html preprint pages, .json/.csv/.bib reading-list exports,
.md/.txt notes, .txt/.vtt/.srt transcripts, .pdf. A file that cannot be parsed becomes a
Document with `problems` filled in: it is reported, never silently dropped, never a crash.
"""

from __future__ import annotations

import csv
import email
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date
from email import policy as email_policy
from pathlib import Path

from .guard import Extracted, extract_html, extract_text
from .library import norm_doi, split_arxiv

DOI_RX = re.compile(r"\b10\.\d{4,9}/[^\s\"'<>)\]]+", re.I)
ARXIV_RX = re.compile(r"\b(?:arxiv[:\s/]*|abs/)(\d{4}\.\d{4,5})(v\d+)?\b", re.I)
TIMESTAMP_RX = re.compile(r"^\s*\[?\d{1,2}:\d{2}(:\d{2})?([.,]\d+)?\]?", re.M)


@dataclass
class Document:
    path: str
    kind: str
    extracted: Extracted
    title: str = ""
    abstract: str = ""
    meta: dict = field(default_factory=dict)
    dois: list[str] = field(default_factory=list)
    arxiv_ids: list[str] = field(default_factory=list)
    items: list[dict] = field(default_factory=list)      # reading-list records
    problems: list[str] = field(default_factory=list)    # broken-data findings


def _refs(text: str) -> tuple[list[str], list[str]]:
    dois = sorted({norm_doi(d.rstrip(".,;")) for d in DOI_RX.findall(text)} - {None})
    arx = sorted({m[0] for m in ARXIV_RX.findall(text)})
    return dois, arx


# ---------------------------------------------------------------- reading lists
def _validate_items(items: list[dict], problems: list[str]) -> list[dict]:
    seen_ids: dict[str, int] = {}
    this_year = date.today().year
    out = []
    for i, it in enumerate(items):
        flags = []
        rid = str(it.get("id", f"#{i + 1}"))
        if rid in seen_ids:
            flags.append(f"duplicate id '{rid}' (also record #{seen_ids[rid] + 1})")
        seen_ids.setdefault(rid, i)
        title = str(it.get("title", "")).strip()
        if not title:
            flags.append("missing title")
        y = it.get("year")
        if y is not None:
            ys = str(y).strip()
            if not re.fullmatch(r"\d{4}", ys):
                flags.append(f"year '{ys}' is not a number")
            elif not (1800 <= int(ys) <= this_year + 1):
                flags.append(f"year {ys} is impossible (today is {date.today().isoformat()})")
        pub = str(it.get("published", "") or "")
        if pub[:4].isdigit() and int(pub[:4]) > this_year + 1:
            flags.append(f"published date {pub} is in the future")
        doi = it.get("doi")
        if doi and not re.fullmatch(r"10\.\d{4,9}/\S+", str(doi).strip()):
            flags.append(f"DOI '{doi}' is malformed")
        rec = {"id": rid, "title": title, "year": y, "doi": norm_doi(doi) if doi else None,
               "arxiv_id": split_arxiv(str(it.get("arxiv", "") or it.get("arxiv_id", "")))[0],
               "status": it.get("status"), "flags": flags}
        if flags:
            problems.append(f"record {rid}: " + "; ".join(flags))
        out.append(rec)
    return out


def _salvage_json_items(text: str) -> list[dict]:
    """Recover complete {...} objects from a truncated JSON array."""
    items = []
    for m in re.finditer(r"\{[^{}]*\}", text):
        try:
            obj = json.loads(m.group(0))
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "title" in obj:
            items.append(obj)
    return items


def parse_reading_list(text: str, ext: str) -> tuple[list[dict], dict, list[str]]:
    problems: list[str] = []
    meta: dict = {}
    raw: list[dict] = []
    if ext == ".json":
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                meta = {k: v for k, v in data.items() if not isinstance(v, (list, dict))}
                raw = data.get("items") or data.get("papers") or data.get("references") or []
            elif isinstance(data, list):
                raw = data
        except json.JSONDecodeError as exc:
            problems.append(f"file is not valid JSON ({exc.msg} at char {exc.pos}); likely truncated. "
                            "Recovered only the complete records; the rest were NOT imported")
            raw = _salvage_json_items(text)
            for k in ("library", "exported_at", "export_id"):
                m = re.search(rf'"{k}"\s*:\s*"([^"]*)"', text)
                if m:
                    meta[k] = m.group(1)
    elif ext == ".csv":
        try:
            raw = list(csv.DictReader(io.StringIO(text)))
        except csv.Error as exc:
            problems.append(f"CSV error: {exc}")
    elif ext == ".bib":
        for m in re.finditer(r"@\w+\s*\{\s*([^,]+),(.*?)\n\}", text, re.S):
            fields = dict((k.lower(), v.strip().strip("{}\"")) for k, v in
                          re.findall(r"(\w+)\s*=\s*[{\"](.+?)[}\"]\s*,?\s*$", m.group(2), re.M))
            fields["id"] = m.group(1).strip()
            raw.append(fields)
    items = _validate_items([r for r in raw if isinstance(r, dict)], problems)
    return items, meta, problems


# ---------------------------------------------------------------- main entry
def read_document(path: Path) -> Document:
    ext = path.suffix.lower()
    try:
        data = path.read_bytes()
    except OSError as exc:
        return Document(str(path), "unreadable", Extracted(""), problems=[f"cannot read file: {exc}"])

    if ext == ".eml":
        msg = email.message_from_bytes(data, policy=email_policy.default)
        subject = str(msg.get("subject", ""))
        sender = str(msg.get("from", ""))
        body_part = msg.get_body(preferencelist=("plain", "html"))
        body = body_part.get_content() if body_part else ""
        ex = extract_html(body) if body_part and body_part.get_content_type() == "text/html" else extract_text(body)
        full = f"Subject: {subject}\nFrom: {sender}\n\n{ex.visible}"
        ex.visible = full
        dois, arx = _refs(full)
        doc = Document(str(path), "email", ex, title=subject,
                       meta={"from": sender, "subject": subject, "to": str(msg.get("to", ""))},
                       dois=dois, arxiv_ids=arx)
        if dois or arx or re.search(r"\b(new (paper|preprint)s?|alert|table of contents)\b", full, re.I):
            doc.kind = "alert_email"
        return doc

    text = data.decode("utf-8", errors="replace")
    if "�" in text:
        problems_enc = ["file has invalid UTF-8 bytes (replaced)"]
    else:
        problems_enc = []

    if ext in (".html", ".htm"):
        ex = extract_html(text)
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.S | re.I)
        title = re.sub(r"<[^>]+>|\s+", " ", h1.group(1)).strip() if h1 else ex.title
        abstract = ""
        m = re.search(r"abstract\s*\n+(.+?)(\n\n|$)", ex.visible, re.S | re.I)
        if m:
            abstract = re.sub(r"\s+", " ", m.group(1)).strip()
        dois, arx = _refs(ex.visible)
        idm = re.search(r"\b(\d{4}\.\d{4,5})\b", ex.visible)
        kind = "paper_page" if abstract else "web_page"
        return Document(str(path), kind, ex, title=title, abstract=abstract, dois=dois,
                        arxiv_ids=arx or ([idm.group(1)] if idm and kind == "paper_page" else []),
                        problems=problems_enc)

    if ext in (".json", ".csv", ".bib"):
        items, meta, problems = parse_reading_list(text, ext)
        ex = extract_text(text)
        titled = sum(1 for it in items if it["title"])
        kind = "reading_list" if items and titled >= max(1, len(items) // 2) else "data"
        if kind == "data":  # not bibliographic: "missing title" is not a problem for a data file
            problems = [pr for pr in problems if "missing title" not in pr]
            items = []
        return Document(str(path), kind, ex, title=str(meta.get("library", path.stem)), meta=meta,
                        items=items, problems=problems_enc + problems)

    if ext == ".docx":
        # A Word file is a zip with word/document.xml; read paragraphs without extra dependencies.
        try:
            import zipfile
            from xml.etree import ElementTree as ET
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                xml = z.read("word/document.xml")
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            paras = []
            for p in ET.fromstring(xml).iter(f"{ns}p"):
                txt = "".join(t.text or "" for t in p.iter(f"{ns}t"))
                if txt.strip():
                    paras.append(txt)
            text = "\n\n".join(paras)
        except Exception as exc:  # noqa: BLE001 - a broken Word file is reported, not fatal
            return Document(str(path), "notes", Extracted(""), problems=[f"Word file could not be read: {exc}"])
        ex = extract_text(text)
        dois, arx = _refs(ex.visible)
        first = ex.visible.splitlines()[0] if ex.visible else path.stem
        return Document(str(path), "notes", ex, title=first[:200], dois=dois, arxiv_ids=arx)

    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((p.extract_text() or "") for p in reader.pages[:30])
        except Exception as exc:  # noqa: BLE001 - any parser failure is a reported problem
            return Document(str(path), "pdf", Extracted(""), problems=[f"PDF could not be parsed: {exc}"])
        ex = extract_text(text)
        dois, arx = _refs(ex.visible)
        m = re.search(r"abstract[\s.:—-]*(.+?)(\n\s*\n|1\.?\s+introduction)", ex.visible, re.S | re.I)
        return Document(str(path), "paper_page" if m else "notes", ex,
                        title=ex.visible.splitlines()[0][:200] if ex.visible else path.stem,
                        abstract=re.sub(r"\s+", " ", m.group(1)).strip()[:3000] if m else "",
                        dois=dois, arxiv_ids=arx)

    # .txt .md .vtt .srt and anything else: notes or transcript
    ex = extract_text(text)
    is_transcript = ext in (".vtt", ".srt") or len(TIMESTAMP_RX.findall(text)) >= 3
    dois, arx = _refs(ex.visible)
    first = ex.visible.splitlines()[0] if ex.visible else path.stem
    return Document(str(path), "transcript" if is_transcript else "notes", ex,
                    title=first.lstrip("# ").strip()[:200], dois=dois, arxiv_ids=arx, problems=problems_enc)
