import re
from pathlib import Path

import pytest
import yaml

from app import ai, directory

CATEGORIES = directory.categories()


@pytest.mark.parametrize("key", CATEGORIES)
def test_every_office_is_complete(key):
    entry = CATEGORIES[key]
    assert entry["link"].startswith("https://")
    assert entry["source"].startswith("https://")
    assert len(entry["ask"]) >= 3
    for field in ["name", "when", "department", "first_step"]:
        assert entry[field].strip()
    if "urgent" in entry:
        # The red panel shows the warning beside a button that calls this number.
        for language in ["English", "Telugu", "Hindi"]:
            assert entry["urgent"] in entry["warning"][language]
    if "helpline" in entry:
        assert re.fullmatch(r"[\d -]{3,14}", entry["helpline"])


def test_live_samples_are_valid():
    samples = yaml.safe_load(Path(__file__).with_name("samples.yaml").read_text(encoding="utf-8"))
    for sample in samples:
        assert sample["say"].strip()
        assert set(sample["want"]) <= {*CATEGORIES, "emergency"}
        for fact in sample.get("keep", []):
            re.compile(str(fact))
    assert {want for sample in samples for want in sample["want"]} >= set(CATEGORIES)


def test_fraud_goes_to_1930_first():
    office = directory.office("cyber_fraud")
    assert office["helpline"] == "1930"
    assert office["urgent"] == "1930"
    assert "1930" in office["first_step"]


def test_emergency_is_112():
    assert directory.emergency()["number"] == "112"


@pytest.mark.parametrize("language", ai.LANGUAGES[:12])
def test_safety_messages_are_in_every_language(language):
    script = {"Marathi": "Hindi", "Assamese": "Bengali"}.get(language, language)
    for number, found in [("112", directory.emergency(language)), ("14416", directory.crisis(language))]:
        assert number in found["message"] and ai.spoken(found["message"]) == script


def test_a_number_confirmed_in_one_state_stays_there():
    assert directory.office("electricity", "Telangana")["helpline"] == "1912"
    for state in ["Tamil Nadu", ""]:
        assert directory.office("electricity", state)["helpline"] == ""


def test_local_problems_use_the_state_portal():
    assert directory.office("water", "Telangana")["state_portal"]["name"] == "Prajavani"
    assert directory.office("water", "Kerala")["state_portal"] is None
    assert directory.office("bank_upi", "Telangana")["state_portal"] is None


def test_bribes_go_to_the_states_own_bureau():
    office = directory.office("bribe", "Andhra Pradesh")
    assert office["helpline"] == "1064" and office["link"] == "https://acb.ap.gov.in"
    elsewhere = directory.office("bribe", "Kerala")
    assert elsewhere["helpline"] == "" and elsewhere["link"] == "https://pgportal.gov.in"
