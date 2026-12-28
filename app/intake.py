"""The one path every complaint takes, whether it came by phone, website or WhatsApp."""

from . import ai, directory, settings, store
from .privacy import mask, phone as clean_phone


class Problem(Exception):
    """Something the person can fix. The message is shown to them."""


def assist(problem, answers=(), ask_more=None, tried=()):
    """Decides the next step from what was said: emergency, crisis, question or review."""
    problem = mask(problem.strip())[: settings.MAX_TEXT]
    if len(problem) < 8:
        raise Problem("Please say a little more about what happened.")
    answers = [
        {"question": a["question"][:500], "answer": mask(a["answer"].strip())[:1000]}
        for a in answers[-settings.MAX_TURNS :]
    ]
    everything = "\n".join([problem, *(a["answer"] for a in answers)])

    sorted_ = ai.sort(everything)
    if sorted_["emergency"]:
        return {"step": "emergency", **directory.emergency(ai.exactly(problem))}
    if sorted_["crisis"]:
        return {"step": "crisis", **directory.crisis(ai.exactly(problem))}

    may_ask = len(answers) < settings.MAX_QUESTIONS if ask_more is None else ask_more
    draft = ai.write(problem, answers, sorted_["category"], may_ask, tried)
    return {
        "step": "question" if draft["question"] else "review",
        "question": draft["question"],
        "detail": draft["detail"],
        "office": directory.office(sorted_["category"], draft["state"], ai.exactly(problem)),
        "urgency": sorted_["urgency"],
        "two": sorted_.get("two", False),
        "old": sorted_.get("old", False),
        "title": mask(draft["title"]),
        "complaint": directory.full_names(mask(draft["complaint"])),
        "summary": mask(draft["summary"]),
        "state": draft["state"],
        "language": draft["language"],
    }


def file(
    *, title, complaint, category, phone, channel, state="", language="English",
    urgency="normal", call_back=False, source_id=None,
):  # fmt: skip
    """Saves a complaint the person has agreed to, and says where to send it officially."""
    if category not in directory.categories():
        raise Problem("Please choose what the problem is about.")
    number = clean_phone(phone)
    if not number:
        raise Problem("Please enter a 10-digit Indian mobile number.")
    complaint = mask(complaint.strip())[: settings.MAX_TEXT]
    if len(complaint) < 8:
        raise Problem("The complaint is empty. Please write what happened.")
    saved = store.save(
        phone=number,
        language=language[:20],
        channel=channel,
        category=category,
        state=state[:40],
        urgency=urgency if urgency in ai.URGENCY else "normal",
        title=mask(title.strip())[:140] or directory.categories()[category]["name"],
        complaint=complaint,
        call_back=call_back and directory.may_ring(category),
        source_id=source_id,
    )
    return {
        "reference": saved["reference"],
        "status": saved["status"],
        "office": directory.office(saved["category"], saved["state"]),
        "saved": saved,
    }


def track(reference, phone):
    """Finds a complaint by its reference and the phone number it was filed with."""
    digits = "".join(str(int(c)) for c in reference if c.isdigit())
    number = clean_phone(phone)
    if len(digits) != 6 or not number:
        raise Problem("Please enter the 6-digit reference and the 10-digit mobile number.")
    if not store.allow(f"track:{number}", settings.LOOKUPS_PER_HOUR):
        raise Problem("Too many tries for this number. Please wait an hour.")
    found = store.find(digits, number)
    if not found:
        raise Problem("No complaint matches that reference and mobile number.")
    return {
        "reference": found["reference"],
        "title": found["title"],
        "complaint": found["complaint"],
        "status": found["status"],
        "filed_at": found["created_at"],
        "updates": found["updates"],
        "office": directory.office(found["category"], found["state"]),
    }
