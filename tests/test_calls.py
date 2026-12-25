import pytest
from fastapi.testclient import TestClient

from app import ai, main, settings, store

pytestmark = pytest.mark.usefixtures("database")
CALLER = "+919876543210"


@pytest.fixture
def agent():
    """Calls our site the way Sarvam's phone agent does."""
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


def reference_in(result):
    spoken = result.split("reference number is ")[1].split(".")[0]
    return spoken.replace(", ", "")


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
    assert fake_ai["heard"]["answers"] == [{"question": "Which town?", "answer": "Warangal"}]
    filed = agent("file")
    status = agent("check", call_id="call-2", reference=reference_in(filed))
    assert "Filed" in status


def test_filing_twice_gives_the_same_reference(agent, fake_ai):
    agent("tell", said="No water for three days")
    assert agent("file") == agent("file")


def test_nothing_is_filed_before_the_read_back(agent, fake_ai):
    fake_ai["write"]["question"] = "Which town?"
    agent("tell", said="No water for three days")
    assert "Nothing is ready" in agent("file")


def test_corrections_are_kept_and_ask_nothing_new(agent, fake_ai):
    agent("tell", said="No water for three days")
    agent("tell", said="No, it is five days")
    assert fake_ai["heard"]["answers"][-1]["answer"] == "No, it is five days"
    assert fake_ai["heard"]["may_ask"] is False


def test_emergency_takes_no_complaint(agent, fake_ai):
    fake_ai["sort"]["emergency"] = True
    assert "112" in agent("tell", said="There is a fire and people are stuck")
    assert store.notes("call-1") is None
    assert "Nothing is ready" in agent("file")
    assert "112" in agent("where", said="There is a fire here")


def test_fraud_hears_1930_first_and_only_once(agent, fake_ai):
    fake_ai["sort"]["category"] = "cyber_fraud"
    fake_ai["write"]["question"] = "How much was lost?"
    assert agent("tell", said="Someone took my money online").startswith("First say this, clearly: Call 1930")
    assert "First say this" not in agent("tell", said="Ten thousand rupees")


def test_hidden_number_is_asked_for(agent, fake_ai):
    agent("tell", caller="", said="No water for three days")
    assert "10-digit" in agent("file", caller="")
    assert "saved" in agent("file", caller="", phone="98765 43210")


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
    assert set(store.notes("call-1")) == {"filed"}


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
