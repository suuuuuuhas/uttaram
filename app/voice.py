"""Voice notes: what someone said in one, and saying something back. Sarvam does both."""

import base64
import logging
import re
import struct
from concurrent.futures import ThreadPoolExecutor

from . import ai, settings
from .privacy import mask

log = logging.getLogger(__name__)

# Sarvam refuses anything over 30 seconds, and people tell long stories.
_PIECE_SECONDS = 28
_RATE = 48_000  # Ogg Opus always counts time in this, whatever the recording used
_SPEAKER = "aparna_en_companion"  # the phone agent's voice. It speaks all eleven languages
CODES = {
    "English": "en-IN", "Hindi": "hi-IN", "Telugu": "te-IN", "Tamil": "ta-IN", "Kannada": "kn-IN",
    "Malayalam": "ml-IN", "Marathi": "mr-IN", "Gujarati": "gu-IN", "Bengali": "bn-IN",
    "Punjabi": "pa-IN", "Odia": "od-IN",
}  # fmt: skip
# Heard and read, but Bulbul has no voice for it yet
NAMES = {code: name for name, code in CODES.items()} | {"as-IN": "Assamese"}


class Unclear(Exception):
    """The note is too long, empty or in a format that can't be read."""


def _pages(note):
    """An Ogg file is a row of pages, about a second each, that say how long they are."""
    at = 0
    while at < len(note):
        if note[at : at + 4] != b"OggS" or at + 27 > len(note):
            raise Unclear("not an Ogg file")
        parts = note[at + 26]
        size = 27 + parts + sum(note[at + 27 : at + 27 + parts])
        if at + size > len(note):
            raise Unclear("the end is missing")
        yield note[at : at + size]
        at += size


def _pieces(note):
    """Cuts a long note into files Sarvam accepts, without decoding the sound.

    Each piece is the two opening pages, which describe the sound, and then up to 28 seconds. A
    quiet second takes the fewest bytes, so the cut goes after the smallest page near the end and
    is less likely to split a word. Sarvam doesn't mind that a piece's clock starts late
    (checked 26 Dec 2026).
    """
    if not note.startswith(b"OggS"):
        return [note]  # a forwarded recording. Sarvam reads mp3, m4a and amr too
    opening, pages = [], []
    for page in _pages(note):
        (opening if len(opening) < 2 else pages).append(page)
    ends = [struct.unpack("<q", page[6:14])[0] / _RATE for page in pages]
    if not pages or ends[-1] > settings.VOICE_SECONDS:
        raise Unclear("empty or too long")
    pieces, first, start = [], 0, 0.0
    while first < len(pages):
        fits = [i for i in range(first, len(pages)) if ends[i] - start <= _PIECE_SECONDS] or [first]
        last = fits[-1]
        if last < len(pages) - 1:
            late = [i for i in fits if ends[i] - start > _PIECE_SECONDS - 9] or [last]
            last = min(late, key=lambda i: len(pages[i]))
        pieces.append(b"".join(opening + pages[first : last + 1]))
        first, start = last + 1, ends[last]
    return pieces


def _surest(digits, words):
    """The version in digits, unless a number in it is wrong.

    Saaras often wrote the Tamil for 900 as 9000, but its word-for-word mode never did. So Prism
    looks for each number in the spoken words. Asked one by one it caught 25 of 26 wrong amounts in
    ten languages, with one false alarm in 28 (26 Dec 2026). Asked about all at once it missed half.
    A false alarm only means that the words are used.
    """
    # Long numbers without commas are phone or complaint numbers, said digit by digit.
    found = [n for n in re.findall(r"\d[\d,]*\d", digits) if "," in n or len(n) < 6]
    if not found or mask(digits) != digits:
        return digits  # an OTP said in words couldn't be hidden, so those stay in digits
    questions = {
        f"number{i}": ai._yes_no(
            f"Does this speech say the number {number}?",
            f"its words say exactly {number}",
            "its words say a different number, even one with the same first digit, such as nine "
            "hundred when asked about 9000",
        )
        for i, number in enumerate(dict.fromkeys(found))
    }
    try:
        answers = (
            ai._sarvam()
            .decisions.create(model=ai.SORTER_MODEL, state=words, questions=questions)
            .answers
        )
        return digits if all(answers[key].noul >= 0.5 for key in questions) else words
    except Exception as error:
        log.warning("Prism couldn't check the numbers: %s", type(error).__name__)
        return digits


def heard(note, kind="audio/ogg"):
    """The words in a voice note and the language Sarvam heard. The recording isn't kept."""

    def listen(job):
        # "codemix" keeps English words in English letters, the way people type them.
        piece, mode = job
        return ai._sarvam().speech_to_text.transcribe(
            file=("note", piece, kind.split(";")[0]),
            model="saaras:v4",
            mode=mode,
            language_code="unknown",
        )

    pieces = _pieces(note)
    with ThreadPoolExecutor(6) as pool:
        jobs = [(piece, mode) for mode in ("codemix", "verbatim") for piece in pieces]
        replies = list(pool.map(listen, jobs))
    digits, words = (
        " ".join(reply.transcript.strip() for reply in half).strip()
        for half in (replies[: len(pieces)], replies[len(pieces) :])
    )
    if not digits:
        raise Unclear("no words in it")
    return _surest(digits, words), NAMES.get(replies[0].language_code, "")


def say(text, language, kind="opus"):
    """A voice note, or None if there is no voice for the language. WhatsApp wants opus. Older
    iPhones can't play that in a browser, so the website asks for mp3."""
    if language not in CODES or not text.strip():
        return None
    reply = ai._sarvam().text_to_speech.convert(
        text=text[:2500],
        language_code=CODES[language],
        speaker=_SPEAKER,
        model="bulbul:v4-flash",
        output_audio_codec=kind,
        speech_sample_rate=24_000,
        pace=0.9,  # as slow as on the phone, so numbers can be written down
    )
    return base64.b64decode(reply.audios[0])
