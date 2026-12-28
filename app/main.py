"""The website, and the addresses its pages call."""

import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from . import (
    ai, bill, calls, card, dictate, directory, intake, letter, office, reply, ring, settings, store,
    visitors, voice, vonage, web_call, whatsapp,
)  # fmt: skip

log = logging.getLogger(__name__)
HERE = Path(__file__).parent


@asynccontextmanager
async def lifespan(_):
    try:
        store.create_tables()
    except store.NotConnected:
        log.warning("No database is connected, so complaints can't be saved")
    except Exception as error:
        log.error("The database could not be prepared: %s", type(error).__name__)
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(calls.router)
app.include_router(office.router)
app.include_router(ring.router)
app.include_router(whatsapp.router)
app.include_router(vonage.router)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
pages = Jinja2Templates(directory=HERE / "templates")
pages.env.globals.update(
    app_name=settings.APP_NAME,
    phone_number=settings.PHONE_NUMBER,
    # +91 80000 12345 is easier to read and dial than +918000012345
    phone_shown=re.sub(r"^\+91(\d{5})(\d{5})$", r"+91 \1 \2", settings.PHONE_NUMBER),
    call_backs=settings.CALL_BACKS_ON,
    contact_email=settings.CONTACT_EMAIL,
    web_calls=settings.WEB_CALLS_ON,
    words=card.WORDS,
    voices=list(voice.CODES),
    # wa.me wants the number without + or spaces
    whatsapp=re.sub(r"\D", "", settings.WHATSAPP_NUMBER) if settings.WHATSAPP_ON else "",
)


@app.middleware("http")
async def safety_headers(request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; img-src 'self' data:; frame-ancestors 'none'; "
        "media-src 'self' blob:; "
        f"connect-src 'self'{' wss://*.sarvam.ai' if settings.WEB_CALLS_ON else ''}; "
        "base-uri 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


def _error(status, message):
    return JSONResponse({"error": message}, status_code=status)


@app.exception_handler(intake.Problem)
async def on_problem(_, error):
    return _error(400, str(error))


@app.exception_handler(RequestValidationError)
async def on_bad_request(_, __):
    return _error(400, "Something was missing or too long. Please check and try again.")


@app.exception_handler(ai.Unavailable)
async def on_ai_down(_, __):
    return _error(503, "The complaint writer isn't answering. Please try again in a minute.")


@app.exception_handler(store.NotConnected)
async def on_no_database(_, __):
    return _error(503, "This demo can't save complaints yet. Its database isn't connected.")


@app.get("/")
def home(request: Request):
    return pages.TemplateResponse(request, "home.html", {"categories": directory.categories()})


@app.get("/track")
def track_page(request: Request):
    return pages.TemplateResponse(request, "track.html")


@app.get("/privacy")
def privacy_page(request: Request):
    return pages.TemplateResponse(request, "privacy.html")


@app.get("/office")
def office_page(request: Request):
    return pages.TemplateResponse(
        request,
        "office.html",
        {"signed_in": office.signed_in(request), "closed": not settings.OFFICE_PASSWORD},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/rang")
def rang(result: dict):
    """Sarvam says how a call back went. Results without our proof are ignored."""
    return {"ok": ring.rang(result)}


@app.get("/health")
def health():
    return {"ok": True}


class Answer(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=1000)


class Said(BaseModel):
    problem: str = Field(max_length=settings.MAX_TEXT)
    answers: list[Answer] = Field(default=[], max_length=settings.MAX_QUESTIONS)
    bill: str = Field(default="", max_length=900)


@app.post("/api/assist")
def assist(said: Said, request: Request):
    visitors.limit(request, "assist", settings.ASSISTS_PER_VISITOR_PER_HOUR)
    if not store.allow("assist:everyone", settings.ASSISTS_PER_DAY, hours=24):
        raise intake.Problem("This demo has reached its limit for today. Please come back tomorrow.")
    answers = [a.model_dump() for a in said.answers]
    if not said.bill.strip():
        return intake.assist(said.problem, answers)
    # The bill comes along as something they told us, but it isn't one of the questions.
    from_bill = {"question": "", "answer": said.bill.strip()}
    may_ask = len(answers) < settings.MAX_QUESTIONS
    return intake.assist(said.problem, [from_bill, *answers], may_ask)


async def _upload(request):
    """The body as it is, so no form library is needed. Stops reading once it is too big."""
    body = b""
    async for piece in request.stream():
        body += piece
        if len(body) > settings.MAX_UPLOAD:
            raise intake.Problem("That file is too big. Please try a smaller one.")
    if not body:
        raise intake.Problem("Nothing arrived. Please try again.")
    return body


def _allow(request, what, each, everyone):
    visitors.limit(request, what, each)
    if not store.allow(f"{what}:everyone", everyone, hours=24):
        raise intake.Problem("This demo has reached its limit for today. You can still type it.")


@app.post("/api/bill")
async def read_bill(request: Request):
    """A photo of a bill, turned into the few facts a complaint needs."""
    photo = await _upload(request)

    def work():
        _allow(request, "bill", settings.BILLS_PER_VISITOR_PER_HOUR, settings.BILLS_PER_DAY)
        try:
            return {"bill": bill.read(photo)}
        except bill.Unreadable as error:
            raise intake.Problem(
                "We couldn't read a bill in that. Try a clear photo in good light, or type it."
            ) from error

    return await run_in_threadpool(work)


class Letter(BaseModel):
    title: str = Field(max_length=300)
    complaint: str = Field(min_length=8, max_length=settings.MAX_TEXT)
    category: str = Field(max_length=40)
    state: str = Field(default="", max_length=40)


@app.post("/api/letter")
def print_letter(wanted: Letter, request: Request):
    """The complaint as a PDF. Nothing is saved, and nobody's name or number is asked for."""
    visitors.limit(request, "letter", settings.ASSISTS_PER_VISITOR_PER_HOUR)
    if wanted.category not in directory.categories():
        raise intake.Problem("Please choose what the problem is about.")
    try:
        made = letter.pdf(wanted.title, wanted.complaint, wanted.category, wanted.state)
    except letter.CannotPrint as error:
        raise intake.Problem(
            "The PDF can only print English letters. Change the other words, or copy the complaint."
        ) from error
    return Response(
        made,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="complaint-letter.pdf"'},
    )


@app.post("/api/read-letter")
async def read_letter(request: Request):
    """A photo or screenshot of a letter somebody got, as text they can check."""
    photo = await _upload(request)

    def work():
        _allow(request, "bill", settings.BILLS_PER_VISITOR_PER_HOUR, settings.BILLS_PER_DAY)
        try:
            return {"letter": reply.read(photo)}
        except bill.Unreadable as error:
            raise intake.Problem(
                "We couldn't read a letter in that. Try a clear photo or screenshot, or paste the words."
            ) from error

    return await run_in_threadpool(work)


class Got(BaseModel):
    letter: str = Field(max_length=settings.MAX_TEXT)
    wish: str = Field(default="", max_length=1000)
    language: str = Field(default="English", max_length=20)


@app.post("/api/explain")
def explain(got: Got, request: Request):
    """What a letter means, and an answer to it."""
    if len(got.letter.strip()) < 15:
        raise intake.Problem("Paste the letter or message first, or add a photo of it.")
    if got.language not in ai.LANGUAGES[:12]:
        raise intake.Problem("Please choose a language.")
    _allow(request, "reply", settings.REPLIES_PER_VISITOR_PER_HOUR, settings.REPLIES_PER_DAY)
    return reply.explain(got.letter, got.wish, got.language)


@app.get("/api/voice/{path:path}")
def start_web_call(path: str, request: Request):
    """A link for one call in the browser. Sarvam's package adds its own path, which isn't used."""
    if not settings.WEB_CALLS_ON:
        raise intake.Problem("Calls in the browser aren't switched on yet.")
    visitors.limit(request, "web-call", settings.WEB_CALLS_PER_VISITOR_PER_HOUR)
    if not store.allow("web-call:everyone", settings.WEB_CALLS_PER_DAY, hours=24):
        raise intake.Problem("This demo has reached its limit for today. You can still type it.")
    try:
        return JSONResponse(web_call.link(), headers={"Cache-Control": "no-store"})
    except web_call.Busy:
        return _error(503, "The line is busy. Please try again in a minute, or type it.")


@app.post("/api/hear")
async def hear(request: Request):
    """Up to half a minute of someone speaking, turned into the text they meant."""
    sound = await _upload(request)
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()

    def work():
        _allow(request, "hear", settings.CLIPS_PER_VISITOR_PER_HOUR, settings.CLIPS_PER_DAY)
        try:
            return {"text": dictate.heard(sound, kind if kind.startswith("audio/") else "audio/webm")}
        except dictate.Unclear as error:
            raise intake.Problem("We couldn't hear any words. Please try again, or type it.") from error

    return await run_in_threadpool(work)


class Complaint(BaseModel):
    title: str = Field(max_length=300)
    complaint: str = Field(max_length=settings.MAX_TEXT)
    category: str = Field(max_length=40)
    phone: str = Field(max_length=20)
    state: str = Field(default="", max_length=40)
    language: str = Field(default="English", max_length=20)
    urgency: str = Field(default="normal", max_length=10)
    call_back: bool = False
    agreed: bool


@app.post("/api/complaints")
def file_complaint(complaint: Complaint, request: Request):
    if not complaint.agreed:
        raise intake.Problem("Please tick the box to agree before filing.")
    visitors.limit(request, "file", settings.LOOKUPS_PER_HOUR)
    filed = intake.file(**complaint.model_dump(exclude={"agreed"}), channel="website")
    saved = filed.pop("saved")
    return {**filed, "card": card.make(saved)}


class Talk(BaseModel):
    # Sarvam's own ID for the call. Only the browser that made the call knows it.
    call_id: str = Field(min_length=16, max_length=200)


@app.post("/api/card")
def after_talk(talk: Talk, request: Request):
    """What a talk in the browser saved, to show when it ends."""
    visitors.limit(request, "card", settings.CLIPS_PER_VISITOR_PER_HOUR)
    return JSONResponse({"cards": card.after_call(talk.call_id)}, headers={"Cache-Control": "no-store"})


class Read(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    language: str = Field(max_length=20)


@app.post("/api/read")
def read_aloud(read: Read, request: Request):
    """The words on the page as sound, for people who don't read."""
    if read.language not in voice.CODES:
        raise intake.Problem("There is no voice for this language yet.")
    _allow(request, "read", settings.READS_PER_VISITOR_PER_HOUR, settings.READS_PER_DAY)
    try:
        sound = voice.say(read.text, read.language, "mp3")
    except Exception as error:
        log.warning("Couldn't read aloud: %s", type(error).__name__)
        sound = None
    if not sound:
        return _error(503, "The voice isn't answering. Please try again in a minute.")
    return Response(sound, media_type="audio/mpeg")


class Lookup(BaseModel):
    reference: str = Field(max_length=20)
    phone: str = Field(max_length=20)


@app.post("/api/track")
def track(lookup: Lookup, request: Request):
    visitors.limit(request, "track", settings.LOOKUPS_PER_HOUR)
    return intake.track(lookup.reference, lookup.phone)
