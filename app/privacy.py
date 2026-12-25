"""Hides numbers nobody should share in a complaint: Aadhaar, cards, accounts, OTPs and PINs."""

import re

HIDDEN = "[hidden]"

# Words are matched in English, Hindi and Telugu, because people mix all three.
_SECRET = r"(?<![a-z])(?:otp|o\.t\.p|m?pin|cvv|password|passcode|ओटीपी|पिन|पासवर्ड|ఓటీపీ|పిన్|పాస్‌?వర్డ్)"
_ACCOUNT = r"(?<![a-z])(?:a/c|acct|account|uan|खाता|खाते|अकाउंट|ఖాతా|అకౌంట్)"
_REFERENCE = r"(?:utr|rrn|txn|transaction|reference|ref|order|ticket|tracking|लेनदेन|ट्रांजैक्शन|లావాదేవీ|ట్రాన్సాక్షన్)"
# Only joining words may sit between the label and the number. Otherwise
# "I shared the OTP and lost 25000 rupees" would lose its amount.
_JOIN = r"(?:[\s:=.,#-]|is|was|no|number|num|नंबर|है|था|నంబర్|నెంబర్){0,8}"

_AFTER_SECRET = re.compile(f"({_SECRET}{_JOIN})" + r"(\d{3,8})(?!\d)", re.I)
_AFTER_ACCOUNT = re.compile(f"({_ACCOUNT}{_JOIN})" + r"(\d(?:[ -]?\d){7,17})(?!\d)", re.I)
_LONG_NUMBER = re.compile(r"(?<!\d)\d(?:[ -]?\d){11,18}(?!\d)")


def _digits(text):
    return "".join(str(int(c)) for c in text if c.isdigit())


def _luhn(number):
    """The check digit rule every bank card follows."""
    total = 0
    for i, c in enumerate(reversed(number)):
        n = int(c)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def mask(text):
    text = _AFTER_SECRET.sub(lambda m: m.group(1) + HIDDEN, text)
    text = _AFTER_ACCOUNT.sub(lambda m: m.group(1) + HIDDEN, text)

    def long_number(match):
        before = text[max(0, match.start() - 30) : match.start()]
        number = _digits(match.group(0))
        # A payment reference is also 12 digits, and the bank needs it. Keep it if it's named.
        if re.search(_REFERENCE, before, re.I):
            return match.group(0)
        if len(number) == 12 and number[:2] == "91" and number[2] in "6789":
            return match.group(0)  # a phone number written with 91
        if len(number) == 12 or (len(number) >= 13 and _luhn(number)):
            return HIDDEN
        return match.group(0)

    return _LONG_NUMBER.sub(long_number, text)


_TIMES = {"double": 2, "डबल": 2, "డబుల్": 2, "triple": 3, "ट्रिपल": 3, "ట్రిపుల్": 3, "ట్రిపల్": 3}
_DIGIT_WORDS = {
    word: str(digit)
    for digit, words in enumerate([
        "zero oh शून्य ज़ीरो जीरो సున్నా జీరో", "one एक वन ఒకటి వన్", "two दो टू రెండు టూ",
        "three तीन థ్రీ మూడు", "four चार ఫోర్ నాలుగు", "five पांच पाँच ఐదు ఫైవ్",
        "six छह छः छे ఆరు సిక్స్", "seven सात ఏడు సెవెన్", "eight आठ ఎనిమిది ఎయిట్",
        "nine नौ తొమ్మిది నైన్",
    ])
    for word in words.split()
}  # fmt: skip


def _dictated(text):
    """The digits in a number said aloud, such as "9 triple 0, 0 1 2 3 double 4".

    The phone agent got "9 triple 0" wrong when it worked this out itself (25 Dec 2026).
    """
    number, times = "", 1
    for part in re.split(r"[\s,.+()/-]+", text.lower()):
        if part in _TIMES:
            times = _TIMES[part]
            continue
        digits = _DIGIT_WORDS.get(part) or _digits(part)
        if digits:
            number += digits[0] * (times - 1) + digits
            times = 1
    return number


def phone(text):
    """Returns an Indian mobile number as +91XXXXXXXXXX, or an empty string."""
    number = _dictated(text or "")
    if len(number) == 12 and number.startswith("91"):
        number = number[2:]
    elif len(number) == 11 and number.startswith("0"):
        number = number[1:]
    return "+91" + number if len(number) == 10 and number[0] in "6789" else ""
