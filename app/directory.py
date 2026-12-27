"""Reads directory.yaml: which office handles what. The AI never supplies these details."""

import re
from functools import lru_cache
from pathlib import Path

import yaml


@lru_cache
def load():
    return yaml.safe_load(Path(__file__).with_name("directory.yaml").read_text(encoding="utf-8"))


def categories():
    return load()["categories"]


def _in(language, messages):
    return messages.get(language, messages["English"])


def emergency(language="English"):
    found = load()["emergency"]
    return {"number": found["number"], "message": _in(language, found["message"])}


def crisis(language="English"):
    found = load()["crisis"]
    return {"number": found["number"], "message": _in(language, found["message"])}


def scam(language="English"):
    found = load()["scam"]
    return {"number": found["number"], "message": _in(language, found["message"])}


def may_ring(category):
    return not categories()[category].get("never_ring")


def full_names(text):
    """Writes out a short name the first time: "SBI" becomes "State Bank of India (SBI)"."""
    for short, full in load()["full_names"].items():
        if full.lower() not in text.lower():
            text = re.sub(rf"(?<![\w.&-]){short}(?![\w&-])", lambda _: f"{full} ({short})", text, count=1)
    return text


def office(category, state="", language="English"):
    """Everything a person needs to complain officially about this kind of problem."""
    entry = categories()[category]
    local = load()["states"].get(state) if entry.get("local") else None
    # Some numbers were only confirmed for one state, so nobody else is told to call them.
    has_helpline = state in entry.get("helpline_only_in", [state])
    return {
        "category": category,
        "name": entry["name"],
        "department": entry["department"],
        "helpline": entry.get("helpline", "") if has_helpline else "",
        "helpline_note": entry.get("helpline_note", "") if has_helpline else "",
        "link": entry.get("link_in", {}).get(state, entry["link"]),
        "first_step": entry["first_step"],
        "may_ring": may_ring(category),
        "urgent": entry.get("urgent", ""),  # the number to call before anything else
        "warning": _in(language, entry["warning"]) if entry.get("urgent") else "",
        "state_portal": {
            "name": local["portal"],
            "link": local["link"],
            "helpline": local.get("helpline", ""),
            "note": local.get("note", ""),
        }
        if local
        else None,
    }
