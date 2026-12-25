"""Tests use a throwaway database and fake AI, so they are free and never touch real data."""

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from app import ai, settings, store  # noqa: E402


@pytest.fixture(autouse=True)
def safe(monkeypatch, tmp_path):
    def no_real_calls():
        raise AssertionError("A test tried to call the real Sarvam")

    monkeypatch.setattr(settings, "DATABASE_URL", "")
    monkeypatch.setattr(settings, "ON_VERCEL", False)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(store, "LOCAL_FILE", tmp_path / "test.db")
    monkeypatch.setattr(ai, "_sarvam", no_real_calls)


@pytest.fixture
def database(safe, monkeypatch):
    """An empty database that doesn't wait for the disk, which made the tests take over a minute."""
    connect = sqlite3.connect

    def quick(*args, **options):
        connection = connect(*args, **options)
        connection.execute("PRAGMA synchronous = OFF")
        connection.execute("PRAGMA journal_mode = MEMORY")
        return connection

    monkeypatch.setattr(sqlite3, "connect", quick)
    store.create_tables()


@pytest.fixture
def fake_ai(monkeypatch):
    """Replies as the AI would. A test can change what it says."""
    says = {
        "sort": {"category": "water", "emergency": False, "crisis": False, "urgency": "normal"},
        "write": {
            "title": "No water",
            "complaint": "There has been no water in my street for three days.",
            "summary": "You have had no water for three days.",
            "question": "",
            "state": "",
            "language": "English",
        },
    }
    heard = {}

    def write(problem, answers, category, may_ask, tried=()):
        heard.update(problem=problem, answers=answers, may_ask=may_ask, tried=list(tried))
        return {"detail": says["write"]["question"], **says["write"]}

    monkeypatch.setattr(ai, "sort", lambda text: dict(says["sort"]))
    monkeypatch.setattr(ai, "write", write)
    says["heard"] = heard
    return says
