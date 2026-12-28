"""The report card, reading aloud, and the page's words in every language."""

import re

import pytest
from fastapi.testclient import TestClient

from app import ai, card, intake, main, settings, store, voice

CALL = "20261228-made-up-call-id"
SAID = {"title": "No water", "complaint": "No water for three days.", "category": "water", "phone": "9876543210", "channel": "phone"}


@pytest.fixture
def site(database, monkeypatch):
    monkeypatch.setattr(card, "_own", lambda text, language: text if language == "English" else f"{language}: {text}")
    return TestClient(main.app)


def test_a_talk_ends_with_the_card_of_what_it_saved(site):
    saved = intake.file(**SAID, language="Telugu", source_id=CALL)
    (shown,) = site.post("/api/card", json={"call_id": CALL}).json()["cards"]
    assert shown["reference"] == saved["reference"] and shown["problem"] == "Telugu: No water"
    assert "9876543210" not in str(shown) and "phone_number" not in shown
    assert not re.search(r"\d", shown["aloud"])  # read as words, slowly, not as figures


def test_two_problems_in_one_talk_get_two_cards(site):
    for call_id in (CALL, f"{CALL}:2"):
        intake.file(**SAID, source_id=call_id)
    assert len(site.post("/api/card", json={"call_id": CALL}).json()["cards"]) == 2


def test_no_card_for_other_or_old_talks(site, monkeypatch):
    intake.file(**SAID, source_id=CALL)
    assert site.post("/api/card", json={"call_id": CALL[:-1] + "x"}).json() == {"cards": []}
    assert site.post("/api/card", json={"call_id": "%"}).status_code == 400
    with store._open() as run:
        run("UPDATE complaints SET created_at = '2026-01-01T00:00:00.000000+00:00'")
    assert site.post("/api/card", json={"call_id": CALL}).json() == {"cards": []}


def test_a_typed_complaint_gets_the_same_card(site):
    form = {k: v for k, v in SAID.items() if k != "channel"} | {"agreed": True, "category": "bank_upi"}
    filed = site.post("/api/complaints", json=form).json()
    assert filed["card"]["reference"] == filed["reference"] and filed["card"]["phone"]
    assert "saved" not in filed and "9876543210" not in str(filed)


def test_a_card_still_comes_when_translation_is_down(database):
    saved = intake.file(**SAID, language="Hindi")["saved"]  # the fake Sarvam refuses every call
    assert card.make(saved)["problem"] == "No water"


def test_reading_aloud(site, monkeypatch):
    asked = []
    monkeypatch.setattr(voice, "say", lambda *said: asked.append(said) or b"sound")
    got = site.post("/api/read", json={"text": "నమస్తే", "language": "Telugu"})
    assert got.content == b"sound" and got.headers["content-type"] == "audio/mpeg"
    assert asked == [("నమస్తే", "Telugu", "mp3")]
    assert "no voice" in site.post("/api/read", json={"text": "x", "language": "Assamese"}).json()["error"]
    monkeypatch.setattr(settings, "READS_PER_DAY", 1)
    assert "limit" in site.post("/api/read", json={"text": "x", "language": "Hindi"}).json()["error"]


@pytest.mark.parametrize("language", ai.LANGUAGES[:12])
def test_every_language_has_all_the_words(language):
    english, own = card.WORDS["English"], card.WORDS[language]
    assert own.keys() == english.keys() and all(own.values())
    for key in english:
        assert set(re.findall(r"{\w+}", own[key])) == set(re.findall(r"{\w+}", english[key])), key


def test_the_page_only_asks_for_words_that_exist(site):
    used = set(re.findall(r'data-(?:word|say)="(\w+)"', site.get("/").text + site.get("/track").text))
    script = "".join((main.HERE / "static" / name).read_text(encoding="utf-8") for name in ("words.js", "home.js", "talk.js"))
    used |= set(re.findall(r'\bword\("(\w+)"', script))
    assert len(used) > 40 and used <= card.WORDS["English"].keys()
