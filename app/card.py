"""The report card: a saved complaint in a few big words, in the person's own language.

It's shown when a talk in the browser ends and when a typed complaint is saved, and can be read
aloud for people who don't read.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from . import ai, directory, store, voice
from .calls import _aloud, _slowly

log = logging.getLogger(__name__)
WORDS = yaml.safe_load(Path(__file__).with_name("words.yaml").read_text(encoding="utf-8"))
CODES = {**voice.CODES, "Assamese": "as-IN"}


def _own(text, language):
    """In the person's language. English stays if Sarvam can't translate it just now."""
    if language == "English" or language not in CODES:
        return text
    try:
        said = (
            ai._sarvam()
            .text.translate(
                input=text[:500],
                source_language_code="en-IN",
                target_language_code=CODES[language],
                model="sarvam-translate:v1",
            )
            .translated_text
        )
        return said.strip() or text
    except Exception as error:
        log.warning("Couldn't translate a card: %s", type(error).__name__)
        return text


def make(saved):
    language = saved["language"] if saved["language"] in WORDS else "English"
    words = WORDS[language]
    office = directory.office(saved["category"], saved["state"])
    portal = office["state_portal"] or {}
    phone = office["helpline"] or portal.get("helpline", "")
    with ThreadPoolExecutor(3) as pool:
        problem, place, step = pool.map(
            lambda text: _own(text, language), [saved["title"], office["department"], office["first_step"]]
        )
    aloud = [
        words["aloud"].format(
            number=_slowly(saved["reference"], language), problem=problem.rstrip(".। "), office=place.rstrip(".। ")
        )
    ]
    if phone:
        aloud.append(words["aloud_call"].format(phone=_slowly(phone, language)))
    aloud += [_aloud(step, language), words["aloud_end"]]
    return {
        "reference": saved["reference"],
        "language": language,
        "problem": problem,
        "office": place,
        "step": step,
        # The English name too, for showing to someone at a counter.
        "office_english": office["department"] if place != office["department"] else "",
        "portal": portal.get("name", ""),
        "phone": phone,
        "phone_note": office["helpline_note"] if office["helpline"] else "",
        "link": portal.get("link") or office["link"],
        "title": saved["title"],
        "complaint": saved["complaint"],
        "category": saved["category"],
        "state": saved["state"],
        "aloud": " ".join(aloud),
        "can_read_aloud": language in voice.CODES,
    }


def after_call(call_id):
    """The cards of a talk that just ended. Usually one, two if they had two problems."""
    return [make(saved) for saved in store.saved_in(call_id)]
