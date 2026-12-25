"""What the phone agent can do. Sarvam runs the call and asks these addresses for help.

Every reply is one plain instruction for the agent in `result`, such as what to ask next.
What the caller said is kept here under the call's ID, so the agent never has to repeat it
and can't change a fact between the read-back and the filing.
"""

import hmac
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, wait
from difflib import SequenceMatcher

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, field_validator

from . import ai, directory, intake, settings, store
from .privacy import mask, phone as clean_phone

log = logging.getLogger(__name__)

TROUBLE = (
    "Say sorry, there is a technical problem and nothing was saved. "
    "Ask them to call again in a few minutes."
)


def only_our_agent(authorization: str = Header(default="")):
    if not hmac.compare_digest(authorization.encode(), f"Bearer {settings.CALL_TOKEN}".encode()):
        raise HTTPException(401)


router = APIRouter(prefix="/api/call", dependencies=[Depends(only_our_agent)])


class Call(BaseModel):
    """Sarvam fills in the first two. The rest comes from the agent."""

    call_id: str = ""
    caller: str = ""
    said: str = ""
    state: str = ""
    reference: str = ""
    phone: str = ""
    call_back: str = ""

    @field_validator("*", mode="before")
    @classmethod
    def as_text(cls, value):
        """Takes a number, true or nothing too. Refusing it would leave the agent with no words."""
        return "" if value is None else str(value)[: settings.MAX_TEXT]


def _result(work, call):
    """The agent must always get something it can say, so problems become words too."""
    if not call.call_id.strip():
        # Without an ID, two callers could end up in each other's notes.
        log.warning("%s was asked for without a call ID", work.__name__)
        return {"result": TROUBLE}
    try:
        return {"result": work(call)}
    except intake.Problem as problem:
        return {"result": f"Tell the caller: {problem}"}
    except Exception as error:
        log.error("%s failed: %s", work.__name__, type(error).__name__)
        return {"result": TROUBLE}


def _limit(call):
    if not store.allow(f"call:{call.call_id}", settings.TURNS_PER_CALL):
        raise intake.Problem("This call has gone on for long. Please call again.")
    if not store.allow("assist:everyone", settings.ASSISTS_PER_DAY, hours=24):
        raise intake.Problem("This demo has reached its limit for today. Please call tomorrow.")


# Sarvam doesn't always pass on the caller's number.
_ASK_NUMBER = (
    "ask for their 10-digit mobile number. They may say it in parts, so wait until you have all "
    "10 digits. Repeat them back once, and when they say it's right, use file_complaint with it."
)


def _digits(text):
    return ", ".join(text)


def _same_breath(last, said):
    """While someone is still talking, Sarvam sends what they said so far, again and again.

    On the second real call that used up all three questions before one was asked. Returns the
    whole sentence if this is more of the last one, or "" if it's a new answer.
    """
    before, seconds = last["said"], time.time() - last["at"]
    if not before or not said:
        return ""
    grown = SequenceMatcher(None, before, said[: len(before)]).ratio() > 0.8
    if grown and seconds < settings.SAME_BREATH_SECONDS:
        return max(before, said, key=len)
    if grown and len(before) >= 15 and len(said) > len(before) and seconds < 15:
        return said
    return f"{before} {said}" if seconds < settings.SAME_BREATH_SECONDS else ""


def _next_step(office):
    """The one official step to say out loud. The rest is only for callers who ask."""
    if office["helpline"]:
        return f"call {office['helpline']}, {office['department']}"
    if office["state_portal"]:
        return f"use {office['state_portal']['name']} or go to {office['department']}"
    return f"go to {office['department']}"


def _where(office):
    """The official way to complain, in words that can be spoken."""
    parts = [f"The right place is {office['department']}.", office["first_step"]]
    if office["helpline"]:
        parts.append(f"The helpline is {office['helpline']}. {office['helpline_note']}")
    if office["state_portal"]:
        portal = office["state_portal"]
        parts.append(f"Their state also has {portal['name']}. {portal['note']}")
        if portal["helpline"]:
            parts.append(f"Its number is {portal['helpline']}.")
    if not office["helpline"] and not (office["state_portal"] or {}).get("helpline"):
        parts.append("There is no single helpline for this. Don't guess a number.")
    return " ".join(part.strip() for part in parts if part.strip())


def _speak(language):
    """The agent slips back into English unless each reply names the language."""
    return f"Speak {language} now. "


def _emergency(language):
    message = directory.emergency(language)["message"]
    return (
        f"{_speak(language)}Say this at once: \"{message}\" "
        "Don't take a complaint. End the call so they can dial."
    )


@router.post("/start")
def start(call: Call | None = None):
    """Runs as the call begins. Wakes the database and Prism, whose first replies are slow."""
    pool = ThreadPoolExecutor(2)
    wait([pool.submit(store.wake), pool.submit(ai.wake)], timeout=2)
    pool.shutdown(wait=False)
    return {"result": "ready"}


@router.post("/tell")
def tell(call: Call):
    return _result(_tell, call)


def _tell(call):
    _limit(call)
    said = mask(call.said.strip())
    notes = store.notes(call.call_id) or {"problem": "", "turns": [], "asked": "", "draft": None}
    if notes.get("filed"):
        return "This call's complaint is already saved. For another problem, ask them to call again."
    last = notes.pop("last", None)
    whole = _same_breath(last, said) if last else ""
    if whole:
        notes, said = last["before"], whole
    before_this = json.loads(json.dumps(notes))
    if not notes["problem"]:
        if len(said) < 8:
            return "Ask the caller to say a little more about what happened."
        notes["problem"] = said
    else:
        question = notes["asked"] or "Is this right?"
        notes["turns"].append({"question": question, "answer": said or "I don't know"})

    language = ai.spoken(said)
    if language == "English" and len(said.split()) < 4:
        language = notes.get("language", language)  # "80000" or "OK" doesn't mean they switched
    notes["language"] = language
    first_time = not notes["turns"]
    step = intake.assist(notes["problem"], notes["turns"], ask_more=not notes["draft"])
    if step["step"] == "emergency":
        store.forget(call.call_id)
        return _emergency(language)

    before = _speak(language)
    if said != call.said.strip():
        before += "First tell them never to share an OTP, PIN or card number, not even with you. "
    if first_time and step["office"]["urgent"]:
        before += f"Say this clearly: \"{step['office']['warning']}\" Then go on. "
    notes["asked"] = step["question"]
    if not step["question"]:
        notes["draft"] = {
            "title": step["title"],
            "complaint": step["complaint"],
            "category": step["office"]["category"],
            "state": step["state"],
            "language": step["language"],
            "urgency": step["urgency"],
        }
    notes["last"] = {"said": said, "at": time.time(), "before": before_this}
    store.note(call.call_id, notes)
    if step["question"]:
        return f"{before}Ask only this: \"{step['question']}\""
    return (
        f"{before}Say that this is what you wrote for them, then read it out word for word: "
        f"\"{step['summary']}\" "
        "Then ask if it is right, and if you may save it with their phone number. "
        "If something is wrong, ask what to change and use tell_problem with their correction. "
        f"If they say yes to both, {_ASK_NUMBER if not clean_phone(call.caller) else 'use file_complaint.'}"
    )


@router.post("/file")
def file(call: Call):
    return _result(_file, call)


def _file(call):
    notes = store.notes(call.call_id) or {}
    if notes.get("filed"):
        return notes["filed"]
    if not notes.get("draft"):
        return "Nothing is ready to save yet. Ask what happened, then use tell_problem."
    number = clean_phone(call.caller) or clean_phone(call.phone)
    if not number:
        return f"{_speak(notes['language'])}Kindly {_ASK_NUMBER}"
    call_back = call.call_back.strip().lower() in {"true", "yes", "1"}
    saved = intake.file(
        **notes["draft"],
        phone=number,
        channel="phone",
        call_back=call_back,
        source_id=call.call_id,
    )
    office = saved["office"]
    result = (
        f"{_speak(notes['language'])}It is saved. Say only these three short things, then stop. "
        f"One: the reference number is {_digits(saved['reference'])}. Say it twice, slowly. "
        "Two: this is a demo, so it hasn't gone to the government. "
        f"Three: to complain for real, {_next_step(office)}. "
        "Then ask if they need anything else. Don't add hours, other numbers or advice. "
        f"Only if they ask for more, you may use this: {_where(office)}"
    )
    store.note(call.call_id, {"filed": result})  # what they said is no longer needed here
    return result


@router.post("/check")
def check(call: Call):
    return _result(_check, call)


def _check(call):
    found = intake.track(call.reference, clean_phone(call.caller) or call.phone)
    latest = found["updates"][-1]
    note = f" The latest note says: {latest['note']}" if latest["note"] else ""
    return (
        f"Tell them, in their language: the complaint about \"{found['title']}\" was filed on {found['filed_at'][:10]}. "
        f"Its status is: {found['status']}.{note}"
    )


@router.post("/where")
def where(call: Call):
    return _result(_place, call)


def _place(call):
    _limit(call)
    said = mask(call.said.strip())
    if len(said) < 4:
        return "Ask what their problem is about."
    found = ai.sort(said)
    if found["emergency"]:
        return _emergency(ai.spoken(said))
    office = directory.office(found["category"], call.state)
    return (
        f"{_speak(ai.spoken(said))}Say this in one sentence: they can {_next_step(office)}. "
        "Then ask if they want help writing the complaint. "
        f"Only if they ask for more, you may use this: {_where(office)}"
    )
