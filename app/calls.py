"""What the phone agent can do. Sarvam runs the call and asks these addresses for help.

Every reply is one plain instruction for the agent in `result`, such as what to ask next.
What the caller said is kept here under the call's ID, so the agent never has to repeat it
and can't change a fact between the read-back and the filing.
"""

import difflib
import hmac
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, field_validator

from . import ai, directory, intake, settings, store
from .privacy import mask, phone as clean_phone
from .spoken import SPOKEN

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
    language: str = ""
    asked: str = ""

    @field_validator("*", mode="before")
    @classmethod
    def as_text(cls, value):
        """Takes a number, true or nothing too. Refusing it would leave the agent with no words."""
        return "" if value is None else str(value)[: settings.MAX_TEXT]


def result(work, call):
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


# Sarvam hides the caller's number on incoming calls.
_ASK_NUMBER = (
    "ask which mobile number to save it on, and stop there. Never guess it. People say it in "
    "bits, so let them finish all 10 digits. Don't say it back yourself. Use file_complaint with "
    "it exactly as they said it, keeping words like double and triple, and it tells you what to say."
)


def _spoken(language):
    return SPOKEN.get(language, SPOKEN["English"])


def _slowly(number, language="English"):
    """A number the way people dictate one: "four. seven. eight. then four. six. six".

    Measured on 25 Dec 2026 with Bulbul v4 at speed 0.9. Commas gave 0.46 to 0.67 seconds per
    digit, hardly slower than before. A stop after every digit gives about 0.72, and with "then" in
    the middle 0.76 to 0.92. Line breaks would give 1.0, but Sarvam's agent drops them, and digits
    joined up without a space come out at 0.4.
    """
    spoken = _spoken(language)
    words = spoken["digits"].split()
    parts = re.findall(r"\d+", str(number))
    if len(parts) > 1 and "+" not in str(number):  # 1800-11-1960 is said in its own three parts
        said = [". ".join(words[int(c)] for c in part) for part in parts]
        return f". {spoken['then']} ".join(said)
    said = [words[int(c)] for c in str(number) if c.isdigit()]
    if len(said) < 4:
        return ", ".join(said)  # 112 has to be quick
    if len(said) < 6:
        return ". ".join(said)
    half = len(said) // 2
    return f"{'. '.join(said[:half])}. {spoken['then']} {'. '.join(said[half:])}"


def _aloud(text, language="English"):
    """Turns helpline numbers inside a sentence into words the voice reads properly."""
    text = re.sub(r"(\d)(?=[^\W\d_])", r"\1 ", text)  # "1930కి" needs a space after the number
    return re.sub(r"\d{3,}(?:[- ]\d{2,})*", lambda found: _slowly(found.group(), language), text)


def _words(text):
    # Split on spaces and punctuation. \w doesn't match Indian vowel signs, so it cut Tamil and
    # Telugu words into single letters, which made different sentences look the same.
    return [word for word in re.split(r"[\s.,!?;:।'\"()…-]+", text.lower()) if word]


def _add(story, said):
    """The caller's story so far, plus what was just passed on.

    The agent is asked for the whole story every time, but sometimes sends only the last bit.
    And while someone is still talking, Sarvam sends the same sentence again as it grows. So a
    line is dropped once most of its words are in the new one, and kept if they aren't.
    """
    new = set(_words(said))
    kept = [line for line in story if sum(w in new for w in _words(line)) < 0.7 * len(_words(line))]
    return [*kept, said]


_MOBILE = re.compile(r"(?<!\d)[6-9](?:[\s,-]*\d){9}(?!\d)")


def _without_number(text, number):
    """The caller's own number is saved next to the complaint, so it doesn't belong inside it."""
    kept = [s for s in ai.sentences(text) if number[-10:] not in re.sub(r"\D", "", s)]
    return " ".join(kept) or text


def next_step(office, language):
    """The one official step to say out loud. The rest is only for callers who ask."""
    if office["helpline"]:
        return f"call {office['department']} on {_slowly(office['helpline'], language)}"
    if office["state_portal"]:
        return f"use {office['state_portal']['name']} or go to {office['department']}"
    return f"go to {office['department']}"


def _where(office, language):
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
    return _aloud(" ".join(part.strip() for part in parts if part.strip()), language)


def _speak(language, numbers=False):
    """The agent slips back into English unless each reply names the language, and now and then
    it turned "नाइन" into "नौ", so each reply shows which one to say."""
    spoken = _spoken(language)
    # Eight and one are the two it slipped on, so they are named along with nine.
    english, own = spoken["digits"].split(), spoken["callers_say"].split()
    say = ", ".join(english[d] for d in (9, 8, 1))
    never = ", ".join(own[d].split("/")[0] for d in (9, 8, 1))
    digits = (
        f"Say numbers word for word as written here ({say}, never {never}). "
        if language != "English"
        else ""
    ) + "Keep every full stop inside a number, each one is a pause. "
    return f"Speak {language}. {digits if numbers else ''}"


def _emergency(language):
    message = _aloud(directory.emergency(language)["message"], language)
    return (
        f"{_speak(language, numbers=True)}Say this at once: \"{message}\" "
        "Don't take a complaint. End the call so they can dial."
    )


def _crisis(language):
    """For someone who may be thinking of ending their life. No complaint until they're okay."""
    message = _aloud(directory.crisis(language)["message"], language)
    danger = _slowly("112", language)
    return (
        f"{_speak(language, numbers=True)}They may be thinking of ending their life. Forget the complaint for now. "
        "Slow down. Say you're really glad they told you, and you're sorry it hurts this much. Then "
        f"this, gently: \"{message}\" Then ask if someone is with them right now. If they may hurt "
        f"themselves right now, ask them to call {danger}. Keep every turn short and kind. No advice, "
        "no lecture, no promises, and nothing about money or complaints unless they bring it up. "
        "If you already gave them the number, don't repeat it, just stay with them."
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
    return result(_tell, call)


# It once told the story from memory and read the caller's OTP out loud, twice. The reminder comes
# last because that is what the agent follows best, and it says what to say instead.
_SECRET = (
    " One more thing, for the whole call: they told you a secret number. Never say its digits, not "
    "even in the story. Just say \"the OTP\"."
)


def _tell(call):
    reply = _next_reply(call)
    notes = store.notes(call.call_id) or {}
    return reply + _SECRET if notes.get("secret") and not notes.get("filed") else reply


def _take_back(notes):
    """They were still talking, so they never heard the last reply. On a real call a question
    counted as asked that way, and the complaint was saved without the shop's name."""
    for what in notes.get("unheard", []):
        if what == "asked":
            notes["asked"].pop()
        else:
            notes[what] = None


def _leave_out(text, other):
    """The text without a second problem, which gets a complaint of its own. The agent passes on
    the whole story every time, so the second one keeps coming back."""
    words = text.split()
    plain = [re.sub(r"[.,!?;:।]", "", word.lower()) for word in words]
    theirs = [re.sub(r"[.,!?;:।]", "", word.lower()) for word in other.split()]
    same = difflib.SequenceMatcher(None, plain, theirs, autojunk=False).get_matching_blocks()
    gone = {n for block in same if block.size >= 3 for n in range(block.a, block.a + block.size)}
    return " ".join(word for n, word in enumerate(words) if n not in gone)


# "Seventeen ninety-nine" was heard as 1017.99 on a real call, read back, agreed to and saved.
_ODD_PRICE = re.compile(r"(?<![\d.,])(\d[\d,]{2,})\.(?!00|50)(\d\d)(?![\d.])")


def _odd_price(text):
    """A price with stray paise, and what was probably meant: ("1017.99", "1799") or None."""
    found = _ODD_PRICE.search(text)
    if not found:
        return None
    rupees = found.group(1).replace(",", "")
    meant = rupees[2:] + found.group(2) if re.fullmatch(r"10[1-9]\d", rupees) else ""
    return found.group(), meant


_OLD_ONE = (
    "They're asking about a complaint they made before. Don't start a new one. If they have the "
    "6-digit complaint number, use check_complaint with it. If they lost it, use check_complaint "
    "with the word lost in place of the number."
)


def _keep(call, notes):
    """Saves the notes, unless a newer piece of the same sentence has taken over."""
    latest = store.notes(call.call_id) or {}
    if not latest.get("filed") and latest.get("arrived", 0) <= notes["arrived"]:
        store.note(call.call_id, notes)


def _next_reply(call):
    _limit(call)
    said = mask(call.said.strip())
    told_secret = said != call.said.strip()
    notes = store.notes(call.call_id) or {"story": [], "asked": [], "draft": None, "warned": False}
    if notes.get("filed") and notes.get("second"):
        notes = {"story": [], "asked": [], "draft": None, "warned": False, "part": 2,
                 "language": notes.get("language"), "at": 0}  # fmt: skip
    elif notes.get("filed"):
        return "This one is already saved. For another problem, kindly ask them to call again."
    if notes.get("second"):
        said = _leave_out(said, notes["second"])
        known = " ".join(_words(" ".join(notes["story"])))
        new = [line for line in ai.sentences(said) if " ".join(_words(line)) not in known]
        theirs = ai.about_the_other(new, notes["story"][0], notes["second"]) if new else []
        if theirs:  # kept for later, so nobody has to say it again
            notes["second"] = " ".join([notes["second"], *theirs])
            said = " ".join(line for line in ai.sentences(said) if line not in theirs)
    if not notes["story"] and len(said) < 8:
        return "Get them talking: ask in a friendly way what happened."
    arrived = time.time()
    if arrived - max(notes.get("at", 0), notes.get("arrived", 0)) < settings.SAME_BREATH_SECONDS:
        _take_back(notes)
    if notes["draft"] and set(_words(said)) <= set(_words(" ".join(notes["story"]))):
        return "Nothing new there. If they said it's right and may be saved, use file_complaint."
    notes["story"] = story = _add(notes["story"], said) if said else notes["story"]
    language = notes["language"] = _language(call, said, notes)
    # Kept before the slow part, because the next piece can arrive while this one is worked on.
    notes.update(arrived=arrived, unheard=[])
    store.note(call.call_id, notes)
    ask_more = not notes["draft"] and len(notes["asked"]) < settings.MAX_QUESTIONS
    try:
        answers = [{"question": "", "answer": line} for line in story[1:]]
        step = intake.assist(story[0], answers, ask_more, notes["asked"])
        if step.get("two") and "second" not in notes and notes.get("part") != 2:
            first, second = ai.split(" ".join(story))
            if first and second:
                notes.update(story=[first], second=second, tell_order=True)
                story = notes["story"]
                step = intake.assist(first, [], ask_more, notes["asked"])
    except ai.Unavailable:
        # A hiccup shouldn't end the call. The story is kept, so nobody has to say it again.
        notes["hiccups"] = notes.get("hiccups", 0) + 1
        _keep(call, notes)
        if notes["hiccups"] > settings.HICCUPS_PER_CALL:
            raise
        return (
            f"{_speak(language)}The notes need a moment, but nothing they said is lost. Don't call "
            "it a technical problem and don't ask them to ring again. Say \"one second, I'm writing "
            "it down\" in their language, then use tell_problem again with the whole story."
        )
    if step["step"] in ("emergency", "crisis"):
        store.forget(call.call_id)
        return _emergency(language) if step["step"] == "emergency" else _crisis(language)

    if step["language"] == ai.SAME_SCRIPT.get(language):
        language = notes["language"] = step["language"]  # Marathi, not Hindi
    if step.get("old") and len(story) == 1:
        store.forget(call.call_id)
        return f"{_speak(language)}{_OLD_ONE}"
    urgent = step["office"]["urgent"] and not notes["warned"]
    before = _speak(language, numbers=urgent)
    if told_secret:
        notes["secret"] = True
        # Someone who was just cheated and is crying doesn't need that lecture in the same breath.
        if not urgent and not notes.get("told_off"):
            notes["told_off"] = True
            notes["unheard"].append("told_off")
            before += (
                "They said a secret number, such as an OTP. First tell them gently, in a few words, "
                "never to share it, even with you. "
            )
    if notes.get("tell_order") and not urgent:
        notes["tell_order"] = None
        before += (
            "They told you two separate problems. In a few words, say you'll write both, and start "
            f"with this one: {step['office']['name']}. Don't talk about the other one yet. "
        )
    elif notes.get("second"):
        before += (
            "This is only the first of their two problems. The other one is kept and comes right "
            "after, so don't tell it back or save it yet. "
        )
    price = _odd_price(" ".join(story))
    if price and not urgent and not notes.get("priced"):
        notes.update(priced=True, at=time.time())
        notes["unheard"].append("priced")
        _keep(call, notes)
        heard, meant = price
        maybe = f" Ask if it was {meant} rupees." if meant else ""
        return (
            f"{before}React in two or three words. The price sounded like {heard}, which is probably "
            f"misheard.{maybe} Otherwise ask them to say the price once more, slowly. One short "
            "question, nothing else. Then use tell_problem with the whole story and only the right price."
        )
    if urgent:
        notes["warned"] = True
        notes["unheard"].append("warned")
    elif step["question"]:
        notes["asked"].append(step["detail"])
        notes["unheard"].append("asked")
    else:
        notes["draft"] = {
            "title": step["title"],
            "complaint": step["complaint"],
            "category": step["office"]["category"],
            "state": step["state"],
            "language": step["language"],
            "urgency": step["urgency"],
        }
        notes["unheard"].append("draft")
    notes["at"] = time.time()
    _keep(call, notes)
    if urgent:
        # One thing at a time: comfort, the number to call, and one easy choice. The rest of the
        # advice waits until they have chosen. All of it at once came to 40 words.
        first, *_ = re.split(r"(?<=[.।])\s+", step["office"]["warning"], maxsplit=1)
        first = _aloud(first, language)
        return (
            f"{before}They may be crying or shaking. Twenty words at most, slow and soft. A few kind "
            "words about what they just said, like a friend holding their hand, and that it isn't "
            f"their fault. Then only this: \"{first}\" Then ask: call now, or shall you write it "
            "down first? Stop there, no other advice in this turn. If they will call now, tell them "
            "to ring their bank right after, and let them go. If you should write it, say you're "
            "right here and use tell_problem again at once. Don't say the number again until the "
            "end, and don't retell their story yet."
        )
    if step["question"]:
        return (
            f"{before}React in two or three words, then ask one thing, short and loose, in your "
            f"own words: \"{step['question']}\" Twelve words at most. If they asked you something, "
            "answer that first. Don't retell the story yet."
        )
    begin, end = _spoken(language)["story"]
    if clean_phone(call.caller):
        then = "use file_complaint. It is saved with the number they are calling from."
    elif _MOBILE.search(" ".join(story)):
        then = (
            "use file_complaint with the mobile number they already gave you. Don't ask for it "
            "again and don't say it yourself. The tool tells you what to say."
        )
    else:
        then = _ASK_NUMBER
    return (
        f"{before}{'React first, in three or four words. ' if len(story) == 1 else ''}"
        "If they asked you something, answer that first. You have what you need. Tell it back the "
        "way a friend sums it up, in one breath, fifteen to twenty words. Only the main facts, who, "
        "what, when and how much. The rest is in the notes, so leave out small details, how they "
        f"feel, any order or bill number and their phone number. Start with \"{begin}\" and finish with \"{end}\" Say "
        "\"you\" for them. Never change an amount, add nothing, and never mix up who did what to "
        f"whom. The facts, in their own voice: \"{step['summary']}\" "
        "Wait for their answer. If something is off, use tell_problem with the corrected story. If "
        f"they're happy, {then}"
    )


def _language(call, said, notes):
    """What to speak next: the script of their words, or what Sarvam hears if that's no help."""
    heard = call.language.strip().split("-")[0].title()
    heard = {"En": "English", "Hi": "Hindi", "Te": "Telugu", "Mr": "Marathi"}.get(heard, heard)
    language = ai.spoken(said)
    if heard == ai.SAME_SCRIPT.get(language, "-"):
        return heard  # Hindi and Marathi look alike, and so do Bengali and Assamese
    if language == "English" and (len(said.split()) < 4 or heard not in ("", "English")):
        # "80000" or "OK" doesn't mean they switched, and Hindi can be written in English letters
        return notes.get("language") or heard or language
    return language


# "What's my reference number?" is best answered by saving, not by explaining why there is none yet.
_WANTS_NUMBER = re.compile(
    r"refer|complaint (no|num)|ticket|रेफ|रिफ|రిఫ|రెఫ|ரெஃப|ரெப|ರೆಫ|റെഫ|રેફ|রেফ|ৰেফ|ਰੈਫ|ਰੇਫ|ରେଫ", re.I
)


def _answer(call, notes):
    """People often ask "but what do I do now?" while the number is being saved. Going on as if
    they hadn't spoken is what makes a helper feel like a machine, and so is answering and reading
    out a number in one breath. So the answer gets a turn of its own."""
    asked = mask(call.asked.strip())
    answered = notes.get("answered", [])
    if "?" not in asked or _WANTS_NUMBER.search(asked) or asked in answered or len(answered) == settings.ANSWERS_PER_CALL:
        return ""
    store.note(call.call_id, {**notes, "answered": [*answered, asked]})
    office = directory.office(notes["draft"]["category"], notes["draft"]["state"])
    return (
        f"{_speak(notes['language'])}Nothing is saved yet, so don't say it is. They asked: "
        f"\"{asked}\" This turn, only answer that, like a friend, in fifteen easy words or so. Use "
        f"only what fits from this: the right place is {office['department']}. "
        f"{_aloud(office['first_step'], notes['language'])} If nothing here answers it, say honestly "
        "that you don't know. Then ask if you should go ahead and save it. When they say yes, use "
        "file_complaint with the number they gave."
    )


def _yes(answer):
    return answer.strip().lower() in {"true", "yes", "1"}


@router.post("/file")
def file(call: Call):
    return result(_file, call)


def _file(call):
    notes = store.notes(call.call_id) or {}
    if notes.get("filed"):
        # Asked again at once means the line stuttered. Later means the caller has the number.
        if time.time() - notes["at"] < settings.SAME_BREATH_SECONDS:
            return notes["filed"]
        if notes.get("may_ring") and _yes(call.call_back):
            store.wants_call_back(call.call_id)
            if notes.get("part") == 2:  # one yes counts for both of their complaints
                store.wants_call_back(f"{call.call_id}:2")
            return f"They want a call, so say you'll ring them. {notes['ending']}"
        return notes["ending"]
    if not notes.get("draft"):
        return "Nothing is ready to save yet. Ask what happened, then use tell_problem."
    number = clean_phone(call.caller) or clean_phone(call.phone)
    if not number and not call.phone.strip():
        number = notes.get("number", "")  # "yes" to the number they just heard
    if not number:
        return (
            f"{_speak(notes['language'])}Nothing is saved yet, so don't say it is. That wasn't a "
            f"full 10-digit number. In a few kind words, {_ASK_NUMBER}"
        )
    answer = _answer(call, notes)
    if answer:
        return answer
    if not clean_phone(call.caller):
        # Saving under a wrong number would lock the caller out, so they hear it once first.
        again = notes.get("number") == number
        stutter = again and time.time() - notes["number_at"] < settings.SAME_BREATH_SECONDS
        if not again or stutter:
            if not again:
                store.note(call.call_id, {**notes, "number": number, "number_at": time.time()})
            return (
                f"{_speak(notes['language'], numbers=True)}Nothing is saved yet and there is no "
                "complaint number yet, so don't say either. This is their own phone number, read it "
                "back so they can check it, copying these words exactly: "
                f"\"{_slowly(number[-10:], notes['language'])}\" and ask, in a word or two, if it's "
                "right. If they want their complaint number, say they'll get it the moment this one is "
                "right. If yes, use file_complaint with it again. If not, get the right one."
                f"{_SECRET if notes.get('secret') else ''}"
            )
    call_back = _yes(call.call_back)
    notes["draft"]["complaint"] = _without_number(notes["draft"]["complaint"], number)
    saved = intake.file(
        **notes["draft"],
        phone=number,
        channel="phone",
        call_back=call_back,
        source_id=f"{call.call_id}:2" if notes.get("part") == 2 else call.call_id,
    )
    office = saved["office"]
    speak = _speak(notes["language"], numbers=True)
    second = notes.get("second")
    may_ring = settings.CALL_BACKS_ON and office["may_ring"] and not call_back and not second
    offer = (
        "Once they have it, ask in a few words if you should ring them when something changes. Then "
        if may_ring
        else "Once they have it, "
    )
    with_answer = ", with call_back true or false," if may_ring else ""
    result = (
        f"{speak}It's saved. One short, happy turn: a word or two that it's done, then their "
        "complaint number (call it that) to write down, copying these words exactly: "
        f"\"{_slowly(saved['reference'], notes['language'])}.\" Then ask if they got it"
        f"{', and to stay on because the other one is next' if second else ''}. Say "
        "nothing else and wait. Say it again only if they want. "
        f"{offer}use file_complaint one more time{with_answer} to learn "
        + (
            "how to go on. Only this first one is saved, so never say both are."
            if second
            else "how to end the call."
        )
    )
    ending = (
        f"{speak}End the call in two short sentences, all in {notes['language']}, twenty words at "
        "most without the number. First: this was only a demo, so for the real thing "
        f"{next_step(office, notes['language'])}. Then bye, with a short good wish in your own words about "
        f"this problem: {notes['draft']['title']}. Say it like a friend's tip, not a notice. Never say everything will be fine. "
        "Don't add "
        "hours, other numbers or advice, and don't ask if there is anything else. Only if they ask "
        f"for more, you may use this: {_where(office, notes['language'])}"
    )
    if second:
        ending = (
            f"{_speak(notes['language'], numbers=True)}Don't end the call. In one short sentence: that "
            f"was only a demo, so for the real thing {next_step(office, notes['language'])}. Then say "
            f"now the other one, and use tell_problem at once with only this: \"{second}\""
        )
    # What they said is no longer needed here.
    done = {"filed": result, "ending": ending, "at": time.time(), "may_ring": may_ring}
    if second:
        done.update(second=second, language=notes["language"])
    if notes.get("part") == 2:
        done["part"] = 2
    store.note(call.call_id, done)
    return result


@router.post("/check")
def check(call: Call):
    return result(_check, call)


def _lost_number(call):
    """Someone who lost the number. Only the phone they ring from can show it is theirs, and a
    family shares phones, so they first have to say what the complaint was about."""
    number = clean_phone(call.caller)
    if not number:
        return "", (
            "Without the complaint number it can't be found, because their phone number is hidden on "
            "this call. Say so kindly, and offer to write it again."
        )
    if not store.allow(f"track:{number}", settings.LOOKUPS_PER_HOUR):
        raise intake.Problem("Too many tries for this number. Please wait an hour.")
    mine = store.latest(number)
    if not mine:
        return "", "No complaint was made from this phone number. Say so kindly, and offer to write one now."
    said = mask(call.reference.strip())
    if len(_words(said)) < 2:
        return "", (
            "It can be found from the phone they're calling from. Don't say what it's about or how "
            "many there are. Ask them in a few words what they had complained about, then use "
            "check_complaint with their exact words in place of the number."
        )
    for reference in mine:
        found = store.find(reference, number)
        if ai.same_complaint(said, found["title"], found["complaint"]):
            return reference, ""
    return "", (
        "That doesn't match a complaint from this phone. Say so kindly without any hint of what is "
        "there, and offer to write a new one."
    )


def _check(call):
    reference, lost = call.reference, False
    if len(re.findall(r"\d", reference)) != 6:
        reference, problem = _lost_number(call)
        if problem:
            return problem
        lost = True
    found = intake.track(reference, clean_phone(call.caller) or call.phone)
    latest = found["updates"][-1]
    note = f" The latest note says: {latest['note']}" if latest["note"] else ""
    day = datetime.fromisoformat(found["filed_at"]).strftime("%d %B").lstrip("0")
    return (
        "Tell them in their language, like a friend who just looked it up: their complaint about "
        f"\"{found['title']}\" was saved on {day}. Its status is: {found['status']}.{note}"
    ) + (
        " Then give them the complaint number to write down, copying these words exactly: "
        f"\"{_slowly(reference, ai.exactly(call.reference))}.\""
        if lost
        else ""
    )


@router.post("/where")
def where(call: Call):
    return result(_place, call)


def _place(call):
    _limit(call)
    notes = store.notes(call.call_id) or {}
    said = mask(call.said.strip())
    if len(said) < 4:
        return "Ask what their problem is about."
    found = ai.sort("\n".join([*notes.get("story", []), said]))
    if found["emergency"] or found["crisis"]:
        return (_emergency if found["emergency"] else _crisis)(ai.spoken(said))
    office = directory.office(found["category"], call.state)
    language = ai.spoken(said)
    return (
        f"{_speak(language)}In one easy sentence, tell them they can {next_step(office, language)}. "
        "Then offer to write the complaint with them right now. "
        f"Only if they ask for more, you may use this: {_where(office, language)}"
    )
