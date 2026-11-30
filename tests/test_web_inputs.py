"""Inputs from the browser (upload, add a paper, topics), Word files, and public demo limits."""

import io
import json
import time
import zipfile

from fastapi.testclient import TestClient

from citewarden.config import load_config
from citewarden.documents import read_document
from citewarden.server import create_app


def wait_for_runs(client, n, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        runs = client.get("/api/runs").json()
        if len(runs) >= n and all(r["status"] != "running" for r in runs):
            return runs
        time.sleep(0.2)
    raise AssertionError("run did not finish")


def test_word_file_is_read(tmp_path):
    xml = ('<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           "<w:body><w:p><w:r><w:t>Assignment 4: research proposal</w:t></w:r></w:p>"
           "<w:p><w:r><w:t>Due Monday 14 December 2026 at 09:00.</w:t></w:r></w:p></w:body></w:document>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    p = tmp_path / "assignment.docx"
    p.write_bytes(buf.getvalue())
    doc = read_document(p)
    assert doc.kind == "notes" and "research proposal" in doc.extracted.visible and "14 December 2026" in doc.extracted.visible


def test_dashboard_seeds_an_empty_library(project):
    with TestClient(create_app(project)) as c:
        titles = [p["title"] for p in c.get("/api/library").json()]
    assert any(t.startswith("RETRACTED") for t in titles) and "Attention Is All You Need" in titles


def test_upload_and_samples_check_input_then_run(project):
    with TestClient(create_app(project)) as c:
        assert c.post("/api/upload?name=evil.exe", content=b"MZ").status_code == 400
        assert c.post("/api/upload?name=big.txt", content=b"x" * 2_100_000).status_code == 413
        mail = (b"From: Dr Rao\nSubject: Assignment posted\nContent-Type: text/plain\n\n"
                b"The essay is due on Friday 11 December 2026 at 17:00.\n")
        r = c.post("/api/upload?name=../../etc/assignment.eml", content=mail)
        assert r.status_code == 200 and "/" not in r.json()["saved_as"] and ".." not in r.json()["saved_as"]
        runs = wait_for_runs(c, 1)
        assert runs[0]["trigger"].startswith("upload:")
        assert c.get("/api/deadlines").json()[0]["candidates"][0]["iso"] == "2026-12-11T17:00"
    # one-click samples go through the same path: fixed list only, then a run on its own
    with TestClient(create_app(project)) as c:
        assert {s["id"] for s in c.get("/api/samples").json()} == {"retraction", "deadline", "trap"}
        assert c.post("/api/sample/../../.env").status_code == 404
        assert c.post("/api/sample/nope").status_code == 404
        r = c.post("/api/sample/trap")
        assert r.status_code == 200 and r.json()["saved_as"].endswith("11-lecture-notes.md")
        runs = wait_for_runs(c, 2, timeout=40)
        assert runs[0]["trigger"] == "sample:11-lecture-notes.md"
        assert any("11-lecture-notes" in q.get("source", json.dumps(q)) for q in c.get("/api/quarantine").json())


def test_add_paper_by_id_or_doi(project):
    with TestClient(create_app(project)) as c:
        assert c.post("/api/add-paper", json={"ref": "hello world"}).status_code == 400
        r = c.post("/api/add-paper", json={"ref": "https://doi.org/10.1016/j.iswa.2025.200599"})
        assert r.status_code == 200 and r.json()["added"] == "doi:10.1016/j.iswa.2025.200599"
        wait_for_runs(c, 1)
        brief = c.get(f"/api/briefs/{c.get('/api/briefs').json()[0]['name']}").json()["markdown"]
        assert "NOT added to your reading list" in brief          # the retracted paper is refused


def test_topics_are_validated_and_saved(project):
    with TestClient(create_app(project)) as c:
        assert c.post("/api/topics", json={"topics": []}).status_code == 400
        assert c.post("/api/topics", json={"topics": ["a"] * 7}).status_code == 400
        r = c.post("/api/topics", json={"topics": "graph neural networks\nprotein folding\n"})
        assert r.json()["topics"] == ["graph neural networks", "protein folding"]
    assert json.loads(project.topics_file.read_text(encoding="utf-8")) == ["graph neural networks", "protein folding"]
    assert load_config(project.root).topics == ["graph neural networks", "protein folding"]


def test_public_demo_limits_web_runs(project):
    project.public_demo, project.runs_per_hour = True, 1
    with TestClient(create_app(project)) as c:
        wait_for_runs(c, 1)                       # the fresh server's own startup run (not counted)
        assert c.get("/api/state").json()["web_runs_left"] == 1
        assert c.post("/api/run").status_code == 200
        wait_for_runs(c, 2)
        r = c.post("/api/run")
        assert r.status_code == 429 and "per hour" in r.json()["detail"]


def test_dashboard_script_has_no_syntax_errors():
    """A syntax error would leave the whole dashboard blank; check it whenever Node.js is available."""
    import shutil
    import subprocess
    from pathlib import Path
    import pytest
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not installed")
    app_js = Path(__file__).resolve().parents[1] / "src" / "citewarden" / "static" / "app.js"
    r = subprocess.run([node, "--check", str(app_js)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_fresh_public_server_runs_once_by_itself(project):
    project.public_demo = True
    with TestClient(create_app(project)) as c:
        runs = wait_for_runs(c, 1)
        assert runs[0]["trigger"] == "startup:fresh server"
        assert any(p["integrity"] == "retracted" for p in c.get("/api/library").json())

