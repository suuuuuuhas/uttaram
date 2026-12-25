"""Numbers said aloud: what the agent says, and what callers say back."""

import re
import unicodedata
from pathlib import Path

import yaml

SPOKEN = yaml.safe_load(Path(__file__).with_name("spoken.yaml").read_text(encoding="utf-8"))
_TIMES = {2: "double डबल డబుల్ டபுள் ಡಬಲ್ ഡബിൾ ડબલ ডাবল ਡਬਲ ଡବଲ", 3: (
    "triple ट्रिपल ట్రిపుల్ ట్రిపల్ ட்ரிபிள் ಟ್ರಿಪಲ್ ട്രിപ്പിൾ ટ્રિપલ ট্রিপল ਟ੍ਰਿਪਲ ଟ୍ରିପଲ"
)}  # fmt: skip


def _same(text):
    """Some letters, such as ज़, can be stored in two ways. This makes them match."""
    return unicodedata.normalize("NFC", text.lower())


TIMES = {_same(word): times for times, words in _TIMES.items() for word in words.split()}
DIGITS = {
    _same(word): str(digit)
    for language in SPOKEN.values()
    for words in (language["digits"], language["callers_say"])
    for digit, spellings in enumerate(words.split())
    for word in spellings.split("/")
}


def dictated(text):
    """The digits in a number said aloud, such as "9 triple 0, 0 1 2 3 double 4".

    The phone agent got "9 triple 0" wrong when it worked this out itself (25 Dec 2026).
    """
    number, times = "", 1
    for part in re.split(r"[\s,.।+()/—-]+", _same(text)):
        if part in TIMES:
            times = TIMES[part]
            continue
        digits = DIGITS.get(part) or "".join(str(int(c)) for c in part if c.isdigit())
        if digits:
            number += digits[0] * (times - 1) + digits
            times = 1
    return number
