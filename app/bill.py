"""A photo of a bill, read by Sarvam's Document AI, so nobody has to type its small print.

A misheard price or order number makes a complaint useless, and the bill has both in print.
The photo isn't kept here. Sarvam keeps documents for 45 days, which the page says.
"""

import json
import logging
import time

from . import ai, settings
from .privacy import mask

log = logging.getLogger(__name__)

# What to look for, and how the person would say it. As a list of labels ("shop: SoundBazaar"),
# Prism missed the shop in Telugu, Tamil and Hindi and asked for it again. As sentences it didn't.
_FIELDS = {
    "shop": ("Name of the shop, company or office that gave this bill, as printed", "My bill is from {}."),
    "item": ("What was bought or billed, in a few words", "It is for {}."),
    "date": ("Date of the bill or order, as printed", "It is dated {}."),
    "amount": ("Total amount paid or due, as printed, with the currency", "The amount on it is {}."),
    "order_number": ("Order number or order ID", "My order number is {}."),
    "bill_number": ("Bill, invoice or receipt number", "My bill number is {}."),
}
_SCHEMA = json.dumps(
    {
        "type": "object",
        "properties": {
            name: {"type": "string", "description": about} for name, (about, _) in _FIELDS.items()
        },
    }
)
_DONE = {"completed", "partially_completed"}
_OVER = {*_DONE, "failed", "rejected"}


class Unreadable(Exception):
    """The file isn't a photo, or no bill could be read in it."""


def _kind(photo):
    if photo.startswith(b"\xff\xd8\xff"):
        return "bill.jpg", "image/jpeg"
    if photo.startswith(b"\x89PNG\r\n\x1a\n"):
        return "bill.png", "image/png"
    raise Unreadable("not a photo")


def read(photo):
    """What the bill says, such as "My bill is from SoundBazaar. The amount on it is Rs. 1,799.00."."""
    name, kind = _kind(photo)
    sarvam = ai._sarvam()
    try:
        job = sarvam.doc_ai.extract(
            file=[(name, photo, kind)], schema=_SCHEMA, output_format="json", auto_orient=True
        ).job_id
        give_up = time.monotonic() + settings.BILL_SECONDS
        while (status := sarvam.doc_ai.get_status(job_id=job).status) not in _OVER:
            if time.monotonic() > give_up:
                raise ai.Unavailable("Document AI took too long")
            time.sleep(1)
        found = sarvam.doc_ai.get_results(job_id=job).result if status in _DONE else {}
    except ai.Unavailable:
        raise
    except Exception as error:
        log.error("Reading a bill failed: %s", type(error).__name__)
        raise ai.Unavailable("Document AI failed") from error
    # Only our own fields, kept short, so a printed page can't slip in anything else.
    values = {name: " ".join(str((found or {}).get(name) or "").split())[:120] for name in _FIELDS}
    text = " ".join(
        said.format(values[name].rstrip(".")) for name, (_, said) in _FIELDS.items() if values[name]
    )
    if not text:
        raise Unreadable("nothing on it")
    return mask(text)
