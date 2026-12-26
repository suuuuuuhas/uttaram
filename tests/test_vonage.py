import json
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app import directory, main, settings, store, talk, voice, vonage, whatsapp

pytestmark = pytest.mark.usefixtures("database")
THEM = "919876543210"
STORY = "No water in our street for three days"


@pytest.fixture
def line(monkeypatch, fake_ai):
    """Sends messages in the shape of Vonage's own specification (version 1.22), and catches the
    real requests that go back."""
    values = {
        "VONAGE_ON": True, "VONAGE_API_KEY": "key", "VONAGE_API_SECRET": "hush",
        "WHATSAPP_VERIFY_TOKEN": "letters", "SITE_ADDRESS": "site.example", "CHAT_PAUSE_SECONDS": 0,
    }  # fmt: skip
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)

    class Line:
        count, refuse = 0, False
        wants = {"wants": "problem", "sure": 1.0, "emergency": False, "crisis": False}

        def answer(self, request):
            self.seen.append(request)
            if request.url.host == "api-us.nexmo.com":
                return httpx.Response(200, content=b"sound")
            return httpx.Response(429 if self.refuse else 202, json={"message_uuid": "x"})

        def event(self, kind="text", sender=THEM, **content):
            self.count += 1
            return {
                "to": "14157386102", "from": sender, "channel": "whatsapp", "message_type": kind,
                "message_uuid": f"uuid-{self.count}", "profile": {"name": "Asha"},
                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **content,
            }  # fmt: skip

        def gives(self, event, key="letters"):
            before = len(self.seen)
            assert self.site.post(f"/api/vonage/{key}", json=event).status_code == 200
            return [json.loads(r.content) for r in self.seen[before:] if r.method == "POST"]

        def says(self, text, wants="problem", **more):
            self.wants = {**self.wants, "wants": wants}
            return self.gives(self.event(text=text, **more))

    line = Line()
    line.seen = []
    client = httpx.Client(transport=httpx.MockTransport(line.answer))
    monkeypatch.setattr(httpx, "post", client.post)
    monkeypatch.setattr(httpx, "get", client.get)
    monkeypatch.setattr(vonage.time, "sleep", lambda _: None)
    monkeypatch.setattr(talk, "wants", lambda said, last: dict(line.wants))
    monkeypatch.setattr(talk, "friendly", lambda chat, task, language: "")
    monkeypatch.setattr(talk, "translated", lambda text, language: text)
    with TestClient(main.app) as line.site:
        yield line


def saved():
    return store.pile()["letters"]


@pytest.mark.parametrize("key", ["wrong", "note", "%20"])
def test_strangers_find_nothing(line, key):
    assert line.site.post(f"/api/vonage/{key}", json=line.event(text=STORY)).status_code == 404
    assert not line.seen


def test_closed_until_it_is_set_up(line, monkeypatch):
    monkeypatch.setattr(settings, "VONAGE_ON", False)
    assert line.site.post("/api/vonage/letters", json=line.event(text=STORY)).status_code == 404
    monkeypatch.setattr(settings, "VONAGE_ON", True)
    monkeypatch.setattr(settings, "WHATSAPP_VERIFY_TOKEN", "")
    assert line.site.post("/api/vonage/%20", json=line.event(text=STORY)).status_code == 404


def test_a_whole_chat_in_single_messages(line, fake_ai):
    fake_ai["write"]["question"] = "Which town?"
    (first,) = line.says(STORY)
    assert first["to"] == THEM and first["from"] == "14157386102" and first["channel"] == "whatsapp"
    assert "demo" in first["text"] and "Which town?" in first["text"]
    assert line.seen[-1].url == vonage.SEND and line.seen[-1].headers["authorization"].startswith("Basic ")
    fake_ai["write"]["question"] = ""
    (shown,) = line.says("Warangal")
    assert fake_ai["write"]["complaint"] in shown["text"] and fake_ai["write"]["summary"] in shown["text"]
    assert "1. Yes, save it\n2. Change something\n3. Start again" in shown["text"] and not saved()
    (done,) = line.says("1", wants="chat")
    letter = store.letter(saved()[0]["id"])
    assert letter["reference"] in done["text"] and directory.office("water")["link"] in done["text"]
    assert letter["phone"] == "+" + THEM and letter["channel"] == "whatsapp"


def test_the_numbers_only_mean_the_choices_just_shown(line, fake_ai):
    fake_ai["write"]["question"] = "How many homes?"
    line.says(STORY)
    line.says("3")
    assert fake_ai["heard"]["answers"] == [{"question": "How many homes?", "answer": "3"}]
    fake_ai["write"]["question"] = ""
    line.says("Warangal")
    (told,) = line.says("2")
    assert "what should I change" in told["text"] and not saved()
    line.says("1 week, not 3 days")  # not a choice any more
    assert "1 week" in str(fake_ai["heard"]["answers"]) and not saved()
    line.says("१.", wants="chat")  # typed in Hindi digits
    assert len(saved()) == 1


def test_a_message_delivered_twice_is_answered_once(line):
    event = line.event(text=STORY)
    assert line.gives(event) and not line.gives(event)


def test_a_hidden_number_is_answered_and_asked_for(line):
    (shown,) = line.says(STORY, sender="IN.13491208655302741918")
    assert shown["to"] == "IN.13491208655302741918"
    assert "10 digits" in line.says("1", sender="IN.13491208655302741918")[0]["text"]


def test_a_voice_note_is_heard_and_answered_aloud(line, fake_ai, monkeypatch):
    monkeypatch.setattr(voice, "heard", lambda sound, kind: (f"{STORY} {sound.decode()}", "English"))
    monkeypatch.setattr(voice, "say", lambda text, language: b"OggS-reply")
    written, spoken = line.gives(line.event("audio", audio={"url": "https://api-us.nexmo.com/v3/media/1"}))
    assert fake_ai["heard"]["problem"] == f"{STORY} sound" and written["message_type"] == "text"
    address = spoken["audio"]["url"]
    assert spoken["message_type"] == "audio" and address.startswith("https://site.example/api/vonage/note/")
    fetched = line.site.get(address.removeprefix("https://site.example"))
    assert fetched.content == b"OggS-reply" and fetched.headers["content-type"] == "audio/ogg"
    assert line.site.get("/api/vonage/note/guess.opus").status_code == 404


def test_old_voice_replies_are_removed(monkeypatch):
    old = store.keep_sound(b"old")
    with store._open() as run:
        run("UPDATE sounds SET created_at = '2020-01-01'")
    new = store.keep_sound(b"new")
    assert store.sound(old) is None and store.sound(new) == b"new"


@pytest.mark.parametrize(
    "url", ["http://api-us.nexmo.com/1", "https://evil.example/1", "https://nexmo.com.evil.example/1", "file:///etc", ""]
)
def test_sound_is_only_fetched_from_vonage(line, url):
    (told,) = line.gives(line.event("audio", audio={"url": url}))
    assert "couldn't make that out" in told["text"] and all(r.method == "POST" for r in line.seen)


def test_a_picture_or_something_odd_gets_a_kind_word(line):
    for kind, content in [("image", {"image": {"url": "x"}}), ("location", {"location": "?"}), ("sticker", {})]:
        assert "couldn't make that out" in line.gives(line.event(kind, **content))[0]["text"]


def test_a_picture_with_words_uses_the_words(line, fake_ai):
    line.gives(line.event("image", image={"url": "x", "caption": STORY}))
    assert fake_ai["heard"]["problem"] == STORY


def test_a_complaint_number_gets_out_even_if_the_rest_breaks(line, monkeypatch):
    line.says(STORY)

    def broken(*_):
        raise RuntimeError

    monkeypatch.setattr(whatsapp, "_office", broken)
    told = "\n".join(m["text"] for m in line.says("1"))
    assert saved()[0]["reference"] in told


def test_refused_replies_are_written_down_without_the_number(line, caplog):
    event = {"to": THEM, "status": "rejected", "error": {"type": "https://x#1340", "title": "Outside window", "detail": THEM}}
    assert not line.gives(event)
    assert "Outside window" in caplog.text and "1340" in caplog.text and THEM not in caplog.text
    line.refuse = True  # the month's 100 messages are used up
    line.says(STORY)
    assert "429" in caplog.text and THEM not in caplog.text


def test_metas_refusals_are_written_down_too(caplog):
    status = {"status": "failed", "recipient_id": THEM, "errors": [{"code": 131031, "title": "Business Account locked"}]}
    lost = list(whatsapp._lost({"entry": [{"changes": [{"value": {"statuses": [status]}}]}]}))
    assert lost == [(131031, "Business Account locked")]


def test_long_replies_are_cut_between_paragraphs(line, fake_ai):
    fake_ai["write"].update(summary="word " * 400, complaint="word " * 590)
    sent = line.says(STORY)
    assert len(sent) == 2 and all(len(m["text"]) <= 4096 for m in sent)
    assert "1. Yes, save it" in sent[-1]["text"]


@pytest.mark.parametrize("danger, number", [("emergency", "112"), ("crisis", "14416")])
def test_danger_comes_first_here_too(line, danger, number):
    line.wants[danger] = True
    assert number in line.says("help me")[0]["text"] and not saved()
