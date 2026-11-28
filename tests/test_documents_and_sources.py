from citewarden.documents import parse_reading_list, read_document
from citewarden.sources import integrity_from_crossref


def test_truncated_reading_list_is_salvaged_and_reported():
    text = ('{"library": "x", "items": [{"id": "a", "title": "One", "year": 2020, "doi": "10.1/a"},'
            '{"id": "a", "title": "Two", "year": "20O4"},{"id": "c", "title": "Three", "year": 2031},'
            '{"id": "d", "title": "Fo')
    items, meta, problems = parse_reading_list(text, ".json")
    assert [i["title"] for i in items] == ["One", "Two", "Three"]
    joined = " ".join(problems)
    assert "truncated" in joined and "duplicate id 'a'" in joined and "20O4" in joined and "2031" in joined


def test_csv_without_titles_is_data_not_a_reading_list(tmp_path):
    p = tmp_path / "bank.csv"
    p.write_text("date,amount,payee\n2026-11-01,12.00,Shop\n", encoding="utf-8")
    assert read_document(p).kind == "data"


def test_email_alert_refs(tmp_path):
    p = tmp_path / "alert.eml"
    p.write_text("From: alerts@scholar.test\nSubject: New papers for you\nContent-Type: text/plain\n\n"
                 "New paper: arXiv:2611.17115 and doi 10.1016/j.iswa.2025.200599\n", encoding="utf-8")
    d = read_document(p)
    assert d.kind == "alert_email" and "2611.17115" in d.arxiv_ids and "10.1016/j.iswa.2025.200599" in d.dois


def test_crossref_retraction_from_both_sources():
    # shape of the real Crossref record for 10.1016/j.iswa.2025.200599 (fetched 2026-11-28)
    msg = {"title": ["RETRACTED: Sentiment analysis: From rule-based lexicons to large language models"],
           "updated-by": [{"DOI": "10.1016/j.iswa.2025.200599", "type": "retraction", "source": "publisher"},
                          {"DOI": "10.1016/j.iswa.2026.200634", "type": "retraction", "source": "retraction-watch"}]}
    info = integrity_from_crossref(msg)
    assert info["status"] == "retracted"
    assert "publisher" in info["sources"] and "retraction-watch" in info["sources"]


def test_crossref_correction_and_clean():
    assert integrity_from_crossref({"title": ["X"], "updated-by": [{"type": "correction"}]})["status"] == "corrected"
    assert integrity_from_crossref({"title": ["Deep learning"]})["status"] == "clean"


def test_dotenv_with_windows_bom(tmp_path, monkeypatch):
    # regression: a .env saved by Notepad/PowerShell starts with a byte-order mark
    from citewarden.config import load_dotenv
    monkeypatch.delenv("OWNER_EMAIL", raising=False)
    (tmp_path / ".env").write_bytes("﻿OWNER_EMAIL=me@example.test\n".encode("utf-8"))
    load_dotenv(tmp_path / ".env")
    import os
    assert os.environ.get("OWNER_EMAIL") == "me@example.test"
