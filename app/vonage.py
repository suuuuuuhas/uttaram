"""WhatsApp through Vonage's free test number, for as long as Meta wants business papers.

The chat itself is the one in whatsapp.py. This file only carries messages in and out.

The test number allows 100 messages a month and one a second, so a whole reply goes out as one
message. Its choices are numbered and not buttons, because Vonage doesn't say if buttons work on
the test number, and it accepts a message first and refuses it later without an error here.
"""

import hmac
import logging
import time
from datetime import datetime
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Response

from . import settings, store, whatsapp

log = logging.getLogger(__name__)
SEND = "https://messages-sandbox.nexmo.com/v1/messages"
router = APIRouter(prefix="/api/vonage")


# --- What whatsapp.py needs from whoever carries its messages ---


def _send(address, **message):
    to = address.get("to") or address["recipient"]  # their number, or their ID if it's hidden
    reply = httpx.post(
        SEND,
        json={"channel": "whatsapp", "from": settings.VONAGE_NUMBER, "to": to, **message},
        auth=(settings.VONAGE_API_KEY, settings.VONAGE_API_SECRET),
        timeout=20,
    )
    reply.raise_for_status()


def text(address, words):
    _send(address, message_type="text", text=words[:4096])


def voice_note(address, note):
    """Vonage fetches the sound from us, so it waits under an address nobody can guess."""
    if not settings.SITE_ADDRESS:
        return
    sound = store.keep_sound(note)
    time.sleep(1.1)  # one message a second
    _send(address, message_type="audio", audio={"url": f"https://{settings.SITE_ADDRESS}/api/vonage/note/{sound}.opus"})


def typing(message_id):
    """Needs a kind of key that the test number doesn't have."""


def sound(audio):
    """The recording behind a voice note. Only fetched from Vonage, whatever the message says."""
    place = urlparse(audio.get("url", ""))
    if place.scheme != "https" or not (place.hostname or "").endswith((".nexmo.com", ".vonage.com")):
        log.warning("A voice note came from an unknown place: %s", place.hostname)
        raise ValueError("unknown place")
    reply = httpx.get(audio["url"], timeout=20, follow_redirects=True)
    reply.raise_for_status()
    return reply.content


# --- What Vonage sends ---


@router.get("/note/{sound_id}.opus")
def note(sound_id: str):
    found = store.sound(sound_id)
    if not found:
        raise HTTPException(404)
    return Response(found, media_type="audio/ogg", headers={"Cache-Control": "no-store"})


@router.post("/{key}")
def receive(key: str, event: dict):
    """Messages, and news of messages. Vonage's page doesn't say if the test number signs these,
    so the address itself holds a secret that only Vonage was given."""
    right = settings.WHATSAPP_VERIFY_TOKEN if settings.VONAGE_ON else ""
    if not right or not hmac.compare_digest(key.encode(), right.encode()):
        raise HTTPException(404)
    if event.get("message_type"):
        message = _as_meta(event)
        whatsapp._handle(message, CARRIER)
    elif event.get("status") in ("rejected", "undeliverable"):
        error = event.get("error") or {}
        log.error("Vonage didn't deliver a reply: %s %s", error.get("title"), str(error.get("type"))[-60:])
    return {"ok": True}


def _as_meta(event):
    """The same message in the shape whatsapp.py reads."""
    kind, sender = event["message_type"], str(event.get("from", ""))
    try:
        sent = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError, AttributeError):
        sent = time.time()
    message = {
        "id": f"vonage:{event.get('message_uuid', '')}",
        "timestamp": str(int(sent)),
        "type": kind,
        # Someone with a hidden number has an ID like IN.1349 here
        "from": sender if sender.isdigit() else "",
        "from_user_id": sender,
    }
    if kind == "text":
        message["text"] = {"body": event.get("text", "")}
    elif kind == "reply":
        message |= {"type": "interactive", "interactive": {"button_reply": event.get("reply") or {}}}
    else:
        message[kind] = event.get(kind) if isinstance(event.get(kind), dict) else {}
    return message


class CARRIER:
    """These functions as one thing that can be handed over."""

    ONE_MESSAGE = True
    text = staticmethod(text)
    voice_note = staticmethod(voice_note)
    typing = staticmethod(typing)
    sound = staticmethod(sound)
