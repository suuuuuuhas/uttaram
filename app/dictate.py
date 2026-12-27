"""Speaking instead of typing on the website. Sarvam's Dictate writes what the person meant.

It drops "um", keeps only the corrected version of "five days, no, six days", and wrote
"seventeen ninety nine" as 1799 when the phone line heard 1017.99 (27 Dec 2026).
"""

import logging

from sarvamai.core.api_error import ApiError

from . import ai
from .privacy import mask

log = logging.getLogger(__name__)


class Unclear(Exception):
    """There were no words in the recording, or it couldn't be opened."""


def heard(sound, kind):
    """The finished text of up to 30 seconds of speech, in the language it was said in."""
    try:
        # "codemix" keeps English words in English letters, the way people type them.
        reply = ai._sarvam().dictate.transcribe(file=("said", sound, kind), mode="codemix")
    except ApiError as error:
        if error.status_code == 400:
            raise Unclear("not a recording, or too long") from error
        log.error("Dictate failed: %s", error.status_code)
        raise ai.Unavailable("Dictate failed") from error
    except ai.Unavailable:
        raise
    except Exception as error:
        log.error("Dictate failed: %s", type(error).__name__)
        raise ai.Unavailable("Dictate failed") from error
    text = " ".join(reply.text.split())
    if not text:
        raise Unclear("no words in it")
    return mask(text)
