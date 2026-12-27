import pytest
from fastapi.testclient import TestClient

from app import ai, calls, directory, main, settings, store

pytestmark = pytest.mark.usefixtures("database")
CALLER = "+919876543210"


@pytest.fixture
def agent(monkeypatch):
    """Calls our site the way Sarvam's phone agent does. Callers here never talk in pieces."""
    monkeypatch.setattr(settings, "SAME_BREATH_SECONDS", 0)
    with TestClient(main.app) as site:

        def use(tool, call_id="call-1", caller=CALLER, **said):
            reply = site.post(
                f"/api/call/{tool}",
                json={"call_id": call_id, "caller": caller, **said},
                headers={"Authorization": f"Bearer {settings.CALL_TOKEN}"},
            )
            assert reply.status_code == 200
            return reply.json()["result"]

        yield use


def reference_in(result, language="English"):
    spoken = result.split('exactly: "')[1].split('"')[0]
    words = spoken.replace(".", "").replace(",", "").split()
    words.remove(calls.SPOKEN[language]["then"])
    return "".join(str(calls.SPOKEN[language]["digits"].split().index(word)) for word in words)


@pytest.mark.parametrize("tool", ["start", "tell", "file", "check", "where"])
@pytest.mark.parametrize("password", ["", "Bearer ", "Bearer wrong"])
def test_strangers_are_refused(tool, password):
    with TestClient(main.app) as site:
        reply = site.post(
            f"/api/call/{tool}", json={"call_id": "x"}, headers={"Authorization": password}
        )
    assert reply.status_code == 401


def test_a_whole_call(agent, fake_ai):
    fake_ai["write"]["question"] = "Which town?"
    assert "Which town?" in agent("tell", said="No water for three days")
    fake_ai["write"]["question"] = ""
    read_back = agent("tell", said="Warangal")
    assert fake_ai["write"]["summary"] in read_back
    assert fake_ai["heard"]["problem"] == "No water for three days"
    assert fake_ai["heard"]["answers"] == [{"question": "", "answer": "Warangal"}]
    assert fake_ai["heard"]["tried"] == ["Which town?"]
    filed = agent("file")
    status = agent("check", call_id="call-2", reference=reference_in(filed))
    assert "Filed" in status


def test_a_sentence_that_grows_uses_up_no_questions(agent, fake_ai, monkeypatch):
    # The pieces Sarvam sent while the caller was still talking, on the second real call
    monkeypatch.setattr(settings, "SAME_BREATH_SECONDS", 3)
    fake_ai["write"]["question"] = "किस कंपनी से?"
    whole = "मैंने ऑनलाइन एक मिक्सर मंगवाया था। लेकिन वह खराब निकला। कंपनी पैसे वापस नहीं कर रही है।"
    for end in [35, 56, 70, len(whole)]:
        assert "किस कंपनी से?" in agent("tell", said=whole[:end])
    assert fake_ai["heard"] == {"problem": whole, "answers": [], "may_ask": True, "tried": []}


def test_a_piece_that_comes_while_the_last_is_worked_on(agent, fake_ai, monkeypatch):
    # On 27 Dec two pieces came 0.7 seconds apart. The shop's name counted as asked, though the
    # caller was still talking, and the complaint was saved without it.
    monkeypatch.setattr(settings, "SAME_BREATH_SECONDS", 3)
    fake_ai["write"]["question"] = "Which shop?"
    whole = "I ordered a mixer for 2499 rupees. It came broken. They said five days, but no refund."
    agent("tell", said=whole[:34])
    assist, tried = calls.intake.assist, []

    def slow(*given):
        monkeypatch.setattr(calls.intake, "assist", assist)
        agent("tell", said=whole)  # the last piece overtakes this one
        tried.append(fake_ai["heard"]["tried"])
        return assist(*given)

    monkeypatch.setattr(calls.intake, "assist", slow)
    agent("tell", said=whole[:60])
    assert tried == [[]]
    notes = store.notes("call-1")
    assert notes["asked"] == ["Which shop?"] and notes["story"] == [whole]


def test_a_warning_they_talked_over_is_said_again(agent, fake_ai, monkeypatch):
    monkeypatch.setattr(settings, "SAME_BREATH_SECONDS", 3)
    fake_ai["sort"]["category"] = "cyber_fraud"
    whole = "Someone took my money online. He said he was from my bank and I believed him."
    for piece in [whole[:29], whole[:55], whole]:
        assert "one. nine. three. zero" in agent("tell", said=piece)


def test_a_story_they_talked_over_is_told_back_again(agent, fake_ai, monkeypatch):
    monkeypatch.setattr(settings, "SAME_BREATH_SECONDS", 3)
    for _ in range(2):
        assert fake_ai["write"]["summary"] in agent("tell", said="No water for three days")


def test_a_forgotten_turn_is_not_lost(agent, fake_ai):
    # The agent passes on the whole story each time, so a turn it skipped comes along later
    agent("tell", said="The mixer from Sharma Home Store is broken")
    agent("tell", said="The mixer from Sharma Home Store is broken, it cost 3200 and I wrote to them twice")
    assert "twice" in fake_ai["heard"]["problem"] and fake_ai["heard"]["answers"] == []


@pytest.mark.parametrize(
    "first, second",
    [
        ("இந்த மாசம் கரண்ட் பில் 14000 ரூபாய் வந்திருக்கு, வழக்கமா 900 தான் வரும்", "நான் சென்னை டி நகர்ல இருக்கேன்"),
        ("మా వీధిలో వారం రోజులుగా వీధి దీపాలు వెలగడం లేదు", "వరంగల్, రెడ్డి కాలనీలో"),
        ("मेरे UPI से 2500 रुपये कट गए", "बैंक SBI है, PhonePe से भेजे थे"),
    ],
)
def test_no_fact_is_dropped_in_any_script(agent, fake_ai, first, second):
    fake_ai["write"]["question"] = "?"
    agent("tell", said=first)
    agent("tell", said=second)
    assert store.notes("call-1")["story"] == [first, second]


def test_only_the_last_bit_is_added_to_the_story(agent, fake_ai):
    fake_ai["write"]["question"] = "Which town?"
    agent("tell", said="No water in our street for three days")
    agent("tell", said="Warangal, Reddy colony")
    assert store.notes("call-1")["story"] == ["No water in our street for three days", "Warangal, Reddy colony"]


def test_the_same_short_answer_twice_still_moves_on(agent, fake_ai):
    fake_ai["write"]["question"] = "Which town?"
    agent("tell", said="No water for three days")
    fake_ai["write"]["question"] = "How many homes?"
    agent("tell", said="I don't know")
    agent("tell", said="I don't know")
    assert fake_ai["heard"]["tried"] == ["Which town?", "How many homes?"]


def test_a_yes_after_the_read_back_changes_nothing(agent, fake_ai):
    agent("tell", said="No water for three days, yes three")
    fake_ai["heard"].clear()
    assert "use file_complaint" in agent("tell", said="yes, three days")
    assert not fake_ai["heard"]


def test_their_own_number_stays_out_of_the_complaint(agent, fake_ai):
    fake_ai["write"]["complaint"] = "No water for three days. My phone number is 98765 43210. Please help."
    agent("tell", caller="", said="No water for three days")
    agent("file", caller="", phone="9876543210")
    reference = reference_in(agent("file", caller="", phone="9876543210"))
    assert store.find(reference, CALLER)["complaint"] == "No water for three days. Please help."


def test_where_to_complain_remembers_the_problem(agent, fake_ai, monkeypatch):
    heard = []
    monkeypatch.setattr(ai, "sort", lambda text: heard.append(text) or {"category": "shopping", "emergency": False, "crisis": False, "urgency": "normal"})
    agent("tell", said="My gym took 9000 rupees and shut down")
    agent("where", said="So where do I complain?")
    assert "gym" in heard[-1]


@pytest.mark.parametrize(
    "said, heard, speak",
    [
        ("mera paisa wapas nahi mil raha hai bhai", "Hindi", "Hindi"),
        ("माझ्या गल्लीत दहा दिवस कचरा उचलला नाही", "mr-IN", "Marathi"),
        ("என் கரண்ட் பில் ரொம்ப அதிகம்", "English", "Tamil"),
        ("My gym shut down last month", "English", "English"),
        ("ನಮ್ಮ ಬೀದಿಯಲ್ಲಿ ನೀರು ಬರುತ್ತಿಲ್ಲ", "", "Kannada"),
    ],
)
def test_speaks_the_language_it_hears(agent, fake_ai, said, heard, speak):
    assert agent("tell", said=said, language=heard).startswith(f"Speak {speak}.")


@pytest.mark.parametrize(
    "category, state, step",
    [
        ("shopping", "", "call National Consumer Helpline on one. nine. one. five"),
        ("water", "Telangana", "use Prajavani"),
        ("water", "Kerala", "go to Your municipality"),
    ],
)
def test_the_ending_is_short(agent, fake_ai, category, state, step):
    fake_ai["sort"]["category"], fake_ai["write"]["state"] = category, state
    agent("tell", said="Something went wrong last week")
    saved = agent("file")
    assert "Say nothing else and wait" in saved and step not in saved
    must_say, only_if_asked = agent("file").split("Only if they ask for more")
    assert step in must_say
    assert "WhatsApp" not in must_say and "8 am" not in must_say.lower()
    assert "Don't add hours" in must_say


def test_numbers_are_read_slowly_in_english_words():
    # A stop after every digit is a pause. Commas turned out to be nearly as fast as before, and
    # Sarvam's agent drops line breaks.
    assert calls._slowly("535835") == "five. three. five. then eight. three. five"
    assert calls._slowly("9000012345") == "nine. zero. zero. zero. zero. then one. two. three. four. five"
    assert calls._slowly("14416") == "one. four. four. one. six"
    assert "\n" not in calls._slowly("9000012345", "Telugu")
    assert calls._slowly("1800-11-1960") == "one. eight. zero. zero. then one. one. then one. nine. six. zero"
    assert not any(c.isdigit() for c in calls._aloud("Call 1800-11-1960 or 1800 103 0025 now."))
    assert calls._slowly("112") == "one, one, two"  # never slow this one down
    assert calls._slowly("1930", "Telugu") == "వన్. నైన్. త్రీ. జీరో"
    assert calls._aloud("ముందు 1930కి కాల్ చేయండి", "Telugu") == "ముందు వన్. నైన్. త్రీ. జీరో కి కాల్ చేయండి"
    assert "zero, four, zero. two" not in calls._aloud("open 8 AM to 8 PM")


@pytest.mark.parametrize("category", [k for k, v in directory.categories().items() if v.get("urgent")])
@pytest.mark.parametrize("language", ai.LANGUAGES[:12])
def test_urgent_numbers_are_said_properly_in_every_language(category, language):
    warning = directory.office(category, language=language)["warning"]
    assert ai.spoken(warning) == {"Marathi": "Hindi", "Assamese": "Bengali"}.get(language, language)
    spoken = calls._aloud(warning, language)
    assert not any(c.isdigit() for c in spoken)
    assert calls._slowly(directory.office(category)["urgent"], language) in spoken


@pytest.mark.parametrize("language", ai.LANGUAGES[:12])
def test_every_language_has_ten_digits_and_a_story_line_in_its_own_script(language):
    script = {"Marathi": "Hindi", "Assamese": "Bengali"}.get(language, language)
    digits = calls.SPOKEN[language]["digits"].split()
    assert len(set(digits)) == 10 and all(ai.spoken(digit) == script for digit in digits)
    begin, end = calls.SPOKEN[language]["story"]
    assert ai.spoken(begin) == script and end.endswith("?") and "save" in end


def test_a_telugu_caller_gets_telugu_letters_and_never_telugu_digits(agent, fake_ai):
    fake_ai["write"]["question"] = ""
    story = agent("tell", caller="", said="మా వీధిలో లైట్లు వెలగట్లేదు, వరంగల్")
    assert "సరే, అయితే" in story and "save చేయనా?" in story
    check = agent("file", caller="", phone="9 triple 0, 0 12345")
    assert "నైన్. జీరో. జీరో. జీరో. జీరో. తర్వాత వన్. టూ. త్రీ. ఫోర్. ఫైవ్" in check
    saved = agent("file", caller="", phone="9000012345")
    assert store.find(reference_in(saved, "Telugu"), "+919000012345")
    spoken = (check + saved).replace("(నైన్, ఎయిట్, వన్, never తొమ్మిది, ఎనిమిది, ఒకటి)", "")  # the reminder itself
    assert not any(word in spoken for word in ["తొమ్మిది", "సున్నా", "nine", "zero"])


@pytest.mark.parametrize("language", ai.LANGUAGES[:12])
@pytest.mark.parametrize("words", ["digits", "callers_say"])
def test_numbers_are_understood_however_they_are_said(agent, fake_ai, language, words):
    # The agent often passes the number back in the words it just heard or said
    fake_ai["write"]["question"] = ""
    digits = [word.split("/")[0] for word in calls.SPOKEN[language][words].split()]
    said = ", ".join(digits[int(d)] for d in "9000012345")
    agent("tell", caller="", said="No water for three days")
    assert "nine. zero. zero. zero. zero. then one. two. three. four. five" in agent("file", caller="", phone=said)
    assert "It's saved" in agent("file", caller="", phone=said)


def test_a_hiccup_does_not_end_the_call(agent, fake_ai, monkeypatch):
    fake_ai["write"]["question"] = ""
    works = ai.write

    def fails(*args, **kwargs):
        raise ai.Unavailable("complaint")

    monkeypatch.setattr(ai, "write", fails)
    for _ in range(settings.HICCUPS_PER_CALL):
        waiting = agent("tell", said="No water for three days in Warangal")
        assert "nothing they said is lost" in waiting and "ring again" in waiting
    assert "nothing was saved" in agent("tell", said="No water for three days in Warangal")
    monkeypatch.setattr(ai, "write", works)
    assert fake_ai["write"]["summary"] in agent("tell", said="No water for three days in Warangal")


def test_a_question_asked_while_saving_gets_a_turn_of_its_own(agent, fake_ai):
    fake_ai["write"]["question"] = ""
    agent("tell", caller="", said="No water for three days")
    ask = dict(caller="", phone="9000012345", asked="What do I do till then?")
    answer = agent("file", **ask)
    assert ask["asked"] in answer and directory.office("water")["first_step"] in answer
    assert "Nothing is saved yet" in answer and "nine, zero" not in answer
    assert "This is their own phone number" in agent("file", **ask)  # answered once is enough
    worry = agent("file", caller="", phone="9000012345", asked="Will the police arrest me?")
    assert "Will the police arrest me?" in worry and "It's saved" not in worry
    assert "It's saved" in agent("file", **ask)


def test_reading_back_the_phone_number_is_not_saving(agent, fake_ai):
    # The agent once said "saved, your reference number is" and read out the caller's own number
    fake_ai["write"]["question"] = ""
    agent("tell", caller="", said="No water for three days")
    check = agent("file", caller="", phone="9000012345")
    assert "Nothing is saved yet and there is no complaint number yet" in check
    assert "they'll get it the moment this one is right" in check  # words to say instead


def test_questions_cannot_hold_up_saving_for_ever(agent, fake_ai):
    fake_ai["write"]["question"] = ""
    agent("tell", caller="", said="No water for three days")
    replies = [agent("file", caller="", phone="9000012345", asked=f"What about {n}?") for n in range(9)]
    assert any("It's saved" in reply for reply in replies)


@pytest.mark.parametrize(
    "asked", ["What is my reference number?", "मेरा रेफरेंस नंबर क्या है?", "నా రిఫరెన్స్ నంబర్ ఏంటి?", "ரெஃபரன்ஸ் நம்பர் என்ன?"]
)
def test_asking_for_the_number_is_answered_by_saving(agent, fake_ai, asked):
    fake_ai["write"]["question"] = ""
    agent("tell", caller="", said="No water for three days")
    assert "This is their own phone number" in agent("file", caller="", phone="9000012345", asked=asked)
    assert "It's saved" in agent("file", caller="", phone="9000012345", asked=asked)


def test_yes_is_not_a_question(agent, fake_ai):
    fake_ai["write"]["question"] = ""
    agent("tell", caller="", said="No water for three days")
    assert "This is their own phone number" in agent("file", caller="", phone="9000012345", asked="yes")


def test_yes_is_enough_once_the_number_was_heard(agent, fake_ai):
    fake_ai["write"]["question"] = ""
    agent("tell", caller="", said="No water for three days")
    assert "Nothing is saved yet" in agent("file", caller="")
    assert "Nothing is saved yet" in agent("file", caller="", phone="90000")
    agent("file", caller="", phone="9000012345")
    assert "Nothing is saved yet" in agent("file", caller="", phone="no, 98765")
    assert "It's saved" in agent("file", caller="")


def test_a_number_given_early_is_not_asked_for_again(agent, fake_ai):
    fake_ai["write"]["question"] = ""
    story = agent("tell", caller="", said="No water in Warangal. My number is 90000 12345")
    assert "already gave you" in story and "ask which mobile number" not in story
    assert "ask which mobile number" in agent("tell", call_id="call-2", caller="", said="No water in Warangal, 900 homes")


def test_filing_twice_gives_the_same_reference(agent, fake_ai, monkeypatch):
    monkeypatch.setattr(settings, "SAME_BREATH_SECONDS", 3)
    agent("tell", said="No water for three days")
    assert agent("file") == agent("file")


def test_nothing_is_filed_before_the_read_back(agent, fake_ai):
    fake_ai["write"]["question"] = "Which town?"
    agent("tell", said="No water for three days")
    assert "Nothing is ready" in agent("file")


def test_corrections_are_kept_and_ask_nothing_new(agent, fake_ai):
    agent("tell", said="No water for three days")
    agent("tell", said="Sorry, it is actually five")
    assert fake_ai["heard"]["answers"][-1]["answer"] == "Sorry, it is actually five"
    assert fake_ai["heard"]["may_ask"] is False


def test_emergency_takes_no_complaint(agent, fake_ai):
    fake_ai["sort"]["emergency"] = True
    assert "one, one, two" in agent("tell", said="There is a fire and people are stuck")
    assert store.notes("call-1") is None
    assert "Nothing is ready" in agent("file")
    assert "one, one, two" in agent("where", said="There is a fire here")


def test_someone_in_despair_is_not_asked_for_a_complaint(agent, fake_ai):
    fake_ai["sort"]["crisis"] = True
    caring = agent("tell", said="సబ్ పోయింది, చచ్చిపోవాలనిపిస్తోంది")
    assert caring.startswith("Speak Telugu.") and "Forget the complaint" in caring
    assert "వన్. ఫోర్. ఫోర్. వన్. సిక్స్" in caring and "వన్, వన్, టూ" in caring
    assert store.notes("call-1") is None
    assert "Forget the complaint" in agent("where", said="I don't want to live anymore")
    fake_ai["sort"]["emergency"] = True  # in danger right now comes first
    assert "End the call so they can dial" in agent("tell", said="My daughter took poison just now")


def test_fraud_hears_1930_first_and_only_once(agent, fake_ai):
    fake_ai["sort"]["category"] = "cyber_fraud"
    fake_ai["write"]["question"] = "How much was lost?"
    fake_ai["write"]["question"] = "How much was lost?"
    warned = agent("tell", said="Someone took my money online")
    assert "one. nine. three. zero before anything else" in warned
    assert "How much" not in warned  # one thing at a time
    assert "Don't say the number again" in warned and "let them go" in warned
    # "You write it" adds nothing new, but the call must still move on
    assert "How much was lost?" in agent("tell", said="Someone took my money online")
    then = agent("tell", said="I will call them after this")
    assert "one. nine. three. zero" not in then and "How much was lost?" in then


def test_the_warning_does_not_use_up_a_question(agent, fake_ai):
    fake_ai["sort"]["category"] = "cyber_fraud"
    fake_ai["write"]["question"] = "What else?"
    agent("tell", said="Someone took my money online")
    asked = [agent("tell", said=f"Answer number {n}, something new") for n in range(4)]
    assert fake_ai["heard"]["may_ask"] is False
    assert all("What else?" in reply for reply in asked[:3])


@pytest.mark.parametrize(
    "said, language, word",
    [("నా డబ్బులు పోయాయి, మోసం చేశారు", "Telugu", "కాల్"), ("मेरे पैसे चले गए, धोखा हुआ", "Hindi", "कॉल")],
)
def test_warnings_are_in_the_callers_language(agent, fake_ai, said, language, word):
    fraud, danger = calls._slowly("1930", language), calls._slowly("112", language)
    fake_ai["sort"]["category"] = "cyber_fraud"
    warned = agent("tell", said=said)
    assert warned.startswith(f"Speak {language}.") and fraud in warned and word in warned
    fake_ai["sort"]["emergency"] = True
    emergency = agent("tell", call_id="call-2", said=said)
    assert emergency.startswith(f"Speak {language}.") and danger in emergency and word in emergency


def test_short_answers_keep_the_language_of_the_call(agent, fake_ai):
    fake_ai["write"]["question"] = "कितने रुपये?"
    agent("tell", said="मेरे पैसे चले गए, धोखा हुआ")
    for short in ["80000", "OK", "PhonePe se", ""]:
        assert agent("tell", said=short).startswith("Speak Hindi.")
    assert agent("tell", said="Can we please talk in English").startswith("Speak English.")


def test_a_caller_who_says_an_otp_is_stopped(agent, fake_ai):
    stopped = agent("tell", said="A man took money and my OTP is 482913")
    assert "never to share it" in stopped and "482913" not in stopped
    assert "never to share it" not in agent("tell", said="It was yesterday")


def test_the_otp_reminder_comes_last_and_stays_for_the_whole_call(agent, fake_ai):
    fake_ai["write"]["question"] = ""
    for reply in [
        agent("tell", caller="", said="A man took my money and my OTP is 482913"),
        agent("tell", caller="", said="It was yesterday evening, by Google Pay"),
        agent("file", caller="", phone="9000012345"),
    ]:
        assert reply.endswith('Just say "the OTP".') and "482913" not in reply
    assert "the OTP" not in agent("tell", call_id="call-2", said="No water for three days")


def test_a_crying_fraud_victim_hears_one_thing_at_a_time(agent, fake_ai):
    fake_ai["sort"]["category"] = "cyber_fraud"
    fake_ai["write"]["question"] = "How much was lost?"
    first = agent("tell", said="A man took my money, my OTP was 482913, will I go to jail?")
    assert "one. nine. three. zero" in first and "never to share it" not in first
    assert "block the account" not in first and "no other advice in this turn" in first
    assert "never to share it" in agent("tell", said="Please write it first, my OTP was 482913")


def test_hidden_number_is_asked_for(agent, fake_ai):
    agent("tell", caller="", said="No water for three days")
    assert "which mobile number" in agent("file", caller="")
    check = agent("file", caller="", phone="98765 43210")
    assert "Nothing is saved yet" in check
    assert '"nine. eight. seven. six. five. then four. three. two. one. zero"' in check
    assert "It's saved" in agent("file", caller="", phone="98765 43210")


def test_a_corrected_number_is_checked_again(agent, fake_ai):
    agent("tell", caller="", said="No water for three days")
    agent("file", caller="", phone="9876543210")
    assert "Nothing is saved yet" in agent("file", caller="", phone="9876543211")
    saved = agent("file", caller="", phone="9876543211")
    assert store.find(reference_in(saved), "+919876543211")


def test_the_number_is_asked_for_only_when_it_is_missing(agent, fake_ai):
    assert "which mobile number" not in agent("tell", said="No water for three days")
    hidden = agent("tell", call_id="b", caller="de4c326a4bde9c3ba459693f90751ed4", said="No water today")
    assert "which mobile number" in hidden and "Don't say it back yourself" in hidden


def test_another_caller_cannot_hear_a_complaint(agent, fake_ai):
    agent("tell", said="No water for three days")
    reference = reference_in(agent("file"))
    answer = agent("check", call_id="call-2", caller="+919876543211", reference=reference)
    assert "No complaint matches" in answer


def test_call_back_only_when_asked_for(agent, fake_ai):
    for call_id, word, expected in [("a", "true", 1), ("b", "", 0), ("c", "no", 0)]:
        agent("tell", call_id=call_id, said="No water for three days")
        reference = reference_in(agent("file", call_id=call_id, call_back=word))
        assert store.find(reference, CALLER)["call_back"] == expected


def test_notes_hide_secrets_and_are_cleared_after_filing(agent, fake_ai):
    agent("tell", said="A man asked and my OTP is 482913")
    assert "482913" not in str(store.notes("call-1"))
    agent("file")
    assert set(store.notes("call-1")) == {"filed", "ending", "at", "may_ring"}


def test_where_to_complain_saves_nothing(agent, fake_ai):
    answer = agent("where", said="No water at home", state="Telangana")
    assert "Prajavani" in answer
    assert store.notes("call-1") is None


@pytest.mark.parametrize("missing", [None, "", "  "])
def test_without_a_call_id_nothing_is_kept(agent, fake_ai, missing):
    assert "technical problem" in agent("tell", call_id=missing, said="No water for three days")
    assert not fake_ai["heard"]


def test_any_kind_of_value_is_understood(agent, fake_ai):
    agent("tell", caller=None, said="No water for three days")
    agent("file", caller=None, phone=9876543210)
    reference = reference_in(agent("file", caller=None, phone=9876543210, call_back=True))
    assert store.find(reference, CALLER)["call_back"] == 1
    assert "Filed" in agent("check", call_id="call-2", reference=int(reference))


def test_trouble_is_said_out_loud(agent, fake_ai, monkeypatch):
    def down(text):
        raise ai.Unavailable

    monkeypatch.setattr(ai, "sort", down)
    assert "technical problem" in agent("tell", said="No water for three days")


def test_one_call_cannot_go_on_forever(agent, fake_ai, monkeypatch):
    monkeypatch.setattr(settings, "TURNS_PER_CALL", 2)
    replies = [agent("tell", said="No water for three days") for _ in range(3)]
    assert "call again" in replies[-1]


def test_start_never_keeps_the_caller_waiting_or_fails(agent, monkeypatch):
    assert agent("start") == "ready"  # the fake Sarvam raises an error here


def test_two_problems_become_two_complaints(agent, fake_ai, monkeypatch):
    water, refund = "There is no water in our street for three days", "Flipkart has not refunded my 2000 rupees"
    monkeypatch.setattr(ai, "split", lambda text: (water, refund))
    monkeypatch.setattr(settings, "CALL_BACKS_ON", True)
    fake_ai["sort"]["two"] = True
    told = agent("tell", said=f"{water}, and also {refund}")
    assert "two separate problems" in told and fake_ai["heard"]["problem"] == water
    # The agent passes on the whole story every time, so the refund comes back, with new details
    monkeypatch.setattr(ai, "about_the_other", lambda lines, *_: [line for line in lines if "55120" in line])
    agent("tell", said=f"{water}, and also {refund}. It is in Warangal. The order number is 55120.")
    notes = store.notes("call-1")
    assert not notes.get("secret")  # leaving out the refund isn't hiding an OTP
    assert "Flipkart" not in str(notes["story"]) and "55120" not in str(notes["story"])
    assert "Warangal" in str(notes["story"]) and "55120" in notes["second"]
    saved = agent("file")
    assert "never say both" in saved and "stay on" in saved
    first = reference_in(saved)
    nudge = agent("file")
    assert refund in nudge and "Don't end the call" in nudge
    fake_ai["sort"].update(two=False, category="shopping")
    agent("tell", said=refund)
    assert fake_ai["heard"]["problem"] == refund
    second = reference_in(agent("file"))
    assert first != second and "End the call" in agent("file", call_back="true")
    for reference in (first, second):
        assert store.find(reference, CALLER)["call_back"]
    assert "already saved" in agent("tell", said="Something else is wrong too")


def test_a_story_that_cannot_be_split_stays_whole(agent, fake_ai, monkeypatch):
    monkeypatch.setattr(ai, "split", lambda text: ("", ""))
    fake_ai["sort"]["two"] = True
    assert "two separate" not in agent("tell", said="No water and no refund either")
    assert fake_ai["heard"]["problem"] == "No water and no refund either"


@pytest.mark.parametrize(
    "said, heard, meant",
    [("I paid 1017.99 rupees", "1017.99", "1799"), ("It cost ₹2,349.37", "2,349.37", None)],
)
def test_a_price_with_stray_paise_is_asked_about_once(agent, fake_ai, said, heard, meant):
    asked = agent("tell", said=said)
    assert heard in asked and "probably misheard" in asked
    assert (f"Ask if it was {meant} rupees" in asked) if meant else ("Ask if it was" not in asked)
    assert "probably misheard" not in agent("tell", said=f"{said}. Yes that is right, for headphones")


@pytest.mark.parametrize("said", ["I paid 1799 rupees", "The bill is Rs. 1,799.00", "It was 249.50", "On 25.12.2026 I paid"])
def test_ordinary_prices_are_not_questioned(agent, fake_ai, said):
    assert "misheard" not in agent("tell", said=said)


def test_a_lost_number_is_found_from_the_callers_phone(agent, fake_ai, monkeypatch):
    fake_ai["sort"]["old"] = True
    assert "check_complaint" in agent("tell", said="I lost my complaint number, what happened to it?")
    fake_ai["sort"]["old"] = False
    agent("tell", call_id="call-2", said="No water for three days")
    reference = reference_in(agent("file", call_id="call-2"))
    monkeypatch.setattr(ai, "same_complaint", lambda said, title, complaint: "water" in said)
    first = agent("check", call_id="call-3", reference="lost")
    assert "what they had complained about" in first and "water" not in first.lower()
    wrong = agent("check", call_id="call-3", reference="my pension money")
    assert "doesn't match" in wrong and "water" not in wrong.lower() and reference not in wrong
    found = agent("check", call_id="call-3", reference="the water problem")
    assert reference_in(found) == reference and "Filed" in found


def test_a_lost_number_needs_the_right_phone(agent, fake_ai, monkeypatch):
    agent("tell", said="No water for three days")
    agent("file")
    monkeypatch.setattr(ai, "same_complaint", lambda *_: True)
    assert "No complaint was made" in agent("check", caller="+919876500000", reference="the water problem")
    assert "hidden on this call" in agent("check", caller="", phone=CALLER, reference="the water problem")
