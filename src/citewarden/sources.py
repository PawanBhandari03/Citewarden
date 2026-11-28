"""External sources: arXiv (keyless), Crossref (keyless), Keenable web search (key optional)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

from .http import Http

ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "{http://arxiv.org/schemas/atom}"

_STOP = {"a", "an", "the", "of", "on", "in", "for", "and", "or", "to", "with", "by", "from", "via", "using", "is", "are"}


def topic_terms(text: str, limit: int = 4) -> list[str]:
    words = [w for w in re.findall(r"[A-Za-z0-9\-]+", text) if w.lower() not in _STOP and len(w) > 1]
    return words[:limit]


def arxiv_query(text: str) -> str:
    terms = topic_terms(text)
    return " AND ".join(f"all:{t}" for t in terms) if terms else f"all:{text}"


def _parse_atom(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for e in root.findall(f"{ATOM}entry"):
        raw_id = (e.findtext(f"{ATOM}id") or "").strip()
        m = re.search(r"abs/([^\s]+?)(v(\d+))?$", raw_id)
        if not m:
            continue
        title = re.sub(r"\s+", " ", e.findtext(f"{ATOM}title") or "").strip()
        if title.lower() == "error":
            continue
        out.append({
            "arxiv_id": m.group(1),
            "arxiv_version": int(m.group(3)) if m.group(3) else 1,
            "title": title,
            "abstract": re.sub(r"\s+", " ", e.findtext(f"{ATOM}summary") or "").strip(),
            "authors": ", ".join(a.findtext(f"{ATOM}name") or "" for a in e.findall(f"{ATOM}author")),
            "published": (e.findtext(f"{ATOM}published") or "")[:10],
            "updated": (e.findtext(f"{ATOM}updated") or "")[:10],
            "doi": (e.findtext(f"{ARXIV}doi") or "").strip() or None,
            "url": f"https://arxiv.org/abs/{m.group(1)}",
            "source": "arxiv",
        })
    return out


async def arxiv_search(http: Http, query: str, max_results: int = 8) -> list[dict]:
    r = await http.get("https://export.arxiv.org/api/query", params={
        "search_query": arxiv_query(query), "start": 0, "max_results": max_results,
        "sortBy": "submittedDate", "sortOrder": "descending",
    })
    if r.status >= 400:
        raise ValueError(f"arXiv HTTP {r.status}")
    return _parse_atom(r.text)


async def arxiv_lookup(http: Http, ids: list[str]) -> list[dict]:
    if not ids:
        return []
    r = await http.get("https://export.arxiv.org/api/query",
                       params={"id_list": ",".join(ids), "max_results": len(ids)})
    if r.status >= 400:
        raise ValueError(f"arXiv HTTP {r.status}")
    return _parse_atom(r.text)


RETRACT_TYPES = {"retraction", "withdrawal", "removal", "retracted"}
CORRECT_TYPES = {"correction", "erratum", "corrigendum", "addendum", "clarification"}
CONCERN_TYPES = {"expression_of_concern", "expression-of-concern", "concern"}


def integrity_from_crossref(msg: dict) -> dict:
    """Read Crossref's update metadata from BOTH sources (publisher, retraction-watch)."""
    notices = []
    for field in ("updated-by", "update-to"):
        for u in msg.get(field) or []:
            notices.append({
                "field": field, "type": str(u.get("type", "")).lower(), "label": u.get("label", ""),
                "source": u.get("source", "publisher"), "notice_doi": u.get("DOI"),
                "date": ((u.get("updated") or {}).get("date-time") or "")[:10],
            })
    types = {n["type"] for n in notices}
    title = (msg.get("title") or [""])[0]
    title_says_retracted = title.upper().startswith(("RETRACTED", "WITHDRAWN"))
    if types & RETRACT_TYPES or title_says_retracted:
        status = "retracted"
    elif types & CONCERN_TYPES:
        status = "concern"
    elif types & CORRECT_TYPES:
        status = "corrected"
    else:
        status = "clean"
    sources = sorted({n["source"] for n in notices if n["type"] in (RETRACT_TYPES | CORRECT_TYPES | CONCERN_TYPES)})
    if title_says_retracted:
        sources.append("title")
    return {"status": status, "sources": sources, "notices": notices[:10], "title": title}


async def crossref_lookup(http: Http, doi: str, mailto: str = "") -> dict:
    params = {"mailto": mailto} if mailto else None
    r = await http.get(f"https://api.crossref.org/works/{quote(doi, safe='/')}", params=params)
    if r.status == 404:
        return {"status": "not_found", "sources": [], "notices": [], "title": ""}
    if r.status >= 400:
        raise ValueError(f"Crossref HTTP {r.status}")
    return integrity_from_crossref(r.json().get("message", {}))


async def keenable_search(http: Http, query: str, key: str = "", max_results: int = 8,
                          site: str | None = None, published_after: str | None = None) -> list[dict]:
    body: dict = {"query": query, "max_results": max_results}
    if site:
        body["site"] = site
    if published_after:
        body["published_after"] = published_after
    if key:
        r = await http.post("https://api.keenable.ai/v1/search", json_body=body, headers={"X-API-Key": key})
    else:
        r = await http.post("https://api.keenable.ai/v1/search/public", json_body=body,
                            headers={"X-Keenable-Title": "Citewarden"})
    if r.status >= 400:
        raise ValueError(f"Keenable HTTP {r.status}")
    out = []
    for item in r.json().get("results", []):
        out.append({"title": item.get("title", ""), "url": item.get("url", ""),
                    "snippet": (item.get("snippet") or item.get("description") or "")[:600]})
    return out


ARXIV_ID_IN_URL = re.compile(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5})")
