import hashlib
import hmac
import json
import struct
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import ai, directory, intake, main, settings, store, talk, voice, whatsapp

pytestmark = pytest.mark.usefixtures("database")
THEM = "919876543210"
STORY = "No water in our street for three days"


@pytest.fixture
def meta(monkeypatch, fake_ai):
    """Sends messages the way Meta does, and catches what goes back."""
    for name, value in {
        "ON": True, "TOKEN": "t", "PHONE_ID": "55", "APP_SECRET": "shh", "VERIFY_TOKEN": "made-up",
    }.items():  # fmt: skip
        monkeypatch.setattr(settings, f"WHATSAPP_{name}", value)
    monkeypatch.setattr(settings, "CHAT_PAUSE_SECONDS", 0)

    class Meta:
        sent, spoken, count = [], [], 0
        wants = {"wants": "problem", "sure": 1.0, "emergency": False, "crisis": False}
        broken = False

        def body(self, *messages, number_id="55"):
            value = {"metadata": {"phone_number_id": number_id}, "messages": messages}
            return {"object": "x", "entry": [{"changes": [{"field": "messages", "value": value}]}]}

        def message(self, kind="text", sender=THEM, **content):
            self.count += 1
            who = {"from": sender} if sender else {}
            return {
                "id": f"wamid.{self.count}", "timestamp": str(int(time.time())), "type": kind,
                "from_user_id": f"IN.{sender or 'hidden'}", **who, **content,
            }  # fmt: skip

        def post(self, body, secret="shh"):
            raw = json.dumps(body).encode()
            sign = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
            return self.site.post(
                "/api/whatsapp", content=raw, headers={"X-Hub-Signature-256": f"sha256={sign}"}
            )

        def says(self, text, wants="problem", sure=1.0, **more):
            self.wants = {**self.wants, "wants": wants, "sure": sure}
            return self.gives(self.message(text={"body": text}, **more))

        def presses(self, what, **more):
            pressed = {"type": "button_reply", "button_reply": {"id": what, "title": "x"}}
            return self.gives(self.message("interactive", interactive=pressed, **more))

        def gives(self, *messages):
            before = len(self.sent)
            assert self.post(self.body(*messages)).status_code == 200
            return self.sent[before:]

    meta = Meta()
    meta.sent, meta.spoken = [], []

    def graph(method, address, **options):
        body = options.get("json", {})
        if meta.broken:
            raise TimeoutError
        if body.get("type"):
            meta.sent.append(body)
        return type("Reply", (), {"json": lambda _: {"id": "m1", "url": "https://x/y"}, "content": b"sound"})()

    monkeypatch.setattr(whatsapp, "_graph", graph)
    monkeypatch.setattr(talk, "wants", lambda said, last: dict(meta.wants))
    monkeypatch.setattr(talk, "friendly", lambda chat, task, language: "")
    monkeypatch.setattr(talk, "translated", lambda text, language: text)
    monkeypatch.setattr(voice, "say", lambda text, language: meta.spoken.append(text) or b"note")
    with TestClient(main.app) as meta.site:
        yield meta


def words(sent):
    return "\n".join(
        m["text"]["body"] if m["type"] == "text" else m["interactive"]["body"]["text"]
        for m in sent if m["type"] != "audio"
    )  # fmt: skip


def buttons(sent):
    found = [m["interactive"]["action"]["buttons"] for m in sent if m["type"] == "interactive"]
    return {b["reply"]["id"].split(":")[0]: b["reply"]["id"] for b in found[-1]} if found else {}


def saved():
    return store.pile()["letters"]


# --- The door ---


def test_meta_can_prove_the_address(meta):
    asked = {"hub.mode": "subscribe", "hub.verify_token": "made-up", "hub.challenge": "12345"}
    reply = meta.site.get("/api/whatsapp", params=asked)
    assert reply.status_code == 200 and reply.text == "12345"
    assert meta.site.get("/api/whatsapp", params={**asked, "hub.verify_token": "no"}).status_code == 403


@pytest.mark.parametrize("broken", [False, True])
def test_proving_the_address_also_asks_for_real_messages(meta, monkeypatch, broken):
    calls = []

    def graph(method, address, **_):
        calls.append((method, address))
        if broken:
            raise TimeoutError
        return type("Reply", (), {"json": lambda _: {"data": []}})()

    monkeypatch.setattr(whatsapp, "_graph", graph)
    monkeypatch.setattr(settings, "WHATSAPP_ACCOUNT_ID", "77")
    asked = {"hub.mode": "subscribe", "hub.verify_token": "no", "hub.challenge": "12345"}
    assert meta.site.get("/api/whatsapp", params=asked).status_code == 403 and not calls
    reply = meta.site.get("/api/whatsapp", params={**asked, "hub.verify_token": "made-up"})
    assert reply.text == "12345"  # Meta gets its answer even if this fails
    assert broken or ("POST", "77/subscribed_apps") in calls


def test_metas_test_button_also_asks_for_real_messages(meta, monkeypatch):
    asked = []
    monkeypatch.setattr(whatsapp, "_connect", lambda: asked.append(1))
    meta.says(STORY)
    assert not asked
    sample = meta.body(meta.message(text={"body": "this is a text message"}), number_id="123456123")
    assert meta.post(sample, secret="wrong").status_code == 401 and not asked
    before = len(meta.sent)
    assert meta.post(sample).status_code == 200 and asked and len(meta.sent) == before


def test_messages_meta_did_not_sign_are_refused(meta):
    body = meta.body(meta.message(text={"body": STORY}))
    assert meta.post(body, secret="wrong").status_code == 401
    assert meta.site.post("/api/whatsapp", json=body).status_code == 401
    assert not meta.sent


def test_closed_until_it_is_set_up(meta, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ON", False)
    assert meta.post(meta.body(meta.message(text={"body": STORY}))).status_code == 404


def test_other_numbers_reactions_and_old_messages_get_no_reply(meta):
    meta.post(meta.body(meta.message(text={"body": STORY}), number_id="99"))
    meta.post(meta.body(meta.message("reaction", reaction={"emoji": "x"})))
    meta.post(meta.body({**meta.message(text={"body": STORY}), "timestamp": "1000"}))
    meta.post({"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": "55"}, "statuses": [{}]}}]}]})
    assert not meta.sent


# --- The chat ---


def test_a_whole_chat(meta, fake_ai):
    fake_ai["write"]["question"] = "Which town?"
    first = words(meta.says(STORY))
    assert "I'm" in first and "demo" in first and "Which town?" in first
    fake_ai["write"]["question"] = ""
    shown = meta.says("Warangal")
    assert fake_ai["heard"]["problem"] == STORY
    assert fake_ai["heard"]["answers"] == [{"question": "Which town?", "answer": "Warangal"}]
    assert fake_ai["write"]["complaint"] in words(shown) and fake_ai["write"]["summary"] in words(shown)
    assert "demo" not in words(shown) and not saved()  # introduced once, and nothing saved yet
    done = words(meta.presses(buttons(shown)["save"]))
    letter = store.letter(saved()[0]["id"])
    assert letter["reference"] in done and letter["channel"] == "whatsapp"
    assert letter["phone"] == "+" + THEM
    assert "hasn't gone to the government" in done and directory.office("water")["link"] in done


def test_a_message_delivered_twice_is_answered_once(meta):
    message = meta.message(text={"body": STORY})
    assert meta.gives(message)
    assert not meta.gives(message)


def test_a_thought_in_three_messages_is_one_turn(meta, fake_ai):
    parts = ["No water in our street", "since Monday", "Warangal"]
    messages = [meta.message(text={"body": part}) for part in parts]
    # All three are waiting before anyone starts to answer
    for one, part in zip(messages, parts):
        store.new_message(one["id"], "chat")
        store.queue_message(one["id"], {"text": part, "button": "", "voice": False, "heard": ""})
    whatsapp._take_turns(("chat", {"to": THEM}, "+" + THEM))
    assert fake_ai["heard"]["problem"] == "\n".join(parts)
    assert len(buttons(meta.sent)) == 3 and len(meta.sent) == 3


def test_messages_at_once_never_get_two_replies_at_a_time(meta, fake_ai, monkeypatch):
    fake_ai["write"]["question"] = "Which town?"
    writing, most, real = [], [], intake.assist

    def slow(*given):
        writing.append(1)
        most.append(len(writing))
        time.sleep(0.2)
        writing.pop()
        return real(*given)

    monkeypatch.setattr(intake, "assist", slow)
    texts = [f"{STORY}, part {i}" for i in range(4)]
    bodies = [meta.body(meta.message(text={"body": text})) for text in texts]
    threads = [threading.Thread(target=meta.post, args=[body]) for body in bodies]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert max(most) == 1
    told = "\n".join([fake_ai["heard"]["problem"], *(a["answer"] for a in fake_ai["heard"]["answers"])])
    assert all(text in told for text in texts)
    assert store.start_turn("whatsapp:any", 1)


def test_a_reply_that_stopped_halfway_does_not_block_the_chat():
    assert store.start_turn("c", 60) and not store.start_turn("c", 60)
    store.end_turn("c")
    assert store.start_turn("c", -1) and store.start_turn("c", 60)


def test_only_a_clear_yes_saves(meta):
    meta.says(STORY)
    assert buttons(meta.says("hmm maybe", wants="agree", sure=0.5)) and not saved()
    meta.says("yes save it", wants="agree", sure=0.95)
    assert len(saved()) == 1


def test_yes_to_a_question_is_an_answer(meta, fake_ai):
    fake_ai["write"]["question"] = "Did you tell the office?"
    meta.says(STORY)
    meta.says("yes", wants="agree")
    assert fake_ai["heard"]["answers"] == [{"question": "Did you tell the office?", "answer": "yes"}]
    assert not saved()


def test_a_correction_makes_a_new_draft_and_the_old_button_cannot_save(meta, fake_ai):
    old = buttons(meta.says(STORY))
    meta.presses(old["change"])
    fake_ai["write"]["complaint"] = "There has been no water in my street for five days."
    new = buttons(meta.says("five days, not three"))
    assert fake_ai["heard"]["may_ask"] is False
    shown = meta.presses(old["save"])
    assert not saved() and "five days" in words(shown)
    meta.presses(new["save"])
    assert "five days" in store.letter(saved()[0]["id"])["complaint"]


def test_pressing_save_twice_saves_once(meta):
    save = buttons(meta.says(STORY))["save"]
    meta.presses(save)
    again = words(meta.presses(save))
    assert len(saved()) == 1 and saved()[0]["reference"] in again


def test_two_problems_in_one_chat_are_two_complaints(meta):
    meta.presses(buttons(meta.says(STORY))["save"])
    meta.presses(buttons(meta.says("Now the street light is broken too"))["save"])
    assert len(saved()) == 2


def test_start_again_forgets_the_story(meta, fake_ai):
    meta.presses(buttons(meta.says(STORY))["again"])
    meta.says("My gym shut down and kept my money")
    assert fake_ai["heard"]["problem"].startswith("My gym") and not fake_ai["heard"]["answers"]


def test_a_hidden_number_is_asked_for(meta):
    shown = meta.says(STORY, sender="")
    assert shown[0]["recipient"] == "IN.hidden" and "to" not in shown[0]
    assert "10 digits" in words(meta.presses(buttons(shown)["save"], sender="")) and not saved()
    assert "10 digits" in words(meta.says("why?", wants="agree", sender="")) and not saved()
    done = words(meta.says("98765 43210", sender=""))
    assert store.letter(saved()[0]["id"])["phone"] == "+919876543210"
    assert "+91 98765 43210" in done


def test_numbers_from_abroad_are_asked_for_an_indian_one(meta):
    shown = meta.says(STORY, sender="16505551234")
    assert "10 digits" in words(meta.presses(buttons(shown)["save"], sender="16505551234"))


def test_checking_an_old_complaint(meta):
    meta.presses(buttons(meta.says(STORY))["save"])
    letter = saved()[0]
    store.change(letter["id"], "Resolved", "Pipe repaired")
    told = words(meta.says(f"what about {letter['reference']}", wants="status"))
    assert "fixed" in told and "Pipe repaired" in told
    stranger = words(meta.says(f"what about {letter['reference']}", wants="status", sender="919000000000"))
    assert "No complaint matches" in stranger and "Pipe" not in stranger
    assert "Pipe repaired" in words(meta.says("any news?", wants="status"))  # the one they just saved
    assert "complaint number" in words(meta.says("any news?", wants="status", sender="919000000000"))


def test_a_pin_code_is_an_answer_not_a_complaint_number(meta, fake_ai):
    fake_ai["write"]["question"] = "Which town?"
    meta.says(STORY)
    meta.says("506004", wants="status")
    assert fake_ai["heard"]["answers"][0]["answer"] == "506004"


# --- Safety ---


@pytest.mark.parametrize("danger, number", [("emergency", "112"), ("crisis", "14416")])
@pytest.mark.parametrize("wants", ["chat", "agree", "problem"])
def test_danger_comes_first_whatever_the_message_was_for(meta, fake_ai, danger, number, wants):
    meta.says(STORY)
    fake_ai["heard"].clear()
    meta.wants[danger] = True
    told = words(meta.says("help", wants=wants))
    assert number in told and not fake_ai["heard"] and not saved()


def test_someone_in_despair_is_not_asked_about_a_complaint(meta, fake_ai, monkeypatch):
    monkeypatch.setattr(talk, "ready_to_write", lambda said: "write" in said)
    meta.wants["crisis"] = True
    meta.says("I lost it all, I don't want to live")
    meta.wants["crisis"] = False
    for wants in ("problem", "where", "agree", "chat", "status"):
        told = words(meta.says("my brother is here with me", wants=wants))
        assert "14416" in told and not fake_ai["heard"]
    assert "Tell me what went wrong" in words(meta.says("please write it now"))
    assert buttons(meta.says(STORY))


def test_danger_is_still_seen_when_prism_is_down(meta, fake_ai, monkeypatch):
    def down(*_):
        raise TimeoutError

    monkeypatch.setattr(talk, "wants", down)
    fake_ai["sort"]["emergency"] = True
    assert "112" in words(meta.says("There is a fire in my house"))


def test_fraud_gets_1930_first_and_once(meta, fake_ai):
    fake_ai["sort"]["category"] = "cyber_fraud"
    fake_ai["write"]["question"] = "How much?"
    sent = meta.says("A caller took 25000 from my account")
    assert "1930" in words(sent[:2]) and "How much?" in words(sent[-1:])
    assert "1930" not in words(meta.says("25000 rupees"))


def test_secrets_are_hidden_before_anything_is_kept(meta, fake_ai, monkeypatch):
    kept, real = [], store.queue_message
    monkeypatch.setattr(store, "queue_message", lambda i, said: kept.append(said) or real(i, said))
    meta.says("A caller asked and my OTP is 482913, now money is gone")
    assert "482913" not in str(kept) and "482913" not in fake_ai["heard"]["problem"]


def test_answered_words_and_numbers_do_not_stay_in_the_queue(meta):
    meta.says(STORY)
    with store._open() as run:
        rows = str(run("SELECT * FROM messages").fetchall()) + str(run("SELECT * FROM turns").fetchall())
    assert STORY not in rows and THEM not in rows


def test_one_person_cannot_use_up_the_credits(meta, fake_ai, monkeypatch):
    monkeypatch.setattr(settings, "MESSAGES_PER_CHAT_PER_HOUR", 1)
    meta.says(STORY)
    fake_ai["heard"].clear()
    assert "lot of messages" in words(meta.says(STORY))
    assert not meta.says(STORY) and not fake_ai["heard"]


def test_a_breakdown_says_so_and_keeps_the_story(meta, fake_ai, monkeypatch):
    fake_ai["write"]["question"] = "Which town?"
    meta.says(STORY)
    real = ai.write

    def down(*_):
        raise ai.Unavailable

    monkeypatch.setattr(ai, "write", down)
    assert "broke on my side" in words(meta.says("Warangal"))
    monkeypatch.setattr(ai, "write", real)
    meta.says("Warangal")
    assert fake_ai["heard"]["problem"] == STORY
    assert fake_ai["heard"]["answers"] == [{"question": "Which town?", "answer": "Warangal"}]


def test_a_dead_connection_to_meta_does_not_crash(meta):
    meta.broken = True
    assert meta.post(meta.body(meta.message(text={"body": STORY}))).status_code == 200


def test_where_to_go_keeps_the_story(meta, fake_ai):
    told = words(meta.says(f"{STORY}, where do I complain?", wants="where"))
    assert directory.office("water")["link"] in told
    meta.says("yes write it", wants="agree")
    assert fake_ai["heard"]["problem"].startswith(STORY)


def test_marathi_is_not_greeted_in_hindi(meta):
    meta.wants["language"] = "Marathi"
    assert "मी " in words(meta.says("दहा दिवस कचरा उचलला नाही"))


def test_the_website_links_to_whatsapp_only_when_it_works(meta, monkeypatch):
    assert "wa.me" not in meta.site.get("/").text
    monkeypatch.setitem(main.pages.env.globals, "whatsapp", "918000000000")
    assert 'href="https://wa.me/918000000000"' in meta.site.get("/").text


def test_what_really_goes_to_meta(fake_ai, monkeypatch):
    """The other tests replace the last step. This one checks the requests themselves."""
    seen = []

    def answer(request):
        seen.append(request)
        if request.url.path.endswith("/a1"):
            return httpx.Response(200, json={"url": "https://media.example/v", "file_size": "900"})
        if request.url.host == "media.example":
            return httpx.Response(200, content=b"sound")
        return httpx.Response(200, json={"id": "m9"})

    for name, value in {"TOKEN": "secret-token", "PHONE_ID": "55"}.items():
        monkeypatch.setattr(settings, f"WHATSAPP_{name}", value)
    client = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(httpx, "request", client.request)
    monkeypatch.setattr(voice, "heard", lambda sound, kind: (sound.decode(), "Telugu"))
    monkeypatch.setattr(voice, "say", lambda text, language: b"OggS-note")

    read = whatsapp._read({"type": "audio", "audio": {"id": "a1", "mime_type": "audio/ogg; codecs=opus"}})
    assert read["text"] == "sound" and read["voice"]
    chat = whatsapp.Chat("c", {"to": THEM}, "+" + THEM)
    chat.notes["voice"] = True
    chat.send("Hello", buttons=[("save:1", "Yes")])
    chat.speak()
    assert all(r.headers["authorization"] == "Bearer secret-token" for r in seen)
    pressed, upload, audio = seen[2:]
    assert str(pressed.url) == f"{whatsapp.GRAPH}/55/messages"
    body = json.loads(pressed.content)
    assert body["messaging_product"] == "whatsapp" and body["to"] == THEM
    assert body["interactive"]["action"]["buttons"][0]["reply"] == {"id": "save:1", "title": "Yes"}
    assert str(upload.url) == f"{whatsapp.GRAPH}/55/media"
    assert upload.headers["content-type"].startswith("multipart/form-data")
    for part in (b'name="messaging_product"', b'filename="note.ogg"', b"Content-Type: audio/ogg", b"OggS-note"):
        assert part in upload.content
    assert json.loads(audio.content)["audio"] == {"id": "m9", "voice": True}


# --- Voice notes ---


def note(meta, monkeypatch, said, language, **more):
    monkeypatch.setattr(voice, "heard", lambda sound, kind: (said, language))
    return meta.message("audio", audio={"id": "a1", "mime_type": "audio/ogg; codecs=opus", "voice": True}, **more)


def test_a_voice_note_is_answered_in_writing_and_aloud(meta, fake_ai, monkeypatch):
    sent = meta.gives(note(meta, monkeypatch, "మా వీధిలో నీళ్లు రావడం లేదు", "Telugu"))
    assert whatsapp.PHRASES["Telugu"]["right"] in words(sent)
    assert sent[-1]["type"] == "audio" and sent[-1]["audio"]["voice"] is True
    assert fake_ai["write"]["summary"] in meta.spoken[0]
    assert fake_ai["write"]["complaint"] not in meta.spoken[0]  # nobody wants formal English read out
    meta.presses(buttons(sent)["save"])
    assert not any(c.isdigit() for c in meta.spoken[1])  # the number is said slowly, in words


def test_text_gets_no_voice_note(meta):
    assert all(m["type"] != "audio" for m in meta.says(STORY)) and not meta.spoken


def test_what_cannot_be_read_gets_a_kind_word(meta, monkeypatch):
    def unclear(*_):
        raise voice.Unclear

    assert "couldn't make that out" in words(meta.gives(meta.message("image", image={"id": "i"})))
    broken = note(meta, monkeypatch, "", "")
    monkeypatch.setattr(voice, "heard", unclear)
    assert "couldn't make that out" in words(meta.gives(broken))


def test_a_picture_with_words_uses_the_words(meta, fake_ai):
    meta.gives(meta.message("image", image={"id": "i", "caption": STORY}))
    assert fake_ai["heard"]["problem"] == STORY


def ogg(seconds, size=lambda i: 200):
    def page(end, content):
        parts = [255] * (len(content) // 255) + [len(content) % 255]
        head = b"OggS\0\0" + struct.pack("<q", int(end * 48000)) + bytes(12)
        return head + bytes([len(parts)]) + bytes(parts) + content

    return b"".join([page(0, b"OpusHead"), page(0, b"OpusTags"), *(page(i + 1, bytes([i]) * size(i)) for i in range(seconds))])


def test_long_notes_are_cut_in_a_quiet_place_and_nothing_is_lost():
    whole = ogg(65, lambda i: 40 if i in (21, 45) else 1000)
    pieces = voice._pieces(whole)
    opening = ogg(0)
    assert all(piece.startswith(opening) for piece in pieces)
    assert opening + b"".join(piece[len(opening):] for piece in pieces) == whole
    lengths = [len(list(voice._pages(piece))) - 2 for piece in pieces]
    assert max(lengths) <= 28 and lengths[:2] == [22, 24]


def test_short_notes_and_other_formats_are_left_alone():
    assert voice._pieces(ogg(10)) == [ogg(10)] and voice._pieces(b"ID3 mp3") == [b"ID3 mp3"]


@pytest.mark.parametrize(
    "digits, wrong, used",
    [
        ("bill was 9,000", 0.9, "bill was nine hundred"),
        ("bill was 900", 0.1, "bill was 900"),
        ("my number is 9876543210", 0.9, "my number is 9876543210"),
        ("my OTP is 482913 and 9,000 went", 0.9, "my OTP is 482913 and 9,000 went"),
        ("bill was 9,000", None, "bill was 9,000"),  # Prism is down
    ],
)
def test_an_amount_heard_wrong_gives_way_to_the_spoken_words(monkeypatch, digits, wrong, used):
    class Obj:
        def __init__(self, **values):
            self.__dict__.update(values)

    def listen(mode, **_):
        words = "bill was nine hundred"
        return Obj(transcript=digits if mode == "codemix" else words, language_code="en-IN")

    def decide(**_):
        if wrong is None:
            raise TimeoutError
        return Obj(answers={"number0": Obj(noul=1 - wrong)})

    sarvam = Obj(speech_to_text=Obj(transcribe=listen), decisions=Obj(create=decide))
    monkeypatch.setattr(ai, "_sarvam", lambda: sarvam)
    assert voice.heard(ogg(3)) == (used, "English")


@pytest.mark.parametrize("sound", [ogg(0), ogg(200), ogg(5)[:-300] + b"rubbish" * 9])
def test_empty_endless_and_broken_notes_are_unclear(sound):
    with pytest.raises(voice.Unclear):
        voice._pieces(sound)


# --- Words ---


@pytest.mark.parametrize("language", whatsapp.PHRASES)
def test_every_language_has_every_line_and_buttons_fit(language):
    lines, english = whatsapp.PHRASES[language], whatsapp.PHRASES["English"]
    assert set(lines) == set(english)
    titles = [lines[key] for key in ("save", "change", "again")]
    assert len(set(titles)) == 3 and max(map(len, titles)) <= 20
    assert "{name}" in lines["who"] and "{reference}" in lines["saved"]
    assert "10" in lines["number"] and "3" in lines["unclear"]
    if language != "English":
        for key in ("who", "ask", "saved", "demo", "number", "unclear", "trouble"):
            assert ai.spoken(lines[key]) in (language, *(k for k, v in ai.SAME_SCRIPT.items() if v == language))


def test_every_safety_language_is_covered():
    assert set(whatsapp.PHRASES) == set(directory.load()["emergency"]["message"])


def test_long_text_never_breaks_metas_limits(meta, fake_ai):
    fake_ai["write"].update(summary="word " * 400, complaint="word " * 590)
    for m in meta.says(STORY):
        body = m["text"]["body"] if m["type"] == "text" else m["interactive"]["body"]["text"]
        assert 0 < len(body) <= (4096 if m["type"] == "text" else 1024)


@pytest.fixture
def friend(monkeypatch):
    """The real wording code, with a pretend AI behind it."""
    replies = []
    monkeypatch.setattr(ai, "_chat", lambda *_, **__: replies.pop(0))
    monkeypatch.setattr(ai, "_is_english", lambda text: "paani" not in text)
    return replies


@pytest.mark.parametrize(
    "bad",
    ["Call 1800123456 now, which town?", "ఏ ఊరు?", "Kaunsa sheher, paani kab se nahi?", "Glad to hear, आप. Which town?", "Okay sir, which town?", "", "Said before?"],
)
def test_a_friendly_line_with_a_fault_is_thrown_away(friend, bad):
    friend += [bad, "Oh no. Which town?"]
    chat = [["them", STORY], ["us", "Said before?"], ["them", STORY]]
    assert talk.friendly(chat, "ask which town", "English") == "Oh no. Which town?"


def test_no_friendly_line_is_better_than_a_bad_one(friend):
    friend += ["", ""]
    assert talk.friendly([["them", STORY]], "ask which town", "English") == ""


def test_a_translation_that_changes_a_number_is_not_used(monkeypatch):
    def sarvam(told):
        reply = type("R", (), {"translated_text": told})
        text = type("T", (), {"translate": staticmethod(lambda **_: reply)})
        return lambda: type("S", (), {"text": text})

    monkeypatch.setattr(ai, "_sarvam", sarvam("1903 पर call करें"))
    assert talk.translated("Call 1930 a first time", "Hindi") == "Call 1930 a first time"
    monkeypatch.setattr(ai, "_sarvam", sarvam("१९३० पर call करें"))
    assert talk.translated("Call 1930 a second time", "Hindi") == "१९३० पर call करें"
