"""The complaint as a letter to print, sign and post. Many offices only take one on paper."""

import re
from datetime import datetime, timedelta, timezone

from fpdf import FPDF

from . import directory

INDIA = timezone(timedelta(hours=5, minutes=30))
# The PDF's own fonts have no rupee sign or curly quotes. Bundling a font would add megabytes.
_PLAIN = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...", "\u00a0": " "})  # fmt: skip


class CannotPrint(Exception):
    """The letter has letters this PDF can't show, such as a name typed in Telugu."""


def _printable(text):
    text = re.sub(r"₹\s*", "Rs. ", text.translate(_PLAIN))
    try:
        text.encode("latin-1")
    except UnicodeEncodeError as error:
        raise CannotPrint("letters outside the font") from error
    return text


def pdf(title, complaint, category, state=""):
    """One page or more, as bytes. Name, address and signature stay blank to fill in by hand, so
    nobody has to give them to us."""
    office = directory.office(category, state)
    page = FPDF(format="A4")
    page.set_margins(25, 22, 25)
    page.set_auto_page_break(True, 22)
    page.set_title(_printable(title))
    page.add_page()

    def line(text, gap=0, bold=False):
        page.set_font("Times", "B" if bold else "", 12)
        page.multi_cell(0, 6.5, _printable(text), new_x="LMARGIN", new_y="NEXT")
        page.ln(gap)

    line("From: ______________________________________")
    line("Address: ___________________________________")
    line("Phone: _____________________________________", 5)
    line(f"Date: {datetime.now(INDIA):%d %B %Y}".replace("Date: 0", "Date: "), 5)
    line("To")
    line("The Officer in Charge")
    line(office["department"], 5)
    line(f"Subject: {title}", 4, bold=True)
    line("Sir or Madam,", 3)
    for paragraph in filter(str.strip, complaint.splitlines()):
        line(paragraph.strip(), 3)
    line("I request you to look into this and reply to me in writing.", 6)
    line("Yours faithfully,", 14)
    line("Signature: __________________________________")
    line("Name: _____________________________________", 6)
    line("Papers attached (copies, keep the originals): ______________________")
    return bytes(page.output())
