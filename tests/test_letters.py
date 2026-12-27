from types import SimpleNamespace as Thing

import httpx
import pytest
from fastapi.testclient import TestClient

from app import ai, directory, main, settings, web_call

pytestmark = pytest.mark.usefixtures("database")
PHOTO = b"\xff\xd8\xff" + b"a letter"
LETTER = "Ref 118. Your claim has been rejected. Reply within\n30 days."
FOUND = {
    "meaning": "They said no.",
    "next_step": "Reply to them.",
    "last_date": "within 30 days",
    "answer_subject": "Ref 118",
    "answer": "I am replying to Ref 118. My name is spelled right. ______",
}


@pytest.fixture
def site():
    with TestClient(main.app) as client:
        yield client


@pytest.fixture
def helper(monkeypatch):
    """Prism's two checks and what 105B writes. A test can change them."""
    says = {"fraud": 0.0, "extra": [0.0], "found": dict(FOUND), "asked": []}

    def decide(model, state, questions):
        name = next(iter(questions))
        score = says["fraud"] if name == "fraud" else says["extra"].pop(0)
        return Thing(answers={name: Thing(noul=score)})

    def ask(messages, name, schema, good):
        says["asked"].append(messages)
        assert good(says["found"])
        return says["found"]

    monkeypatch.setattr(ai, "_sarvam", lambda: Thing(decisions=Thing(create=decide)))
    monkeypatch.setattr(ai, "_ask", ask)
    return says


def test_the_complaint_becomes_a_pdf(site):
    said = {"title": "Refund not received", "complaint": "I paid ₹1,799.\nIt’s broken.", "category": "shopping"}
    made = site.post("/api/letter", json=said)
    assert made.headers["content-type"] == "application/pdf" and made.content.startswith(b"%PDF")
    assert "complaint-letter.pdf" in made.headers["content-disposition"]


def test_a_pdf_says_so_when_it_cannot_print_the_words(site):
    said = {"title": "Water", "complaint": "నీళ్లు రావడం లేదు", "category": "water"}
    refused = site.post("/api/letter", json=said)
    assert refused.status_code == 400 and "English letters" in refused.json()["error"]
    assert site.post("/api/letter", json={**said, "category": "nonsense"}).status_code == 400


def test_a_letter_is_explained_and_answered(site, helper):
    got = site.post("/api/explain", json={"letter": LETTER, "wish": "My name is spelled right"}).json()
    assert got["meaning"] == "They said no." and got["last_date"] == "within 30 days"
    assert got["answer"].endswith("spelled right.") and not got["fraud"]


def test_no_answer_is_written_until_they_say_what_they_want(site, helper):
    got = site.post("/api/explain", json={"letter": LETTER}).json()
    assert got["meaning"] and got["answer"] == got["subject"] == ""


def test_a_time_limit_that_is_not_in_the_letter_is_left_out(site, helper):
    helper["found"]["last_date"] = "15 January"
    assert site.post("/api/explain", json={"letter": LETTER}).json()["last_date"] == ""


def test_an_answer_with_made_up_facts_is_written_again(site, helper):
    helper["extra"] = [0.9]
    site.post("/api/explain", json={"letter": LETTER, "wish": "I disagree"})
    assert len(helper["asked"]) == 2 and "neither the letter nor the person" in helper["asked"][1][-1]["content"]


@pytest.mark.parametrize("language", ai.LANGUAGES[:12])
def test_a_scam_gets_fixed_words_and_never_the_ais_advice(site, helper, language):
    helper["fraud"] = 0.9
    helper["found"]["next_step"] = "Pay the officer now."
    got = site.post("/api/explain", json={"letter": "Pay Rs 10 at this link tonight", "language": language}).json()
    assert got["fraud"] and got["number"] == "1930" and "1930" in got["meaning"]
    assert got["next_step"] == got["answer"] == "" and helper["asked"] == []
    assert ai.exactly(got["meaning"]) == language


def test_secrets_in_a_letter_are_hidden_from_the_ai(site, helper):
    site.post("/api/explain", json={"letter": "Your OTP is 482913. Do not share it with anyone."})
    assert "482913" not in str(helper["asked"])


def test_a_letter_needs_words_and_a_known_language(site, helper):
    assert site.post("/api/explain", json={"letter": "hi"}).status_code == 400
    assert site.post("/api/explain", json={"letter": LETTER, "language": "Klingon"}).status_code == 400


def test_a_photo_of_a_letter_becomes_text_in_reading_order(site, monkeypatch):
    blocks = [Thing(text="Second line here", reading_order=2), Thing(text="First line", reading_order=1), Thing(text=None, reading_order=3)]
    documents = [Thing(pages=[Thing(blocks=blocks)])]
    fake = Thing(
        parse=lambda **_: Thing(job_id="j"),
        get_status=lambda job_id: Thing(status="completed"),
        get_results=lambda job_id: Thing(documents=documents),
    )
    monkeypatch.setattr(ai, "_sarvam", lambda: Thing(doc_ai=fake))
    assert site.post("/api/read-letter", content=PHOTO).json() == {"letter": "First line\nSecond line here"}
    documents.clear()
    assert "couldn't read a letter" in site.post("/api/read-letter", content=PHOTO).json()["error"]


@pytest.fixture
def line(monkeypatch):
    """Sarvam's address for starting a call in the browser."""
    says = {"status": 200, "url": "wss://apps.sarvam.ai/call?token=once"}
    asked = []

    def get(address, params, headers, timeout):
        asked.append((address, headers))
        return httpx.Response(says["status"], json={"url": says["url"], "reference_id": "r1"}, request=httpx.Request("GET", address))

    monkeypatch.setattr(web_call.httpx, "get", get)
    monkeypatch.setattr(settings, "WEB_CALLS_ON", True)
    monkeypatch.setattr(settings, "WEB_AGENT", "helper-1")
    monkeypatch.setattr(settings, "VOICE_AGENTS_KEY", "a-secret-key")
    monkeypatch.setattr(settings, "CALL_BACK_ROUTE", "org/space/agent/1/line")
    says["asked"] = asked
    return says


def test_the_browser_gets_a_link_and_never_the_key(site, line):
    got = site.get("/api/voice/orgs/any/workspaces/any/apps/someone-elses/url?interaction_type=call")
    assert got.json() == {"url": line["url"], "reference_id": "r1"}
    address, headers = line["asked"][0]
    assert address.endswith("/orgs/org/workspaces/space/apps/helper-1/url")
    assert headers["X-API-Key"] == "a-secret-key" and "a-secret-key" not in got.text


@pytest.mark.parametrize("change", [{"status": 429}, {"status": 401}, {"url": "http://elsewhere"}, {"url": "wss://x?k=a-secret-key"}])
def test_a_web_call_that_cannot_start_says_so(site, line, change):
    line.update(change)
    got = site.get("/api/voice/x")
    assert got.status_code == 503 and "busy" in got.json()["error"] and "secret" not in got.text


def test_web_calls_have_limits_and_can_be_off(site, line, monkeypatch):
    monkeypatch.setattr(settings, "WEB_CALLS_PER_DAY", 1)
    assert site.get("/api/voice/x").status_code == 200
    assert "limit for today" in site.get("/api/voice/x").json()["error"]
    monkeypatch.setattr(settings, "WEB_CALLS_ON", False)
    assert "switched on" in site.get("/api/voice/x").json()["error"]


def test_short_names_are_written_out_once():
    said = directory.full_names("SBI cut my money. SBI said wait. My SBI-UPI and ESBI are fine.")
    assert said == "State Bank of India (SBI) cut my money. SBI said wait. My SBI-UPI and ESBI are fine."
    assert directory.full_names("State Bank of India, SBI") == "State Bank of India, SBI"


def test_buses_have_a_helpline_only_where_it_was_confirmed():
    assert directory.office("buses", "Telangana")["helpline"] == "040-69440000"
    assert directory.office("buses", "Andhra Pradesh")["helpline"] == ""


