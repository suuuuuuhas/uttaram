"""The WhatsApp chat: text, voice notes and buttons, straight from Meta's Cloud API.
vonage.py carries the same chat over another number.

On a call an AI leads and this site advises it. Here the site leads, because people can see what
they agree to: the finished complaint is on the screen, and only a clear yes saves it. The AI
words the friendly lines and nothing else.

WhatsApp may deliver a message twice, and people send one thought as three messages. So every
message is claimed once, waits in a queue, and one reply at a time is written in each chat.
"""

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from itertools import groupby
from pathlib import Path

import httpx
import yaml
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse

from . import ai, calls, directory, intake, ring, settings, store, talk, voice
from .privacy import HIDDEN, mask, phone as clean_phone

log = logging.getLogger(__name__)
GRAPH = "https://graph.facebook.com/v27.0"
PHRASES = yaml.safe_load(Path(__file__).with_name("whatsapp.yaml").read_text(encoding="utf-8"))
NEWS = {"Filed": "it is saved, and no officer has picked it up yet", **ring.NEWS}
SURE = 0.8  # how clear a typed or spoken yes must be before anything is saved
_BIGGEST_NOTE = 5_000_000  # bytes. Three minutes of WhatsApp voice is under half a million
_IGNORED = {"reaction", "system", "unsupported"}


# --- What Meta sends ---


def switched_on():
    if not settings.WHATSAPP_ON:
        raise HTTPException(404)


async def from_meta(request: Request):
    """The body, if Meta signed it. Anyone can find this address, so nothing else is read."""
    body = await request.body()
    right = hmac.new(settings.WHATSAPP_APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    given = request.headers.get("x-hub-signature-256", "")
    if not hmac.compare_digest(given.encode(), f"sha256={right}".encode()):
        raise HTTPException(401)
    return body


router = APIRouter(prefix="/api/whatsapp", dependencies=[Depends(switched_on)])


@router.get("")
def prove(request: Request):
    """Meta asks once, when the address is set up, whether this site expects it."""
    asked = request.query_params
    token = asked.get("hub.verify_token", "")
    if asked.get("hub.mode") != "subscribe" or not hmac.compare_digest(
        token.encode(), settings.WHATSAPP_VERIFY_TOKEN.encode()
    ):
        raise HTTPException(403)
    _connect()
    return PlainTextResponse(asked.get("hub.challenge", ""))


def _connect():
    """Asks Meta to pass on the account's real messages.

    Its setup page doesn't mention this step. Without it the page's own test arrives and real
    messages don't, with no error anywhere (26 Dec 2026).
    """
    if not settings.WHATSAPP_ACCOUNT_ID:
        return
    address = f"{settings.WHATSAPP_ACCOUNT_ID}/subscribed_apps"
    try:
        before = len(_graph("GET", address).json().get("data", []))
        _graph("POST", address)
        after = len(_graph("GET", address).json().get("data", []))
        log.warning("Apps that get this account's messages: %s before, %s now", before, after)
    except Exception as error:
        _failed("Asking for the account's messages", error)


@router.post("")
def receive(body: bytes = Depends(from_meta)):
    """Answers before replying to Meta, because Vercel may stop a site that has already replied.
    If that takes long and Meta sends the message again, the copy is ignored."""
    body = json.loads(body)
    if _is_test(body):
        _connect()
    for code, title in _lost(body):
        log.error("Meta didn't deliver a reply: %s %s", code, title)
    messages = list(_ours(body))
    if messages:
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(_handle, messages))
    return {"ok": True}


def _lost(body):
    """Meta accepts a reply and may still refuse it a moment later, for a locked account, say."""
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            for status in change.get("value", {}).get("statuses", []):
                for error in status.get("errors", []):
                    yield error.get("code"), error.get("title")


def _is_test(body):
    """The Test button on Meta's page sends a made-up message for a made-up number."""
    numbers = [
        change.get("value", {}).get("metadata", {}).get("phone_number_id")
        for entry in body.get("entry", [])
        for change in entry.get("changes", [])
    ]
    return any(number and number != settings.WHATSAPP_PHONE_ID for number in numbers)


def _ours(body):
    for entry in body.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            if value.get("metadata", {}).get("phone_number_id") == settings.WHATSAPP_PHONE_ID:
                yield from value.get("messages", [])


# --- What we send ---


def _graph(method, address, **options):
    if not address.startswith("https://"):
        address = f"{GRAPH}/{address}"
    headers = {"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}"}
    reply = httpx.request(method, address, headers=headers, timeout=20, **options)
    reply.raise_for_status()
    return reply


def _post(**message):
    body = {"messaging_product": "whatsapp", **message}
    return _graph("POST", f"{settings.WHATSAPP_PHONE_ID}/messages", json=body)


def _failed(what, error):
    # The error's text could hold a phone number, so only its type and status are kept.
    status = getattr(getattr(error, "response", None), "status_code", "")
    log.error("%s failed: %s %s", what, type(error).__name__, status)


class Meta:
    """Carries messages to and from Meta. vonage.py has the same four functions."""

    ONE_MESSAGE = False

    @staticmethod
    def text(address, words):
        _post(**address, recipient_type="individual", type="text", text={"body": words[:4096]})

    @staticmethod
    def buttons(address, words, buttons):
        choices = [{"type": "reply", "reply": {"id": i, "title": title}} for i, title in buttons]
        body = {"type": "button", "body": {"text": words}, "action": {"buttons": choices}}
        _post(**address, recipient_type="individual", type="interactive", interactive=body)

    @staticmethod
    def voice_note(address, note):
        media = _graph(
            "POST",
            f"{settings.WHATSAPP_PHONE_ID}/media",
            data={"messaging_product": "whatsapp", "type": "audio/ogg"},
            files={"file": ("note.ogg", note, "audio/ogg")},
        ).json()["id"]
        audio = {"id": media, "voice": True}
        _post(**address, recipient_type="individual", type="audio", audio=audio)

    @staticmethod
    def typing(message_id):
        _post(status="read", message_id=message_id, typing_indicator={"type": "text"})

    @staticmethod
    def sound(audio):
        about = _graph("GET", audio["id"]).json()
        if int(about.get("file_size") or 0) > _BIGGEST_NOTE:
            raise voice.Unclear("too big")
        return _graph("GET", about["url"]).content


class Chat:
    """One person's chat: who to answer, what we know so far, and what to say aloud."""

    def __init__(self, chat_id, address, number, carrier=Meta):
        self.id, self.address, self.number, self.carrier = chat_id, address, number, carrier
        self.notes = store.notes(chat_id) or {}
        self.new = not self.notes
        self.aloud = []
        self.unsent = []

    @property
    def language(self):
        return self.notes.get("language", "English")

    @property
    def lines(self):
        return self.notes.setdefault("lines", [])

    def heard(self, said):
        self.notes["lines"] = [*self.lines, ["them", said]][-8:]

    def phrase(self, key, **values):
        words = PHRASES.get(self.language, PHRASES["English"])[key]
        return words.format(name=settings.APP_NAME, **values)

    def send(self, text, aloud=None, buttons=()):
        """`aloud` is what a voice note says instead of the text. "" leaves it out."""
        self.lines.append(["us", text])
        self.aloud.append(text if aloud is None else aloud)
        if buttons:
            self.notes["options"] = [i for i, _ in buttons]
        if self.carrier.ONE_MESSAGE:
            choices = "\n".join(f"{n}. {title}" for n, (_, title) in enumerate(buttons, 1))
            self.unsent += [text, choices] if choices else [text]
            return
        if buttons and len(text) > 1000:  # Meta's limit is 1024 for a message with buttons
            start, _, end = text.rpartition("\n\n")
            self.carrier.text(self.address, start)
            text = end
        if buttons:
            self.carrier.buttons(self.address, text, buttons)
        else:
            self.carrier.text(self.address, text)

    def finish(self):
        """Sends what was saved up for one message. Long ones are cut between paragraphs."""
        message = ""
        for part in "\n\n".join(self.unsent).split("\n\n"):
            if message and len(message) + len(part) > 4000:
                self.carrier.text(self.address, message)
                message = ""
            message += f"\n\n{part}" if message else part
        if message:
            self.carrier.text(self.address, message)
        self.unsent = []

    def speak(self):
        """People who send voice notes may not read easily, so they get one back too."""
        words = calls._aloud(" ".join(a.replace("*", "") for a in self.aloud if a), self.language)
        self.aloud = []
        if not self.notes.get("voice"):
            return
        try:
            note = voice.say(words, self.language)
            if not note:
                return
            self.carrier.voice_note(self.address, note)
        except Exception as error:
            _failed("A voice reply", error)  # they already have it in writing

    def start_over(self, **kept):
        """Forgets the complaint, not the person."""
        same = {key: self.notes[key] for key in ("language", "lines", "voice") if key in self.notes}
        self.notes = {**same, **kept}

    def save(self):
        store.note(self.id, {**self.notes, "lines": self.lines[-8:]})


# --- From a message to a turn ---


def _handle(message, carrier=Meta):
    kind, number = message.get("type", ""), message.get("from", "")
    # Someone with a WhatsApp username can hide their number. Then only this ID comes along.
    who = message.get("from_user_id") or number
    try:
        age = time.time() - int(message.get("timestamp", 0))
    except ValueError:
        age = 0
    if not who or kind in _IGNORED or age > 86_400:  # after a day Meta doesn't let us answer
        return
    secret = settings.APP_SECRET.encode()
    chat_id = "whatsapp:" + hmac.new(secret, who.encode(), hashlib.sha256).hexdigest()[:32]
    if not store.new_message(message["id"], chat_id):
        return
    address = {"to": number} if number else {"recipient": who}
    person = (chat_id, address, clean_phone(number), carrier)
    try:
        if not store.allow(chat_id, settings.MESSAGES_PER_CHAT_PER_HOUR):
            if store.allow(f"told:{chat_id}", 1):
                _say_once(person, "That's a lot of messages. Please wait an hour and try again.")
            return
        try:
            carrier.typing(message["id"])
        except Exception as error:
            _failed("Showing that we're typing", error)
        try:
            said = _read(message, carrier)
        except voice.Unclear:
            return _say_once(person, "unclear")
        store.queue_message(message["id"], said)
        if not said["button"]:
            time.sleep(settings.CHAT_PAUSE_SECONDS)
        _take_turns(person)
    except Exception as error:
        _failed("Answering a message", error)
        try:
            _say_once(person, "trouble")
        except Exception as again:
            _failed("Saying sorry", again)


def _say_once(person, words):
    """One line outside a turn, leaving the chat's notes to whoever is writing them."""
    chat = Chat(*person)
    line = chat.phrase(words) if words in PHRASES["English"] else talk.translated(words, chat.language)
    chat.carrier.text(chat.address, line)


def _read(message, carrier=Meta):
    """The message as words. Secrets are hidden here, before anything is stored."""
    kind = message.get("type", "")
    said = {"text": "", "button": "", "voice": kind == "audio", "heard": ""}
    if kind == "interactive":
        said["button"] = message["interactive"].get("button_reply", {}).get("id", "")
    elif kind == "text":
        said["text"] = message["text"]["body"]
    elif kind == "audio":
        try:
            recording = carrier.sound(message["audio"])
            if len(recording) > _BIGGEST_NOTE:
                raise voice.Unclear("too big")
            said["text"], said["heard"] = voice.heard(
                recording, message["audio"].get("mime_type", "audio/ogg")
            )
        except Exception as error:
            _failed("Hearing a voice note", error)
            raise voice.Unclear from error
    else:
        said["text"] = (message.get(kind) or {}).get("caption", "")
    said["text"] = mask(said["text"].strip())[: settings.MAX_TEXT]
    if not said["text"] and not said["button"]:
        raise voice.Unclear("nothing to read")
    return said


def _take_turns(person):
    """Answers everything that is waiting, unless a reply is already being written. Whoever is
    writing it looks again after letting go, so a message that came in meanwhile isn't left."""
    chat_id = person[0]
    while store.has_waiting(chat_id) and store.start_turn(chat_id, settings.TURN_SECONDS):
        try:
            while waiting := store.take_waiting(chat_id):
                for is_button, group in groupby(waiting, key=lambda said: bool(said["button"])):
                    chat = Chat(*person)
                    try:
                        if is_button:
                            _pressed(chat, list(group)[-1]["button"])
                        else:
                            _said(chat, list(group))
                        chat.save()
                    finally:
                        chat.finish()  # a complaint number still gets out if something broke after it
                    chat.speak()
        finally:
            store.end_turn(chat_id)


# --- What to answer ---


def _said(chat, group):
    said = "\n".join(one["text"] for one in group)
    chat.notes["voice"] = group[-1]["voice"]
    heard = calls.Call(language=group[-1]["heard"])
    chat.notes["language"] = calls._language(heard, said, chat.notes)
    chat.heard(said)
    notes = chat.notes
    options = notes.pop("options", [])
    picked = re.fullmatch(r"\s*(\d)\s*[.)]?\s*", said)
    if picked and 1 <= int(picked.group(1)) <= len(options):
        return _pressed(chat, options[int(picked.group(1)) - 1])

    if notes.get("saving"):
        number = clean_phone(said)
        if number:
            return _save(chat, number)
    last = next((text for who, text in reversed(chat.lines) if who == "us"), "")
    try:
        found = talk.wants(said, last)
    except Exception as error:
        log.warning("Prism couldn't tell what they want: %s", type(error).__name__)
        # The complaint path checks for danger in its own way, so anything longer goes there.
        found = {"wants": "problem" if notes.get("story") or len(said) >= 8 else "chat", "sure": 0}
    if found.get("language"):
        notes["language"] = found["language"]
    if found.get("emergency"):
        return _emergency(chat)
    if found.get("crisis"):
        return _crisis(chat)
    if notes.get("care"):
        return _stay_with(chat, said)

    wants = found["wants"]
    writing = bool(notes.get("story")) and not notes.get("draft")
    if wants in ("agree", "refuse") and not notes.get("draft"):
        wants = "problem" if writing else "chat"  # "yes" to "did you tell the bank?" is an answer
    if wants == "status" and writing and re.fullmatch(r"[\d\s-]+", said):
        wants = "problem"  # a PIN code has six digits too
    if wants == "agree" and found["sure"] < SURE:
        return _check(chat)
    if wants == "problem" and len(said) < 8 and not notes.get("story"):
        wants = "chat"
    {
        "problem": lambda: _problem(chat, said),
        "agree": lambda: _save(chat),
        "refuse": lambda: _change(chat),
        "status": lambda: _status(chat, said),
        "where": lambda: _where(chat, said),
        "restart": lambda: _again(chat),
        "chat": lambda: _small_talk(chat),
    }[wants]()


def _pressed(chat, button):
    """Each button carries the draft it was shown with, so an old one can't save a new draft."""
    what, _, which = button.partition(":")
    draft, filed = chat.notes.get("draft"), chat.notes.get("filed") or {}
    if what == "save" and which and which == filed.get("draft"):
        return _saved(chat, filed["reference"])
    if not draft:
        return chat.send(chat.phrase("ask"))
    if which != draft["id"]:
        return _show(chat)
    {"save": _save, "change": _change, "again": _again}.get(what, _show)(chat)


def _emergency(chat):
    chat.start_over()
    chat.send(directory.emergency(chat.language)["message"])


def _crisis(chat):
    """For someone who may be thinking of ending their life. The complaint can wait."""
    chat.start_over(care=True)
    kind = talk.friendly(
        chat.lines,
        "They may be thinking of ending their life. Forget the complaint. Say you're really glad "
        "they told you and you're sorry it hurts this much, then ask if someone is with them right "
        "now. No advice and no promises.",
        chat.language,
    )
    if kind:
        chat.send(kind)
    chat.send(directory.crisis(chat.language)["message"])


def _stay_with(chat, said):
    """No complaint, office or question about it until they bring it up themselves."""
    try:
        ready = talk.ready_to_write(said)
    except Exception as error:
        log.warning("Prism couldn't tell if they're ready: %s", type(error).__name__)
        ready = False
    if ready:
        return _again(chat)
    task = (
        "They may have been thinking of ending their life. Just be with them: answer kindly what they "
        "said. No advice, no promises, and nothing about a complaint or what they lost."
    )
    line = talk.friendly(chat.lines, task, chat.language)
    chat.send(line or directory.crisis(chat.language)["message"])


def _introduce(chat):
    if chat.new:
        chat.send(chat.phrase("who"))


def _problem(chat, said):
    if chat.notes.get("filed"):
        chat.start_over()
    notes = chat.notes
    if not store.allow("assist:everyone", settings.ASSISTS_PER_DAY, hours=24):
        full = "This demo has reached its limit for today. Please come back tomorrow."
        return chat.send(talk.translated(full, chat.language))
    draft = notes.pop("draft", None)
    notes.pop("saving", None)
    story = [*notes.get("story", []), {"question": notes.get("question", ""), "answer": said}]
    while len(story) > settings.MAX_TURNS:  # the writer sees this many turns, so none may be lost
        first, second, *rest = story
        story = [{**first, "answer": f"{first['answer']}\n{second['answer']}"}, *rest]
    asked = notes.setdefault("asked", [])
    # With a finished complaint on the screen they are correcting it, so no more questions.
    ask_more = not draft and len(asked) < settings.MAX_QUESTIONS
    try:
        step = intake.assist(story[0]["answer"], story[1:], ask_more, asked)
    except Exception:
        # They'll be asked to send it again, so what was there before stays as it was.
        if draft:
            notes["draft"] = draft
        chat.save()
        raise
    if step["step"] == "emergency":
        return _emergency(chat)
    if step["step"] == "crisis":
        return _crisis(chat)

    notes["story"] = story
    notes.pop("question", None)
    if step["language"] == ai.SAME_SCRIPT.get(chat.language):
        notes["language"] = step["language"]  # Marathi, not Hindi
    _introduce(chat)
    if step["office"]["urgent"] and not notes.get("warned"):
        notes["warned"] = True
        comfort = talk.friendly(
            chat.lines,
            "They were just cheated and may be shaking. Only comfort them: a few kind words about "
            "what they said, and that it isn't their fault. No question and no advice.",
            chat.language,
        )
        if comfort:
            chat.send(comfort)
        # The office was found before the language was certain, so its warning is looked up again.
        chat.send(directory.office(step["office"]["category"], language=chat.language)["warning"])
    elif step["question"] and store.has_waiting(chat.id):
        return  # They're still telling it. The next turn has the rest, and may answer this already.
    if step["question"]:
        asked.append(step["detail"])
        notes["question"] = step["question"]
        return chat.send(_ask(chat, step["question"]))
    complaint = step["complaint"]
    if chat.number:
        complaint = calls._without_number(complaint, chat.number)
    notes["draft"] = {
        "id": secrets.token_hex(4),
        "summary": step["summary"],
        "form": {
            "title": step["title"],
            "complaint": complaint,
            "category": step["office"]["category"],
            "state": step["state"],
            "language": step["language"],
            "urgency": step["urgency"],
        },
    }
    _show(chat)


def _ask(chat, question):
    """The next question, with a friend's reaction to what they just said."""
    task = f'React to what they just said, then ask only this, in your own words: "{question}"'
    secret = any(HIDDEN in text for who, text in chat.lines if who == "them")
    if secret and not chat.notes.get("told_off"):
        chat.notes["told_off"] = True
        task = (
            "They sent a secret number, such as an OTP or a card number. In a few words, gently tell "
            f'them never to share it, even with you. Then ask only this: "{question}"'
        )
    text = talk.friendly(chat.lines, task, chat.language)
    return text if "?" in text else question


def _buttons(chat):
    draft = chat.notes["draft"]["id"]
    return [(f"{what}:{draft}", chat.phrase(what)) for what in ("save", "change", "again")]


def _show(chat):
    """The finished complaint, then what it says in their own language, then the question."""
    draft = chat.notes["draft"]
    chat.send(f"*{draft['form']['title']}*\n\n{draft['form']['complaint']}", aloud="")
    chat.send(f"{draft['summary']}\n\n{chat.phrase('right')}", buttons=_buttons(chat))


def _check(chat):
    """Something like a yes, but not clearly one."""
    chat.send(chat.phrase("right"), buttons=_buttons(chat))


def _change(chat):
    chat.notes.pop("saving", None)
    chat.send(chat.phrase("fix"))


def _again(chat):
    chat.start_over()
    chat.send(chat.phrase("ask"))


def _save(chat, number=""):
    draft = chat.notes["draft"]
    given, number = number, number or chat.number
    if not number:
        chat.notes["saving"] = True
        return chat.send(chat.phrase("number"))
    form = {**draft["form"], "complaint": calls._without_number(draft["form"]["complaint"], number)}
    saved = intake.file(
        **form, phone=number, channel="whatsapp", source_id=f"{chat.id}:{draft['id']}"
    )
    chat.start_over(filed={"reference": saved["reference"], "draft": draft["id"], "number": number})
    _saved(chat, saved["reference"], given)
    chat.send(
        f"{chat.phrase('demo')}\n\n{_office(chat, saved['office'])}",
        aloud=f"{chat.phrase('demo')} {_office_aloud(chat, saved['office'])}",
    )


def _saved(chat, reference, number=""):
    text = chat.phrase("saved", reference=f"*{reference}*")
    aloud = chat.phrase("saved", reference=calls._slowly(reference, chat.language))
    chat.send(text + (f"\n{number[:3]} {number[3:8]} {number[8:]}" if number else ""), aloud=aloud)


def _office(chat, office):
    """The real office, in lines that can be tapped. Names and numbers come from the directory."""
    lines = [
        f"*{office['department']}*",
        talk.translated(office["first_step"], chat.language),
        office["helpline"],  # on its own, because a translator once dropped a digit
        talk.translated(office["helpline_note"], chat.language),
        office["link"],
    ]
    if portal := office["state_portal"]:
        lines += [
            f"\n*{portal['name']}*",
            talk.translated(portal["note"], chat.language),
            portal["helpline"],
            portal["link"],
        ]
    return "\n".join(line for line in lines if line)


def _office_aloud(chat, office):
    first = talk.translated(office["first_step"], chat.language)
    return " ".join(x for x in (f"{office['department']}.", first, office["helpline"]) if x)


def _where(chat, said):
    notes = chat.notes
    told = [turn["answer"] for turn in notes.get("story", [])]
    if notes.get("filed") and len(said.split()) > 5:
        chat.start_over()
        notes = chat.notes
    if draft := notes.get("draft"):
        office = directory.office(draft["form"]["category"], draft["form"]["state"])
    elif told or len(said.split()) > 5:
        office = directory.office(ai.sort("\n".join([*told, said]))["category"])
        # Kept, so "yes, write it" doesn't mean telling it all again
        notes.setdefault("story", []).append({"question": "", "answer": said})
    else:
        return _small_talk(chat)
    _introduce(chat)
    chat.send(_office(chat, office), aloud=_office_aloud(chat, office))
    if draft:
        return _check(chat)
    question = notes.get("question")
    offer = "Offer to write the complaint with them right now, and ask if they want that."
    line = _ask(chat, question) if question else talk.friendly(chat.lines, offer, chat.language)
    if line:
        chat.send(line)


def _status(chat, said):
    """Needs the complaint number and the mobile number it was saved with, as on the website."""
    found, filed = re.search(r"(?<!\d)\d{6}(?!\d)", said), chat.notes.get("filed", {})
    mobile = calls._MOBILE.search(said)
    number = clean_phone(mobile.group()) if mobile else chat.number
    reference = found.group() if found else ""
    if not reference and filed:  # "any news?" means the one they saved in this chat
        reference, number = filed["reference"], filed["number"]
    if not reference or not number:
        need = "the 6-digit complaint number" + (
            "" if number else " and the mobile number it was saved with"
        )
        task = f"They want to know about a complaint they made before. Ask them to send {need}."
        line = talk.friendly(chat.lines, task, chat.language)
        return chat.send(line or talk.translated(f"Please send {need}.", chat.language))
    try:
        complaint = intake.track(reference, number)
    except intake.Problem as problem:
        return chat.send(talk.translated(str(problem), chat.language))
    latest = complaint["updates"][-1]
    day = datetime.fromisoformat(complaint["filed_at"]).strftime("%d %B").lstrip("0")
    text = f'About your complaint "{complaint["title"]}" from {day}: {NEWS[complaint["status"]]}.'
    if latest["note"]:
        text += f' The officer wrote: "{latest["note"]}"'
    chat.send(talk.translated(text, chat.language))


def _small_talk(chat):
    notes, draft = chat.notes, chat.notes.get("draft")
    if chat.new:
        chat.send(chat.phrase("who"))
        return chat.send(chat.phrase("ask"))
    task = "Answer what they just said, like a friend would."
    if notes.get("saving"):
        task += " Then ask for their 10-digit mobile number again, because it can't be saved without one."
    elif draft:
        task += " Then ask if the complaint you showed them is right. It is not saved yet."
    elif notes.get("question"):
        task += f' Then ask this again in other words: "{notes["question"]}"'
    elif notes.get("filed"):
        task += " Their complaint is already saved, so don't ask for anything."
    line = talk.friendly(chat.lines, task, chat.language)
    if draft and not notes.get("saving"):
        return chat.send(line or chat.phrase("right"), buttons=_buttons(chat))
    chat.send(line or notes.get("question") or chat.phrase("number" if notes.get("saving") else "ask"))
