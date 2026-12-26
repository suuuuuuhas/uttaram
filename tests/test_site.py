import pytest
from fastapi.testclient import TestClient

from app import ai, intake, main, settings

pytestmark = pytest.mark.usefixtures("database")

FORM = {
    "title": "No water",
    "complaint": "There has been no water for three days.",
    "category": "water",
    "phone": "9876543210",
    "agreed": True,
}


@pytest.fixture
def site():
    with TestClient(main.app) as client:
        yield client


@pytest.mark.parametrize("page", ["/", "/track", "/privacy", "/office"])
def test_every_page_says_it_is_a_demo(site, page):
    reply = site.get(page)
    assert reply.status_code == 200
    assert "Nothing is sent to the government" in reply.text
    assert settings.APP_NAME in reply.text


def test_the_name_lives_in_one_place(site, monkeypatch):
    monkeypatch.setitem(main.pages.env.globals, "app_name", "Another Name")
    for page in ["/", "/track", "/office"]:
        assert "Uttaram" not in site.get(page).text
    for file in main.HERE.rglob("*.*"):
        if file.suffix in {".py", ".html", ".js", ".css", ".yaml"} and file.name != "settings.py":
            assert "uttaram" not in file.read_text(encoding="utf-8").lower(), file


def test_the_privacy_page_says_how_to_have_a_complaint_deleted(site, monkeypatch):
    assert "mailto:" not in site.get("/privacy").text
    monkeypatch.setitem(main.pages.env.globals, "contact_email", "help@example.com")
    assert 'href="mailto:help@example.com"' in site.get("/privacy").text
    assert 'href="/privacy"' in site.get("/").text


def test_whole_journey(site, fake_ai):
    draft = site.post("/api/assist", json={"problem": "No water for three days"}).json()
    assert draft["step"] == "review"
    form = {**FORM, "complaint": draft["complaint"], "category": draft["office"]["category"]}
    filed = site.post("/api/complaints", json=form).json()
    lookup = {"reference": filed["reference"], "phone": FORM["phone"]}
    assert site.post("/api/track", json=lookup).json()["status"] == "Filed"


def test_nothing_is_filed_without_agreement(site):
    reply = site.post("/api/complaints", json={**FORM, "agreed": False})
    assert reply.status_code == 400
    assert "tick the box" in reply.json()["error"]


def test_bad_requests_get_a_plain_answer(site):
    for body in [{}, {"problem": "x" * 5000}]:
        reply = site.post("/api/assist", json=body)
        assert reply.status_code == 400
        assert "check and try again" in reply.json()["error"]


def test_visitors_cannot_use_up_the_credits(site, fake_ai, monkeypatch):
    monkeypatch.setattr(settings, "ASSISTS_PER_VISITOR_PER_HOUR", 2)
    said = {"problem": "No water for three days"}
    assert [site.post("/api/assist", json=said).status_code for _ in range(3)] == [200, 200, 400]


def test_daily_limit_covers_everyone(site, fake_ai, monkeypatch):
    monkeypatch.setattr(settings, "ASSISTS_PER_DAY", 1)
    codes = [
        site.post(
            "/api/assist", json={"problem": "No water for days"}, headers={"x-real-ip": address}
        ).status_code
        for address in ["1.1.1.1", "2.2.2.2"]
    ]
    assert codes == [200, 400]


def test_ai_outage_gets_a_clear_message(site, monkeypatch):
    def down(*_):
        raise ai.Unavailable

    monkeypatch.setattr(intake, "assist", down)
    reply = site.post("/api/assist", json={"problem": "No water for three days"})
    assert reply.status_code == 503
    assert "try again in a minute" in reply.json()["error"]


def test_live_site_without_a_database_spends_nothing(site, fake_ai, monkeypatch):
    monkeypatch.setattr(settings, "ON_VERCEL", True)
    reply = site.post("/api/assist", json={"problem": "No water for three days"})
    assert reply.status_code == 503
    assert not fake_ai["heard"]
