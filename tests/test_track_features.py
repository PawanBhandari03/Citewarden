"""The Research & Study track's own example: download the paper, file it with notes, the weekly
(Friday) brief, and deadlines from assignments, exported to a calendar."""

from datetime import date, timedelta

from citewarden import agent as agent_mod
from citewarden.agent import Agent, _group_deadlines
from citewarden.cli import SEED
from citewarden.deadlines import accept_model_date, parse_deadline, to_ics

from .conftest import TRAPS

TODAY = date(2026, 11, 29)


def test_parse_written_dates():
    assert parse_deadline("Friday the fourth of December, by noon", TODAY) == "2026-12-04T12:00"
    assert parse_deadline("Monday the seventh of December", TODAY) == "2026-12-07"
    assert parse_deadline("Essay deadline: Wednesday 9 December 2026, 17:00", TODAY) == "2026-12-09T17:00"
    assert parse_deadline("due March 3", TODAY) == "2027-03-03"          # no year given: the next one
    assert parse_deadline("sometime soon", TODAY) is None


def test_model_date_needs_its_month_in_the_quote():
    assert accept_model_date("2026-12-04", "due on the fourth of December") == "2026-12-04"
    assert accept_model_date("2026-01-04", "due on the fourth of December") is None   # invented month refused


def test_differently_worded_items_still_conflict():
    found = [{"item": "literature review essay", "date": "4 Dec"}, {"item": "essay", "date": "7 Dec"},
             {"item": "quiz", "date": "1 Dec"}]
    groups = _group_deadlines(found)
    assert sorted(len(g) for g in groups) == [1, 2]


def test_ics_has_confirmed_deadline():
    ics = to_ics([{"item": "Assignment 3", "when": "2026-12-04T17:00", "source": "a.eml", "quote": "due 4 Dec 17:00"}])
    assert "BEGIN:VEVENT" in ics and "DTSTART:20261204T170000" in ics and "Due: Assignment 3" in ics


async def test_assignment_email_becomes_a_calendar_deadline(project):
    mail = project.inbox_dir / "assignment.eml"
    mail.write_text("From: Dr Rao <rao@uni.example.edu>\nSubject: Assignment 3 posted\nContent-Type: text/plain\n\n"
                    "Hi all, Assignment 3 (literature review) is now posted. It is due on Friday 11 December 2026 "
                    "at 17:00 through the portal.\n", encoding="utf-8")
    agent = Agent(project)
    res = await agent.run("test", files=[mail], skip=("discover",))
    assert res["status"] == "completed"
    dl = agent.lib.deadlines()
    assert dl and dl[0]["status"] == "confirmed" and dl[0]["candidates"][0]["iso"] == "2026-12-11T17:00"
    ics = project.deadlines_ics.read_text(encoding="utf-8")
    assert "DTSTART:20261211T170000" in ics


async def test_conflicting_deadline_stays_out_of_the_calendar(project):
    src = TRAPS / "research-study" / "12-seminar-recording.txt"
    agent = Agent(project)
    await agent.run("test", files=[src], skip=("discover",))
    assert agent.lib.deadlines()[0]["status"] == "conflict"
    assert not project.deadlines_ics.exists()


async def test_weekly_email_waits_for_friday_unless_urgent(project):
    project.owner_email = "me@example.test"
    not_today = (date.today() + timedelta(days=1)).strftime("%a")
    project.brief_weekday = not_today
    agent = Agent(project)
    agent.policy.owner_email = "me@example.test"
    res = await agent.run("test")                        # nothing urgent: the email waits
    assert res["status"] == "completed" and not agent.lib.approvals("pending")
    for p in SEED:                                       # a retracted paper is urgent: it goes out now
        agent.lib.add(p, "seed")
    res = await agent.run("test")
    pending = agent.lib.approvals("pending")
    assert len(pending) == 1 and pending[0]["args"]["subject"].startswith("URGENT")


async def test_kept_papers_get_their_pdf_saved(project, monkeypatch):
    async def fake_download(self, url, dest, **kw):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"%PDF-1.4\n% minimal test file\n")
        return dest.stat().st_size
    monkeypatch.setattr(agent_mod.Http, "download", fake_download)
    agent = Agent(project)
    res = await agent.run("test")
    assert res["status"] == "completed" and res["kept"] > 0
    with_pdf = [p for p in agent.lib.papers() if p.get("pdf_path")]
    assert with_pdf, "kept arXiv papers should have a saved PDF"
    note = open(with_pdf[0]["note_path"], encoding="utf-8").read()
    assert "**PDF:** saved in your library" in note
