"""Hides numbers nobody should share in a complaint: Aadhaar, cards, accounts, OTPs and PINs."""

import re

from .spoken import dictated

HIDDEN = "[hidden]"

# Words are matched in English, Hindi and Telugu, because people mix all three.
_SECRET = r"(?<![a-z])(?:otp|o\.t\.p|m?pin|cvv|password|passcode|ओटीपी|पिन|पासवर्ड|ఓటీపీ|పిన్|పాస్‌?వర్డ్)"
_ACCOUNT = r"(?<![a-z])(?:a/c|acct|account|uan|खाता|खाते|अकाउंट|ఖాతా|అకౌంట్)"
_REFERENCE = r"(?:utr|rrn|txn|transaction|reference|ref|order|ticket|tracking|लेनदेन|ट्रांजैक्शन|లావాదేవీ|ట్రాన్సాక్షన్)"
_NAMED = _REFERENCE + r"|complaint|bill|शिकायत|ऑर्डर|ఆర్డర్"
# Only joining words may sit between the label and the number. Otherwise
# "I shared the OTP and lost 25000 rupees" would lose its amount.
_JOIN = r"(?:[\s:=.,#-]|is|was|no|number|num|नंबर|है|था|నంబర్|నెంబర్){0,8}"

_AFTER_SECRET = re.compile(f"({_SECRET}{_JOIN})" + r"(\d{3,8})(?!\d)", re.I)
# People also say "the OTP that came on my phone was 482913". Round numbers and rupees are amounts,
# and an order or complaint number has to stay.
_LATER_OTP = re.compile(
    r"((?<![a-z])(?:otp|o\.t\.p|ओटीपी|ఓటీపీ)(?![a-z])[^\d.!?।\n₹]{1,45}?)"
    r"(?<![\d,₹])(?!\d*00(?!\d))(\d{4,8})(?![\d,])(?!\s*(?:rs|rupee|रु|రూ|lakh|लाख|లక్ష|/-))",
    re.I,
)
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
    text = _LATER_OTP.sub(
        lambda m: m.group(0) if re.search(_NAMED, m.group(1), re.I) else m.group(1) + HIDDEN, text
    )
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


def phone(text):
    """Returns an Indian mobile number as +91XXXXXXXXXX, or an empty string."""
    number = dictated(text or "")
    if len(number) == 12 and number.startswith("91"):
        number = number[2:]
    elif len(number) == 11 and number.startswith("0"):
        number = number[1:]
    return "+91" + number if len(number) == 10 and number[0] in "6789" else ""
