import json
from types import SimpleNamespace as Obj

import httpx
import pytest

from app import ai, directory, settings

GOOD = {
    "title_in_english": "No water",
    "complaint_in_english": "There is no water in Reddy Colony.",
    "summary_for_person": "మీకు నీళ్లు రావడం లేదు.",
    "state": "Telangana",
    "language": "Telugu",
}


class FakeSarvam:
    """Hands out prepared replies. An exception in the list is raised instead."""

    def __init__(self, drafts=(), questions=(), decisions=()):
        self.drafts, self.questions, self.answers = list(drafts), list(questions), list(decisions)
        self.sent = []
        self.chat = Obj(completions_v2=self._chat)
        self.decisions = Obj(create=self._decide)

    def _next(self, replies):
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def _chat(self, messages, response_format=None, **_):
        name = response_format["json_schema"]["name"] if response_format else "question"
        self.sent.append((name, json.dumps(messages, ensure_ascii=False)))
        reply = self._next(self.questions if name == "question" else self.drafts)
        content = reply if name == "question" else json.dumps(reply, ensure_ascii=False)
        return Obj(choices=[Obj(message=Obj(content=content))])

    def _decide(self, questions, **_):
        if not self.answers:
            return Obj(answers={key: Obj(noul=0.0) for key in questions})
        return Obj(answers=self._next(self.answers))


def use(monkeypatch, sarvam):
    monkeypatch.setattr(ai, "_sarvam", lambda: sarvam)
    return sarvam


def test_writer_never_sees_what_the_office_wants(monkeypatch):
    sarvam = use(monkeypatch, FakeSarvam([GOOD], ["ఏ ఊరు?"]))
    draft = ai.write("నీళ్లు లేవు", [], "water", may_ask=True)
    assert draft["question"] == "ఏ ఊరు?"
    wanted = directory.categories()["water"]["ask"][0]
    sent = dict(sarvam.sent)
    assert wanted in sent["question"]
    assert wanted not in sent["complaint"]


def test_skips_details_already_told_or_already_asked(monkeypatch):
    details = directory.categories()["water"]["ask"]
    found = {f"{what}{i}": Obj(noul=0.0) for i in range(len(details)) for what in ["told", "asked"]}
    found["told0"] = Obj(noul=0.9)
    found["asked1"] = Obj(noul=0.9)
    faithful = {f"check{i}": Obj(noul=0.0) for i in range(len(ai._CHECKS))}

    class Sorted(FakeSarvam):
        def _decide(self, questions, **_):
            return Obj(answers=faithful if "check0" in questions else found)

    sarvam = use(monkeypatch, Sorted([GOOD], ["ఎప్పటి నుంచి?"]))
    ai.write("నీళ్లు లేవు", [{"question": "?", "answer": "తెలియదు"}], "water", may_ask=True)
    assert f"Missing detail: {details[2]}" in dict(sarvam.sent)["question"]


def test_the_town_is_asked_for_twice_but_nothing_else_is(monkeypatch):
    town, second = directory.categories()["water"]["ask"][:2]
    seen = []
    monkeypatch.setattr(ai, "_sarvam", lambda: FakeSarvam([GOOD], ["ఏ ఊరు?"]))
    for tried in [[], [town], [town, town], [town, town, second]]:
        seen.append(ai.write("నీళ్లు లేవు", [], "water", True, tried)["detail"])
    assert seen[:3] == [town, town, second] and seen[3] not in (town, second)


@pytest.mark.parametrize(
    "words",
    [
        "I don't know", "I don’t know.", "पता नहीं", "తెలియదు", "pata nahi", "எனக்குத் தெரியாது.", "ಗೊತ್ತಿಲ್ಲ",
        "എനിക്കറിയില്ല", "मला माहीत नाही", "ખબર નથી", "জানি না।", "ਪਤਾ ਨਹੀਂ", "ମୁଁ ଜାଣିନି", "মই নাজানো",
    ],
)  # fmt: skip
def test_unanswered_questions_never_reach_the_writer(monkeypatch, words):
    sarvam = use(monkeypatch, FakeSarvam([GOOD]))
    answers = [{"question": "Which town?", "answer": "Warangal"}, {"question": "Which coach?", "answer": words}]
    ai.write("నీళ్లు లేవు", answers, "water", may_ask=False)
    sent = dict(sarvam.sent)["complaint"]
    assert "Warangal" in sent
    assert "Which coach?" not in sent


def test_asks_nothing_when_out_of_questions(monkeypatch):
    sarvam = use(monkeypatch, FakeSarvam([GOOD]))
    assert ai.write("నీళ్లు లేవు", [], "water", may_ask=False)["question"] == ""
    assert [name for name, _ in sarvam.sent] == ["complaint"]


def test_never_repeats_a_question(monkeypatch):
    use(monkeypatch, FakeSarvam([GOOD], ["ఏ ఊరు?"]))
    answers = [{"question": "ఏ ఊరు?", "answer": "తెలియదు"}]
    assert ai.write("నీళ్లు లేవు", answers, "water", may_ask=True)["question"] == ""


@pytest.mark.parametrize(
    "bad",
    [
        {**GOOD, "complaint_in_english": ""},
        {**GOOD, "complaint_in_english": "మా వీధిలో నీళ్లు రావడం లేదు"},
        {"title_in_english": "No water"},
        TimeoutError(),
    ],
)
def test_tries_again_after_a_bad_reply(monkeypatch, bad):
    use(monkeypatch, FakeSarvam([bad, GOOD]))
    draft = ai.write("నీళ్లు లేవు", [], "water", may_ask=False)
    assert draft["complaint"] == GOOD["complaint_in_english"]


def test_english_speakers_get_english_questions(monkeypatch):
    draft = {**GOOD, "summary_for_person": "You have no water."}
    hindi, english = "कौन सा शहर?", "Which town?"
    use(monkeypatch, FakeSarvam([draft], [hindi, english]))
    assert ai.write("No water", [], "water", may_ask=True)["question"] == "Which town?"


ENGLISH = {**GOOD, "summary_for_person": "We have no water."}
TYPED_TELUGU = {**GOOD, "summary_for_person": "Maaku neellu ravatledu."}


class Reader(FakeSarvam):
    """Prism, telling English from Telugu typed in English letters."""

    def _decide(self, questions, state=None, **_):
        if "english" not in questions:
            return super()._decide(questions)
        return Obj(answers={"english": Obj(noul=0.02 if "neellu" in state.lower() else 0.98)})


def test_english_is_never_answered_in_telugu_typed_in_english_letters(monkeypatch):
    sarvam = use(monkeypatch, Reader([TYPED_TELUGU, ENGLISH], ["Neellu eppati nunchi levu?", "Since when?"]))
    draft = ai.write("We have no water", [], "water", may_ask=True)
    assert draft["summary"] == "We have no water." and draft["question"] == "Since when?"
    assert draft["language"] == "English"  # the writer had said Telugu
    sent = dict(sarvam.sent)
    assert "summary_for_person in English, because" in sent["complaint"]
    assert "Write the question in English, the way" in sent["question"]


def test_telugu_typed_in_english_letters_is_answered_the_same_way(monkeypatch):
    use(monkeypatch, Reader([ENGLISH, TYPED_TELUGU], ["Since when?", "Neellu eppati nunchi levu?"]))
    draft = ai.write("Maa inti ki neellu ravatledu", [], "water", may_ask=True)
    assert draft["summary"] == "Maaku neellu ravatledu."
    assert draft["question"] == "Neellu eppati nunchi levu?"
    assert draft["language"] == "Telugu"


def test_reads_back_their_own_words_if_the_language_stays_wrong(monkeypatch):
    use(monkeypatch, Reader([TYPED_TELUGU] * 3))
    draft = ai.write("We have no water", [], "water", may_ask=False)
    assert draft["summary"] == "We have no water"


def test_carries_on_when_prism_cannot_tell_the_language(monkeypatch):
    class Down(FakeSarvam):
        def _decide(self, questions, **_):
            raise TimeoutError()

    use(monkeypatch, Down([ENGLISH]))
    assert ai.write("We have no water", [], "water", may_ask=False)["summary"] == "We have no water."


def test_asks_again_after_two_broken_questions(monkeypatch):
    use(monkeypatch, FakeSarvam([GOOD], ["", TimeoutError(), '"ఏ ఊరు?"']))
    assert ai.write("నీళ్లు లేవు", [], "water", may_ask=True)["question"] == "ఏ ఊరు?"


def test_glm_asks_the_question_when_105b_cannot(monkeypatch):
    class Down(FakeSarvam):
        def _chat(self, messages, model=None, **options):
            if model == ai.WRITER_MODEL:
                raise TimeoutError
            return super()._chat(messages, **options)

    use(monkeypatch, Down([GOOD], ["ఏ ఊరు?"]))
    draft = ai.write("నీళ్లు లేవు", [], "water", may_ask=True)
    assert (draft["title"], draft["question"]) == ("No water", "ఏ ఊరు?")


def test_a_failed_question_does_not_lose_the_complaint(monkeypatch):
    use(monkeypatch, FakeSarvam([GOOD], [TimeoutError()] * 3))
    draft = ai.write("నీళ్లు లేవు", [], "water", may_ask=True)
    assert draft["question"] == ""
    assert draft["complaint"] == GOOD["complaint_in_english"]


def test_rewrites_when_prism_finds_an_added_fact(monkeypatch):
    invented = {**GOOD, "complaint_in_english": "Many homes have no water."}
    found = {"check0": Obj(noul=0.7), "check1": Obj(noul=0.1), "check2": Obj(noul=0.1)}
    clean = {"check0": Obj(noul=0.1), "check1": Obj(noul=0.1), "check2": Obj(noul=0.1)}
    use(monkeypatch, FakeSarvam([invented, GOOD], decisions=[found, clean]))
    draft = ai.write("నీళ్లు లేవు", [], "water", may_ask=False)
    assert draft["complaint"] == GOOD["complaint_in_english"]


def test_rewrites_a_read_back_that_blames_the_person(monkeypatch):
    blaming = {**GOOD, "summary_for_person": "మీరు నీళ్లు ఆపేశారు."}
    found = {"check0": Obj(noul=0.1), "check1": Obj(noul=0.1), "check2": Obj(noul=0.7)}
    clean = {"check0": Obj(noul=0.1), "check1": Obj(noul=0.1), "check2": Obj(noul=0.1)}
    use(monkeypatch, FakeSarvam([blaming, GOOD], decisions=[found, clean]))
    draft = ai.write("నీళ్లు లేవు", [], "water", may_ask=False)
    assert draft["summary"] == GOOD["summary_for_person"]


def test_reads_back_their_own_words_if_the_roles_stay_wrong(monkeypatch):
    blaming = {**GOOD, "summary_for_person": "నేను నీళ్లు ఆపేశాను."}
    found = {"check0": Obj(noul=0.1), "check1": Obj(noul=0.1), "check2": Obj(noul=0.9)}
    use(monkeypatch, FakeSarvam([blaming] * 3, decisions=[found] * 3))
    answers = [{"question": "ఏ ఊరు?", "answer": "వరంగల్"}, {"question": "ఎప్పుడు?", "answer": "తెలియదు"}]
    draft = ai.write("నీళ్లు లేవు", answers, "water", may_ask=False)
    assert draft["summary"] == "నీళ్లు లేవు. వరంగల్"


def test_reads_back_in_the_language_the_person_used(monkeypatch):
    in_english = {**GOOD, "summary_for_person": "You have no water."}
    use(monkeypatch, FakeSarvam([in_english, GOOD]))
    draft = ai.write("నీళ్లు లేవు", [], "water", may_ask=False)
    assert draft["summary"] == GOOD["summary_for_person"]


def test_a_failed_rewrite_keeps_the_first_draft(monkeypatch):
    in_english = {**GOOD, "summary_for_person": "You have no water."}
    use(monkeypatch, FakeSarvam([in_english, *[TimeoutError()] * 3]))
    draft = ai.write("నీళ్లు లేవు", [], "water", may_ask=False)
    assert draft["complaint"] == GOOD["complaint_in_english"]


def test_glm_on_token_factory_takes_over_when_105b_fails_twice(monkeypatch):
    class Listening(FakeSarvam):
        models = []

        def _chat(self, messages, model=None, **options):
            self.models.append(model)
            return super()._chat(messages, **options)

    sarvam = use(monkeypatch, Listening([TimeoutError(), TimeoutError(), GOOD]))
    assert ai.write("నీళ్లు లేవు", [], "water", may_ask=False)["title"] == "No water"
    assert sarvam.models == [ai.WRITER_MODEL, ai.WRITER_MODEL, "glm5.3-flash"]


def test_gemini_takes_over_when_sarvam_fails(monkeypatch):
    use(monkeypatch, FakeSarvam([TimeoutError()] * 3))
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test")
    reply = {"choices": [{"message": {"content": json.dumps(GOOD)}}]}
    request = httpx.Request("POST", "https://example.test")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json=reply, request=request))
    assert ai.write("నీళ్లు లేవు", [], "water", may_ask=False)["title"] == "No water"


def test_says_so_when_everything_fails(monkeypatch):
    use(monkeypatch, FakeSarvam([TimeoutError()] * 3))
    with pytest.raises(ai.Unavailable):
        ai.write("నీళ్లు లేవు", [], "water", may_ask=False)


def test_105b_sorts_when_prism_is_down(monkeypatch):
    sorted_ = {"category": "water", "emergency": False, "crisis": False, "urgency": "high"}
    use(monkeypatch, FakeSarvam([sorted_], decisions=[TimeoutError()]))
    assert ai.sort("నీళ్లు లేవు") == sorted_


def test_errors_never_log_what_the_person_said(monkeypatch, caplog):
    use(monkeypatch, FakeSarvam([ValueError("secret words")] * 3))
    with pytest.raises(ai.Unavailable):
        ai.write("secret words", [], "water", may_ask=False)
    assert "ValueError" in caplog.text
    assert "secret words" not in caplog.text


def test_guidance_goes_inside_the_question():
    # Prism ignores `criteria` on yes or no questions, so guidance put there does nothing
    question = ai._yes_no("Is it raining?", "water is falling", "the sky is clear")
    assert set(question) == {"type", "instructions"}
    assert "water is falling" in question["instructions"] and "the sky is clear" in question["instructions"]


@pytest.mark.parametrize(
    "said, language",
    [
        ("Sir, नमस्कार। मैंने 10 December को Sharma Home Store से एक mixer लिया था। 3200 rupees का था, no reply", "Hindi"),
        ("Madhapur FitZone gym లో October lo 9000 pay చేశాను, November లో close చేశారు", "Telugu"),
        ("TNEB current bill இந்த month 14000 வந்திருக்கு", "Tamil"),
        ("My gym in Madhapur shut down and nobody picks up", "English"),
        ("నీళ్లు లేవు", "Telugu"),
        ("PhonePe se 2500 kat gaye", "English"),
        ("The shop is called శ్రీ and they took my money", "English"),
    ],
)
def test_mixing_in_english_words_does_not_change_the_language(said, language):
    assert ai.spoken(said) == language


def test_chat_is_taken_out_of_the_complaint(monkeypatch):
    chatty = {**GOOD, "complaint_in_english": "There is no water. Tell me my number. Please repair it."}

    class Judge(FakeSarvam):
        def _decide(self, questions, **_):
            chat = {key: "Tell me my number" in q["instructions"] for key, q in questions.items()}
            return Obj(answers={key: Obj(noul=0.95 if found else 0.03) for key, found in chat.items()})

    use(monkeypatch, Judge([chatty]))
    draft = ai.write("నీళ్లు లేవు", [], "water", may_ask=False)
    assert draft["complaint"] == "There is no water. Please repair it."


@pytest.mark.parametrize(
    "text, expected",
    [
        ("I live in T. Nagar, Chennai. My bill is Rs. 25,000. Please check.",
         ["I live in T. Nagar, Chennai.", "My bill is Rs. 25,000.", "Please check."]),
        ("Dr. Rao at No. 12, M. G. Road took Rs. 500. He gave no bill.",
         ["Dr. Rao at No. 12, M. G. Road took Rs. 500.", "He gave no bill."]),
        ("The shop is on M.G. Road. It is shut!", ["The shop is on M.G. Road.", "It is shut!"]),
        ("They said no. I went back.", ["They said no.", "I went back."]),
        ("I live in Block B. There is no water.", ["I live in Block B.", "There is no water."]),
        ("No water", ["No water"]),
    ],
)  # fmt: skip
def test_initials_and_rupees_do_not_end_a_sentence(text, expected):
    assert ai.sentences(text) == expected


def test_a_complaint_that_is_all_chat_is_kept(monkeypatch):
    everything = FakeSarvam(decisions=[{"chat0": Obj(noul=0.99)}])
    use(monkeypatch, everything)
    assert ai._without_chat("I am very scared.") == "I am very scared."


def test_a_draft_in_the_wrong_language_is_translated(monkeypatch):
    in_telugu = {**GOOD, "complaint_in_english": "మూడు రోజులుగా నీళ్లు రావట్లేదు."}
    sarvam = use(monkeypatch, FakeSarvam([in_telugu]))
    asked = []
    sarvam.text = Obj(translate=lambda **k: asked.append(k) or Obj(translated_text="No water for three days."))
    assert ai.write("నీళ్లు లేవు", [], "water", may_ask=False)["complaint"] == "No water for three days."
    assert asked[0]["source_language_code"] == "te-IN" and len(sarvam.sent) == 1  # no second draft


@pytest.mark.parametrize(
    "said, language",
    [
        ("आमच्या गल्लीत तीन दिवसांपासून पाणी येत नाही.", "Marathi"),
        ("मला refund पाहिजे", "Marathi"),
        ("हमारी गली में तीन दिन से पानी नहीं आ रहा है।", "Hindi"),
        ("আমাৰ গলিত তিনি দিন ধৰি পানী অহা নাই।", "Assamese"),
        ("আমাদের রাস্তায় তিন দিন ধরে জল আসছে না।", "Bengali"),
        ("మా వీధిలో నీళ్లు రావడం లేదు", "Telugu"),
        ("There is no water", "English"),
    ],
)
def test_languages_that_share_a_script_are_told_apart(said, language):
    assert ai.exactly(said) == language
