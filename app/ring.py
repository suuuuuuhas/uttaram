"""Rings people back when their complaint moves. Sarvam places the call from our own number.

Only people who said yes are rung, only in the daytime, and only a few times. A call about
harassment could be picked up by the wrong person, so those complaints are never rung about.

The agent that rings doesn't know what the complaint is about. In practice calls it told someone
else in the house about a rejected PF claim, although it was told not to. So the person has to say
what they complained about, and only then does this site hand over the news.
"""

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends

from . import ai, calls, directory, settings, store
from .spoken import SPOKEN

log = logging.getLogger(__name__)
INDIA = timezone(timedelta(hours=5, minutes=30))
SARVAM = "https://apps.sarvam.ai/api/outbounds/v1"
RESULTS = {"connected": "answered", "busy": "no answer", "no_answer": "no answer"}
NEWS = {
    "With the department": "an officer has picked it up, and it is with the department now",
    "Needs more details": "the officer needs more details before it can move",
    "Resolved": "the officer has marked it as fixed",
}


router = APIRouter(prefix="/api/call", dependencies=[Depends(calls.only_our_agent)])


def proof(ring_id):
    """Sent along with a call and handed back with its result, so nobody can make results up."""
    return hmac.new(settings.APP_SECRET.encode(), f"ring:{ring_id}".encode(), hashlib.sha256).hexdigest()


def _now():
    return datetime.now(INDIA)


def cannot(complaint):
    """Why this person can't be rung right now, in words for the officer. "" if they can."""
    if not complaint["call_back"]:
        return "They didn't ask for a call."
    if not directory.may_ring(complaint["category"]):
        return "We never ring about harassment, because someone else might pick up."
    if complaint["status"] not in NEWS:
        return "There is no news to tell them yet."
    if not settings.CALL_BACKS_ON:
        return "Call backs aren't switched on yet."
    first, last = settings.CALL_BACK_HOURS
    if not first <= _now().hour < last:
        return "It's too late or too early to ring. Use the Ring them button between 9 AM and 9 PM."
    return ""


def _language(complaint):
    """Sarvam's voice can't speak every language we can read."""
    return complaint["language"] if "hello" in SPOKEN.get(complaint["language"], {}) else "English"


def _request(complaint, ring_id):
    org, workspace, agent, version, connection = settings.CALL_BACK_ROUTE.split("/")
    language = _language(complaint)
    body = {
        "app_config": {
            "app_id": agent,
            "app_version": int(version),
            "connection_config": {
                "connection_id": connection,
                "agent_phone_number": settings.PHONE_NUMBER,
            },
            # No details here: whoever picks up may not be the person who complained.
            "agent_variables": {"speak": language, "ring": ring_id},
            "app_overrides": {
                "initial_bot_message": SPOKEN[language]["hello"].format(name=settings.APP_NAME),
                "initial_language_name": language,
            },
        },
        "user_config": {"user_phone_number": complaint["phone"]},
    }
    if settings.SITE_ADDRESS:
        body["webhook_config"] = {
            "url": f"https://{settings.SITE_ADDRESS}/api/rang",
            "metadata": {"ring": ring_id, "proof": proof(ring_id)},
        }
    return f"{SARVAM}/orgs/{org}/workspaces/{workspace}/outbounds", body


def ring(complaint):
    """Rings about the latest change. Returns what happened, in words for the officer."""
    problem = cannot(complaint)
    if problem:
        return problem
    update = complaint["updates"][-1]
    ring_id = store.start_ring(update["id"])
    if not ring_id:
        return "They have already been rung about this."
    try:
        if not store.allow(
            f"ring:{complaint['phone']}", settings.CALL_BACKS_PER_NUMBER, hours=24
        ) or not store.allow("ring:everyone", settings.CALL_BACKS_PER_DAY, hours=24):
            store.end_ring(ring_id, "failed")
            return "That's enough calls for today. Try again tomorrow."
        address, body = _request(complaint, ring_id)
        reply = httpx.post(
            address, json=body, headers={"X-API-Key": settings.VOICE_AGENTS_KEY}, timeout=15
        )
        reply.raise_for_status()
    except Exception as error:
        # The error's text could hold a phone number, so only its type and status are kept.
        status = getattr(getattr(error, "response", None), "status_code", "")
        log.error("A call back failed: %s %s", type(error).__name__, status)
        store.end_ring(ring_id, "failed")
        return "The change is saved, but the call didn't go through."
    return "Ringing them now."


def rang(result):
    """Sarvam's report once the call is over. Its transcript is not kept."""
    details = (result.get("webhook_config") or {}).get("metadata") or {}
    ring_id = str(details.get("ring", ""))
    if not ring_id or not hmac.compare_digest(str(details.get("proof", "")).encode(), proof(ring_id).encode()):
        return False
    store.end_ring(ring_id, RESULTS.get(result.get("status"), "failed"))
    return True


class Picked(calls.Call):
    """What the call-back agent passes on once somebody has picked up."""

    ring: str = ""


@router.post("/news")
def news(call: Picked):
    return calls.result(_news, call)


# Made up, so the agent can be tried in Sarvam's chat without touching anyone's real complaint.
_PRACTICE = {
    "reference": "123456",
    "title": "No water in twenty homes",
    "complaint": "There has been no water in twenty houses in Ganesh Nagar, Karimnagar, for five days.",
    "category": "water",
    "state": "Telangana",
    "language": "Telugu",
    "status": "With the department",
    "updates": [{"note": "A water tanker will come on Saturday morning."}],
}


def _news(call):
    practising = call.ring.strip() == "practice"
    complaint = _PRACTICE if practising else store.rung_about(call.ring.strip())
    if not complaint:
        return "Say sorry for the trouble, there is no news after all, and say bye."
    speak = f"Speak {_language(complaint)}, or whichever language they are using now. "
    notes = store.notes(call.call_id) or {"wrong": 0}
    if not notes.get("sure"):
        said = call.said.strip()
        known = complaint["reference"] in "".join(c for c in said if c.isdigit())
        if not known and (
            len(said) < 4 or not ai.same_complaint(said, complaint["title"], complaint["complaint"])
        ):
            notes["wrong"] += 1
            store.note(call.call_id, notes)
            if notes["wrong"] < 2:
                return (
                    f"{speak}That isn't it, or they didn't say. Don't guess what it was about and "
                    "don't give a hint. If they never complained, say sorry for the trouble and bye. "
                    "Otherwise ask once more, in a few words, what they had complained about."
                )
            return (
                f"{speak}You may have the wrong person. Don't say what it was about. Say sorry for the "
                "trouble, and that whoever complained can see the news on our website with their "
                "complaint number. Then bye."
            )
        store.note(call.call_id, {**notes, "sure": True})
    update = complaint["updates"][-1]
    note = f" The officer's note: \"{update['note']}\"" if update["note"] else ""
    extra = {
        "Resolved": "Then ask if it really is fixed. If it isn't, say sorry and that it's good they told you. ",
        "Needs more details": "You can't take the details on this call, so say that plainly. ",
    }.get(complaint["status"], "")
    office = directory.office(complaint["category"], complaint["state"])
    return (
        f"{speak}It's them. This turn has only the news, like a friend would say it, in one or two "
        f"short sentences: about \"{complaint['title']}\", {NEWS[complaint['status']]}.{note} "
        f"{extra}Say days and times exactly as the note does, never adding today or tomorrow. "
        "No demo talk and no bye yet, they need to react first. That is all you know, so if "
        "they ask more, say you don't know. For later, in your very last turn: this is still only our "
        "demo, so for the real thing they should "
        f"{calls.next_step(office, _language(complaint))}. Then a warm bye about their own problem."
    )
