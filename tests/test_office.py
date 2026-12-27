from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from app import ai, calls, intake, main, ring, settings, store
from app.spoken import SPOKEN

pytestmark = pytest.mark.usefixtures("database")
PHONE = "9876543210"
WITH = "With the department"


@pytest.fixture
def noon(monkeypatch):
    monkeypatch.setattr(ring, "_now", lambda: datetime(2026, 12, 26, 12, tzinfo=ring.INDIA))


@pytest.fixture
def rung(monkeypatch, noon):
    """Call backs switched on, with Sarvam replaced by a list of what it was asked to do."""
    asked = []

    def post(address, json, headers, timeout):
        asked.append({"address": address, "headers": headers, **json})
        return httpx.Response(200, json={"attempt_id": "a1"}, request=httpx.Request("POST", address))

    monkeypatch.setattr(settings, "CALL_BACKS_ON", True)
    monkeypatch.setattr(settings, "VOICE_AGENTS_KEY", "test-key")
    monkeypatch.setattr(settings, "CALL_BACK_ROUTE", "org/space/agent/3/line")
    monkeypatch.setattr(settings, "PHONE_NUMBER", "+918000000000")
    monkeypatch.setattr(settings, "SITE_ADDRESS", "example.test")
    monkeypatch.setattr(httpx, "post", post)
    return asked


@pytest.fixture
def desk(monkeypatch):
    monkeypatch.setattr(settings, "OFFICE_PASSWORD", "open sesame")
    with TestClient(main.app) as site:
        assert site.post("/api/office/enter", json={"password": "open sesame"}).status_code == 200
        yield site


def filed(**changes):
    """Files a complaint and returns its id, as the desk sees it."""
    form = {
        "title": "No water", "complaint": "There has been no water for three days.",
        "category": "water", "phone": PHONE, "channel": "phone", "call_back": True, **changes,
    }  # fmt: skip
    reference = intake.file(**form)["reference"]
    return store.find(reference, "+91" + form["phone"])["id"]


def move(desk, letter_id, status=WITH, note="", ring=True):
    return desk.post(f"/api/office/letters/{letter_id}", json={"status": status, "note": note, "ring": ring}).json()


@pytest.mark.parametrize("cookie", [None, "", "x", "9999999999.wrong", "9999999999.", "é.é"])
def test_strangers_see_nothing(monkeypatch, cookie):
    monkeypatch.setattr(settings, "OFFICE_PASSWORD", "open sesame")
    letter_id = filed()
    with TestClient(main.app) as site:
        headers = {"Cookie": f"desk={cookie}".encode()} if cookie is not None else {}
        for reply in [
            site.get("/api/office/letters", headers=headers),
            site.get(f"/api/office/letters/{letter_id}", headers=headers),
            site.post(f"/api/office/letters/{letter_id}", json={"status": "Resolved"}, headers=headers),
            site.post(f"/api/office/letters/{letter_id}/ring", json={}, headers=headers),
        ]:
            assert reply.status_code == 401 and "water" not in reply.text
        assert 'id="pile"' not in site.get("/office", headers=headers).text
    assert store.letter(letter_id)["status"] == "Filed"


def test_no_password_means_nobody_gets_in(monkeypatch):
    monkeypatch.setattr(settings, "OFFICE_PASSWORD", "")
    with TestClient(main.app) as site:
        assert site.post("/api/office/enter", json={"password": ""}).status_code == 400
        assert "The desk is closed" in site.get("/office").text


def test_guessing_the_password_is_stopped(monkeypatch):
    monkeypatch.setattr(settings, "OFFICE_PASSWORD", "open sesame")
    with TestClient(main.app) as site:
        for _ in range(settings.PASSWORD_TRIES_PER_HOUR):
            assert "isn't right" in site.post("/api/office/enter", json={"password": "guess"}).text
        assert "lot of tries" in site.post("/api/office/enter", json={"password": "open sesame"}).text


def test_a_new_password_signs_everyone_out(desk, monkeypatch):
    assert desk.get("/api/office/letters").status_code == 200
    monkeypatch.setattr(settings, "OFFICE_PASSWORD", "changed")
    assert desk.get("/api/office/letters").status_code == 401


def test_the_desk_sorts_letters_and_never_shows_a_phone_number(desk):
    letter_id = filed()
    move(desk, letter_id, note="Tanker on the way", ring=False)
    pile = desk.get("/api/office/letters", params={"status": WITH})
    assert pile.json()["counts"] == {"Filed": 0, WITH: 1, "Needs more details": 0, "Resolved": 0}
    opened = desk.get(f"/api/office/letters/{letter_id}")
    assert opened.json()["phone_ends"] == "3210"
    assert [u["status"] for u in opened.json()["updates"]] == ["Filed", WITH]
    for reply in [pile, opened, desk.get("/office")]:
        assert PHONE not in reply.text and reply.headers["Cache-Control"] == "no-store"


def test_the_person_sees_the_change(desk):
    letter_id = filed()
    move(desk, letter_id, note="Tanker on the way. My OTP is 482913", ring=False)
    found = intake.track(store.letter(letter_id)["reference"], PHONE)
    assert found["status"] == WITH and found["updates"][-1]["note"].startswith("Tanker on the way")
    assert "482913" not in str(found)


def test_a_change_must_change_something(desk):
    letter_id = filed()
    assert "Nothing has changed" in move(desk, letter_id, status="Filed")["error"]
    assert "four trays" in move(desk, letter_id, status="Burnt")["error"]
    assert "isn't here" in move(desk, "no-such-letter")["error"]


def test_someone_who_said_yes_is_rung_in_their_language(desk, rung):
    letter_id = filed(language="Telugu")
    reply = move(desk, letter_id, note="Tanker on the way")
    assert reply["said"] == "Saved. Ringing them now."
    call = rung[0]
    assert call["address"] == (
        "https://apps.sarvam.ai/api/outbounds/v1/orgs/org/workspaces/space/outbounds"
    )
    assert call["headers"] == {"X-API-Key": "test-key"}
    assert call["user_config"] == {"user_phone_number": "+91" + PHONE}
    agent = call["app_config"]
    assert (agent["app_id"], agent["app_version"]) == ("agent", 3)
    assert agent["app_overrides"]["initial_language_name"] == "Telugu"
    first_words = agent["app_overrides"]["initial_bot_message"]
    assert settings.APP_NAME in first_words and "water" not in first_words.lower()  # someone else may pick up
    # Whoever picks up may not be the person who complained, so the agent is told nothing yet
    assert set(agent["agent_variables"]) == {"speak", "ring"}
    assert "water" not in str(call).lower() and "Tanker" not in str(call)


@pytest.fixture
def picked_up(desk, rung, monkeypatch):
    """Somebody answered. Says what they said, and gets back what the agent is told to do."""
    monkeypatch.setattr(ai, "same_complaint", lambda said, *_: "water" in said)
    letter_id = filed()
    move(desk, letter_id, note="Tanker on the way")
    ring_id = rung[0]["app_config"]["agent_variables"]["ring"]

    def says(words, call_id="ring-call", token=settings.CALL_TOKEN, ring_id=ring_id):
        reply = desk.post(
            "/api/call/news",
            json={"call_id": call_id, "ring": ring_id, "said": words},
            headers={"Authorization": f"Bearer {token}"},
        )
        return reply.json().get("result", "") if reply.status_code == 200 else reply.status_code

    says.reference = store.letter(letter_id)["reference"]
    return says


def test_the_right_person_hears_the_news(picked_up):
    news = picked_up("there was no water in our street")
    assert "It's them" in news and "Tanker on the way" in news and "only our demo" in news
    assert "never adding today or tomorrow" in news  # it once turned "Saturday" into "tomorrow"
    assert "whichever language they are using now" in news  # they may pick up speaking another one
    assert "Tanker on the way" in picked_up("say that again?")  # known now, so no second check


def test_the_complaint_number_is_enough(picked_up):
    number = picked_up.reference
    assert "It's them" in picked_up(f"it's {number[:3]} {number[3:]}")


def test_someone_else_in_the_house_learns_nothing(picked_up):
    for words in ["who is this? what is it about?", "yes yes I complained"]:
        reply = picked_up(words)
        assert "water" not in reply.lower() and "Tanker" not in reply and "It's them" not in reply
    assert "wrong person" in reply and "bye" in reply


def test_the_practice_complaint_is_guarded_the_same_way(picked_up):
    reply = picked_up("who is this?", call_id="chat-1", ring_id="practice")
    assert "tanker" not in reply and "It's them" not in reply
    assert "tanker" in picked_up("no water in our street", call_id="chat-1", ring_id="practice")


def test_strangers_cannot_ask_for_the_news(picked_up, desk):
    assert picked_up("water", token="wrong") == 401
    assert "no news after all" in picked_up("water", ring_id="made-up:0")


def test_ringing_is_off_until_it_is_set_up(desk, noon):
    assert "aren't switched on" in move(desk, filed())["said"]


@pytest.mark.parametrize(
    "changes, why",
    [({"call_back": False}, "didn't ask"), ({"category": "women_safety"}, "didn't ask")],
)
def test_nobody_is_rung_without_a_yes(desk, rung, changes, why):
    assert why in move(desk, filed(**changes))["said"]
    assert not rung


def test_harassment_is_never_rung_about_even_if_the_yes_slipped_in(desk, rung):
    letter_id = filed(category="women_safety", source_id="call-9")
    store.wants_call_back("call-9")
    assert "never ring about harassment" in move(desk, letter_id)["said"]
    assert not rung


@pytest.mark.parametrize("hour, rings", [(8, False), (9, True), (20, True), (21, False), (2, False)])
def test_nobody_is_rung_at_night(desk, rung, monkeypatch, hour, rings):
    monkeypatch.setattr(ring, "_now", lambda: datetime(2026, 12, 26, hour, tzinfo=ring.INDIA))
    said = move(desk, filed())["said"]
    assert bool(rung) == rings and ("too late or too early" in said) != rings


def test_a_night_change_can_be_rung_about_in_the_morning(desk, rung, monkeypatch):
    letter_id = filed()
    monkeypatch.setattr(ring, "_now", lambda: datetime(2026, 12, 26, 23, tzinfo=ring.INDIA))
    assert not move(desk, letter_id)["letter"]["can_ring"]
    monkeypatch.setattr(ring, "_now", lambda: datetime(2026, 12, 27, 10, tzinfo=ring.INDIA))
    assert desk.get(f"/api/office/letters/{letter_id}").json()["can_ring"]
    assert desk.post(f"/api/office/letters/{letter_id}/ring", json={}).json()["said"] == "Ringing them now."


def test_pressing_twice_rings_once(desk, rung):
    letter_id = filed()
    move(desk, letter_id)
    assert "already been rung" in desk.post(f"/api/office/letters/{letter_id}/ring", json={}).json()["said"]
    assert len(rung) == 1


def test_a_missed_call_can_be_tried_once_more(desk, rung):
    letter_id = filed()
    move(desk, letter_id)
    for tries in [2, 2]:
        details = rung[-1]["webhook_config"]["metadata"]
        result = {"status": "no_answer", "webhook_config": {"metadata": details}}
        assert desk.post("/api/rang", json=result).json() == {"ok": True}
        assert store.letter(letter_id)["updates"][-1]["ring"] == "no answer"
        desk.post(f"/api/office/letters/{letter_id}/ring", json={})
        assert len(rung) == tries


def test_made_up_results_are_ignored(desk, rung):
    letter_id = filed()
    move(desk, letter_id)
    ring_id = rung[0]["webhook_config"]["metadata"]["ring"]
    for details in [None, {}, {"ring": ring_id}, {"ring": ring_id, "proof": "guess"}, {"ring": "other", "proof": ring.proof(ring_id)}]:
        result = {"status": "connected", "webhook_config": {"metadata": details}}
        assert desk.post("/api/rang", json=result).json() == {"ok": False}
    assert desk.post("/api/rang", json={"status": "connected", "webhook_config": None}).json() == {"ok": False}
    assert store.letter(letter_id)["updates"][-1]["ring"] == "ringing"


def test_there_is_a_daily_limit(desk, rung, monkeypatch):
    monkeypatch.setattr(settings, "CALL_BACKS_PER_DAY", 2)
    said = [move(desk, filed(phone=f"98765432{n}0"))["said"] for n in range(1, 4)]
    assert len(rung) == 2 and "enough calls for today" in said[-1]


def test_a_failed_call_still_saves_the_change(desk, rung, monkeypatch, caplog):
    def fails(*_, **__):
        raise httpx.ConnectError(f"could not reach {PHONE}")

    monkeypatch.setattr(httpx, "post", fails)
    reply = move(desk, filed())
    assert "didn't go through" in reply["said"] and reply["letter"]["status"] == WITH
    assert PHONE not in caplog.text


@pytest.mark.parametrize("language", [name for name in SPOKEN if "hello" in SPOKEN[name]])
def test_the_first_words_are_in_the_right_script(language):
    script = {"Marathi": "Hindi"}.get(language, language)
    assert "{name}" in SPOKEN[language]["hello"] and ai.spoken(SPOKEN[language]["hello"]) == script


def test_a_language_the_voice_cannot_speak_falls_back_to_english(desk, rung):
    move(desk, filed(language="Assamese"))
    assert rung[0]["app_config"]["app_overrides"]["initial_language_name"] == "English"


@pytest.mark.parametrize("answer, wants", [("true", 1), ("false", 0), ("", 0)])
def test_callers_are_asked_before_they_are_rung(desk, rung, fake_ai, monkeypatch, answer, wants):
    monkeypatch.setattr(settings, "SAME_BREATH_SECONDS", 0)
    call = dict(call_id="call-1", caller="+91" + PHONE)
    calls.tell(calls.Call(**call, said="No water for three days"))
    saved = calls.file(calls.Call(**call))["result"]
    assert "if you should ring them when something changes" in saved
    ending = calls.file(calls.Call(**call, call_back=answer))["result"]
    assert ("say you'll ring them" in ending) == bool(wants)
    assert store.letter(store.pile()["letters"][0]["id"])["call_back"] == wants


def test_callers_are_not_offered_a_call_that_cannot_happen(desk, fake_ai):
    call = dict(call_id="call-1", caller="+91" + PHONE)
    calls.tell(calls.Call(**call, said="No water for three days"))
    assert "ring them" not in calls.file(calls.Call(**call))["result"]
