"""The office desk: read complaints, move them on and ring people back. Needs the password.

Officers see the last four digits of a phone number and nothing more. They don't need the rest,
because the site does the ringing.
"""

import hashlib
import hmac
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import directory, intake, ring, settings, store, visitors
from .privacy import mask

COOKIE = "desk"


def _pass(expires):
    """Tied to the password, so changing the password signs everyone out."""
    words = f"desk:{settings.OFFICE_PASSWORD}:{expires}"
    return hmac.new(settings.APP_SECRET.encode(), words.encode(), hashlib.sha256).hexdigest()


def signed_in(request):
    expires, _, given = request.cookies.get(COOKIE, "").partition(".")
    if not settings.OFFICE_PASSWORD or not expires.isdecimal() or int(expires) < time.time():
        return False
    return hmac.compare_digest(given.encode(), _pass(expires).encode())


def officers_only(request: Request, response: Response):
    if not signed_in(request):
        raise HTTPException(401)
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/api/office")
desk = APIRouter(dependencies=[Depends(officers_only)])


class Password(BaseModel):
    password: str = Field(max_length=200)


@router.post("/enter")
def enter(given: Password, request: Request, response: Response):
    visitors.limit(request, "password", settings.PASSWORD_TRIES_PER_HOUR)
    right = settings.OFFICE_PASSWORD.encode()
    if not right or not hmac.compare_digest(given.password.encode(), right):
        raise intake.Problem("That password isn't right.")
    seconds = settings.DESK_HOURS * 3600
    expires = str(int(time.time()) + seconds)
    response.set_cookie(
        COOKIE, f"{expires}.{_pass(expires)}", max_age=seconds,
        httponly=True, secure=settings.ON_VERCEL, samesite="strict",
    )  # fmt: skip
    return {"ok": True}


@router.post("/leave")
def leave(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


def _shown(letter):
    office = directory.office(letter["category"], letter["state"])
    return {**letter, "department": office["department"], "kind": office["name"]}


@desk.get("/letters")
def letters(status: str = ""):
    pile = store.pile(status if status in store.STATUSES else "")
    return {**pile, "letters": [_shown(letter) for letter in pile["letters"]]}


def _letter(letter_id):
    found = store.letter(letter_id)
    if not found:
        raise intake.Problem("That complaint isn't here any more.")
    return found


def _open_letter(letter_id):
    found = _shown(_letter(letter_id))
    last = found["updates"][-1]["ring"]
    problem = ring.cannot(found)
    if not problem and last in ("answered", "ringing"):
        problem = "They picked up." if last == "answered" else "Ringing them now."
    return {
        **{k: v for k, v in found.items() if k not in ("phone", "source_id")},
        "phone_ends": found["phone"][-4:],
        "can_ring": not problem,
        "about_ringing": problem or "You can ring them about the latest change.",
    }


@desk.get("/letters/{letter_id}")
def open_letter(letter_id: str):
    return _open_letter(letter_id)


class Change(BaseModel):
    status: str = Field(max_length=40)
    note: str = Field(default="", max_length=400)
    ring: bool = False


@desk.post("/letters/{letter_id}")
def change(letter_id: str, new: Change):
    before = _letter(letter_id)
    note = mask(new.note.strip())
    if new.status not in store.STATUSES:
        raise intake.Problem("Please choose one of the four trays.")
    if new.status == before["status"] and not note:
        raise intake.Problem("Nothing has changed. Pick another tray or write a note.")
    store.change(letter_id, new.status, note)
    said = ring.ring(_letter(letter_id)) if new.ring else ""
    return {"letter": _open_letter(letter_id), "said": f"Saved. {said}".strip()}


@desk.post("/letters/{letter_id}/ring")
def ring_them(letter_id: str):
    said = ring.ring(_letter(letter_id))
    return {"letter": _open_letter(letter_id), "said": said}


router.include_router(desk)
