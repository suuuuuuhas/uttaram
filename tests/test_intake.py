import pytest

from app import directory, intake, settings, store

pytestmark = pytest.mark.usefixtures("database")

FILED = {
    "title": "No water",
    "complaint": "There has been no water for three days.",
    "category": "water",
    "phone": "9876543210",
    "channel": "phone",
}


@pytest.mark.parametrize("category", directory.categories())
def test_files_and_finds_every_kind_of_problem(category):
    filed = intake.file(**{**FILED, "category": category})
    assert len(filed["reference"]) == 6
    found = intake.track(filed["reference"], "+91 98765 43210")
    assert found["complaint"] == FILED["complaint"]
    assert found["office"]["category"] == category
    assert [update["status"] for update in found["updates"]] == ["Filed"]


def test_emergency_takes_no_complaint(fake_ai):
    fake_ai["sort"]["emergency"] = True
    result = intake.assist("There is a fire and people are stuck")
    assert result["step"] == "emergency"
    assert "112" in result["message"]
    assert not fake_ai["heard"]


def test_despair_comes_before_the_complaint(fake_ai):
    fake_ai["sort"]["crisis"] = True
    result = intake.assist("I lost everything to that fraud, I don't want to live")
    assert result["step"] == "crisis" and result["number"] == "14416"
    assert "14416" in result["message"]
    assert not fake_ai["heard"]


def test_asks_then_reviews(fake_ai):
    fake_ai["write"]["question"] = "Which town?"
    assert intake.assist("No water for three days")["step"] == "question"
    fake_ai["write"]["question"] = ""
    assert intake.assist("No water for three days")["step"] == "review"


def test_stops_asking_after_the_limit(fake_ai):
    answers = [{"question": f"Q{i}", "answer": "yes"} for i in range(settings.MAX_QUESTIONS)]
    intake.assist("No water for three days", answers)
    assert fake_ai["heard"]["may_ask"] is False


def test_secrets_never_reach_the_ai_or_the_database(fake_ai):
    intake.assist("A caller asked and my OTP is 482913", [{"question": "Q", "answer": "pin 1234"}])
    assert "482913" not in fake_ai["heard"]["problem"]
    assert "1234" not in fake_ai["heard"]["answers"][0]["answer"]
    filed = intake.file(**{**FILED, "complaint": "My Aadhaar is 2345 6789 0123 and it is wrong"})
    assert "[hidden]" in intake.track(filed["reference"], FILED["phone"])["complaint"]


def test_one_call_files_only_once():
    first = intake.file(**FILED, source_id="call-1")
    again = intake.file(**{**FILED, "complaint": "Said again a second later"}, source_id="call-1")
    other = intake.file(**FILED, source_id="call-2")
    assert first["reference"] == again["reference"] != other["reference"]


def test_wrong_phone_finds_nothing():
    filed = intake.file(**FILED)
    with pytest.raises(intake.Problem, match="No complaint matches"):
        intake.track(filed["reference"], "9876543211")


def test_guessing_references_is_limited():
    for _ in range(settings.LOOKUPS_PER_HOUR):
        with pytest.raises(intake.Problem, match="No complaint matches"):
            intake.track("111111", FILED["phone"])
    with pytest.raises(intake.Problem, match="Too many tries"):
        intake.track("111111", FILED["phone"])


@pytest.mark.parametrize(
    "change", [{"phone": "12345"}, {"category": "nonsense"}, {"complaint": "   "}]
)
def test_refuses_incomplete_complaints(change):
    with pytest.raises(intake.Problem):
        intake.file(**{**FILED, **change})


def test_never_pretends_to_save_without_a_database(monkeypatch):
    monkeypatch.setattr(settings, "ON_VERCEL", True)
    with pytest.raises(store.NotConnected):
        intake.file(**FILED)
