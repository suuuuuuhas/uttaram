"""Saves and finds complaints. Postgres when DATABASE_URL is set, a local file otherwise."""

import base64
import json
import secrets
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import settings

LOCAL_FILE = settings.ROOT / "local.db"
STATUSES = ["Filed", "With the department", "Needs more details", "Resolved"]


class NotConnected(Exception):
    """The live site has no database, so nothing can be saved."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


@contextmanager
def _open():
    """Gives a run(sql, values) function. Everything inside saves together or not at all."""
    if settings.DATABASE_URL:
        import psycopg

        connection = psycopg.connect(settings.DATABASE_URL, connect_timeout=10)
        run = lambda sql, values=(): connection.execute(sql.replace("?", "%s"), values)
    elif settings.ON_VERCEL:
        # Vercel wipes local files, so saving there would quietly lose complaints.
        raise NotConnected
    else:
        connection = sqlite3.connect(LOCAL_FILE)
        connection.execute("PRAGMA foreign_keys = ON")
        run = connection.execute
    try:
        yield run
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def create_tables():
    sql = (settings.ROOT / "schema.sql").read_text(encoding="utf-8")
    lines = [line for line in sql.splitlines() if not line.startswith("--")]
    with _open() as run:
        for statement in "\n".join(lines).split(";"):
            if statement.strip():
                run(statement)


_FIELDS = [
    "id", "reference", "phone", "language", "channel", "category", "state", "urgency",
    "title", "complaint", "status", "call_back", "source_id", "created_at",
]  # fmt: skip


def _complaint(row):
    return dict(zip(_FIELDS, row)) if row else None


def save(**complaint):
    """Saves a complaint once. The same source_id (one phone call, say) returns the first one."""
    row = {
        "id": str(uuid.uuid4()),
        "status": STATUSES[0],
        "created_at": _now(),
        "source_id": None,
        **complaint,
    }
    row["call_back"] = int(row["call_back"])
    marks = ", ".join("?" * len(_FIELDS))
    insert = f"INSERT INTO complaints ({', '.join(_FIELDS)}) VALUES ({marks}) ON CONFLICT DO NOTHING RETURNING id"
    for _ in range(8):
        row["reference"] = f"{secrets.randbelow(900_000) + 100_000}"
        with _open() as run:
            if run(insert, [row[f] for f in _FIELDS]).fetchone():
                run(
                    "INSERT INTO updates (id, complaint_id, status, note, created_at) VALUES (?, ?, ?, ?, ?)",
                    [str(uuid.uuid4()), row["id"], row["status"], "", row["created_at"]],
                )
                return row
            if row["source_id"]:
                found = run(
                    f"SELECT {', '.join(_FIELDS)} FROM complaints WHERE source_id = ?",
                    [row["source_id"]],
                ).fetchone()
                if found:
                    return _complaint(found)
        # Otherwise another complaint already has this reference. Try a new one.
    raise RuntimeError("Could not find a free reference number")


def find(reference, phone):
    """Needs both, so a guessed reference alone shows nothing."""
    with _open() as run:
        found = _complaint(
            run(
                f"SELECT {', '.join(_FIELDS)} FROM complaints WHERE reference = ? AND phone = ?",
                [reference, phone],
            ).fetchone()
        )
        if found:
            rows = run(
                "SELECT status, note, created_at FROM updates WHERE complaint_id = ? ORDER BY created_at",
                [found["id"]],
            ).fetchall()
            found["updates"] = [dict(zip(["status", "note", "at"], row)) for row in rows]
        return found


def saved_in(call_id):
    """What one call saved, for the page it was made on. Only for an hour, so an old ID is no use."""
    hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="microseconds")
    with _open() as run:
        rows = run(
            f"SELECT {', '.join(_FIELDS)} FROM complaints WHERE source_id IN (?, ?) "
            "AND created_at > ? ORDER BY created_at",
            [call_id, f"{call_id}:2", hour_ago],
        ).fetchall()
        return [_complaint(row) for row in rows]


def latest(phone, most=5):
    """References of someone's newest complaints, for a caller who lost the number."""
    with _open() as run:
        rows = run(
            "SELECT reference FROM complaints WHERE phone = ? ORDER BY created_at DESC LIMIT ?",
            [phone, most],
        ).fetchall()
        return [row[0] for row in rows]


def pile(status=""):
    """The newest 100 complaints for the office desk, and how many have each status."""
    fields = ["id", "reference", "title", "category", "state", "urgency", "status", "call_back", "created_at"]  # fmt: skip
    where, values = ("WHERE status = ?", [status]) if status else ("", [])
    with _open() as run:
        rows = run(
            f"SELECT {', '.join(fields)} FROM complaints {where} ORDER BY created_at DESC LIMIT 100",
            values,
        ).fetchall()
        counts = dict(run("SELECT status, COUNT(*) FROM complaints GROUP BY status").fetchall())
    return {
        "letters": [dict(zip(fields, row)) for row in rows],
        "counts": {name: counts.get(name, 0) for name in STATUSES},
    }


def letter(complaint_id):
    """One complaint with its history and what happened to each call back. For the office only."""
    with _open() as run:
        found = _complaint(
            run(
                f"SELECT {', '.join(_FIELDS)} FROM complaints WHERE id = ?", [complaint_id]
            ).fetchone()
        )
        if found:
            rows = run(
                "SELECT id, status, note, created_at FROM updates WHERE complaint_id = ? "
                "ORDER BY created_at",
                [complaint_id],
            ).fetchall()
            found["updates"] = [dict(zip(["id", "status", "note", "at"], row)) for row in rows]
            for update in found["updates"]:
                rings = run(
                    "SELECT result FROM rings WHERE update_id = ? ORDER BY created_at", [update["id"]]
                ).fetchall()
                update["ring"] = rings[-1][0] if rings else ""
        return found


def change(complaint_id, status, note):
    """Moves a complaint on and keeps the step in its history."""
    with _open() as run:
        run("UPDATE complaints SET status = ? WHERE id = ?", [status, complaint_id])
        run(
            "INSERT INTO updates (id, complaint_id, status, note, created_at) VALUES (?, ?, ?, ?, ?)",
            [str(uuid.uuid4()), complaint_id, status, note, _now()],
        )


def wants_call_back(source_id):
    """The caller said yes to being rung, after their complaint was already saved."""
    with _open() as run:
        run("UPDATE complaints SET call_back = 1 WHERE source_id = ?", [source_id])


def start_ring(update_id, tries=2):
    """Claims one call about this update, or None. Pressing twice can't ring someone twice."""
    while_ago = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="microseconds")
    with _open() as run:
        rings = run(
            "SELECT result, created_at FROM rings WHERE update_id = ?", [update_id]
        ).fetchall()
        busy = any(r == "answered" or (r == "ringing" and at > while_ago) for r, at in rings)
        if busy or len(rings) >= tries:
            return None
        # The try's number is part of the key, so two presses at once claim the same one.
        ring_id = f"{update_id}:{len(rings)}"
        claimed = run(
            "INSERT INTO rings (id, update_id, result, created_at) VALUES (?, ?, 'ringing', ?) "
            "ON CONFLICT DO NOTHING RETURNING id",
            [ring_id, update_id, _now()],
        ).fetchone()
        return ring_id if claimed else None


def rung_about(ring_id):
    """The complaint behind a call back that is going on now."""
    with _open() as run:
        row = run(
            "SELECT updates.complaint_id FROM rings JOIN updates ON updates.id = rings.update_id "
            "WHERE rings.id = ? AND rings.result = 'ringing'",
            [ring_id],
        ).fetchone()
    return letter(row[0]) if row else None


def end_ring(ring_id, result):
    with _open() as run:
        run("UPDATE rings SET result = ? WHERE id = ?", [result, ring_id])


def wake():
    """Neon sleeps when nobody uses it. This makes the first real request quick."""
    with _open() as run:
        run("SELECT 1")


def notes(call_id):
    """What we know so far in a phone call, or None."""
    with _open() as run:
        row = run("SELECT notes FROM calls WHERE call_id = ?", [call_id]).fetchone()
        return json.loads(row[0]) if row else None


def note(call_id, notes):
    """Keeps a call's notes, and clears out those of calls that ended long ago."""
    day_ago = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="microseconds")
    with _open() as run:
        run("DELETE FROM calls WHERE updated_at < ?", [day_ago])
        run(
            "INSERT INTO calls (call_id, notes, updated_at) VALUES (?, ?, ?) ON CONFLICT (call_id) "
            "DO UPDATE SET notes = excluded.notes, updated_at = excluded.updated_at",
            [call_id, json.dumps(notes, ensure_ascii=False), _now()],
        )


def forget(call_id):
    with _open() as run:
        run("DELETE FROM calls WHERE call_id = ?", [call_id])


def new_message(message_id, chat):
    """Claims a WhatsApp message. False if it came before: WhatsApp may repeat one for 7 days."""
    long_ago = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat(timespec="microseconds")
    with _open() as run:
        run("DELETE FROM messages WHERE created_at < ?", [long_ago])
        claimed = run(
            "INSERT INTO messages (id, chat, said, created_at) VALUES (?, ?, '', ?) "
            "ON CONFLICT DO NOTHING RETURNING id",
            [message_id, chat, _now()],
        ).fetchone()
        return bool(claimed)


def queue_message(message_id, said):
    """What was said waits here until the chat gets to it."""
    with _open() as run:
        run(
            "UPDATE messages SET said = ? WHERE id = ?",
            [json.dumps(said, ensure_ascii=False), message_id],
        )


def has_waiting(chat):
    with _open() as run:
        return bool(
            run("SELECT 1 FROM messages WHERE chat = ? AND said <> '' LIMIT 1", [chat]).fetchone()
        )


def take_waiting(chat):
    """Everything waiting in a chat, oldest first. The words are wiped here as they are taken."""
    with _open() as run:
        rows = run(
            "SELECT id, said FROM messages WHERE chat = ? AND said <> '' ORDER BY created_at", [chat]
        ).fetchall()
        for message_id, _ in rows:
            run("UPDATE messages SET said = '' WHERE id = ?", [message_id])
        return [json.loads(said) for _, said in rows]


def keep_sound(sound):
    """Keeps a voice reply until WhatsApp has fetched it. Those over 10 minutes old are removed."""
    while_ago = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(timespec="microseconds")
    sound_id = secrets.token_urlsafe(24)
    with _open() as run:
        run("DELETE FROM sounds WHERE created_at < ?", [while_ago])
        run(
            "INSERT INTO sounds (id, sound, created_at) VALUES (?, ?, ?)",
            [sound_id, base64.b64encode(sound).decode(), _now()],
        )
    return sound_id


def sound(sound_id):
    with _open() as run:
        row = run("SELECT sound FROM sounds WHERE id = ?", [sound_id]).fetchone()
    return base64.b64decode(row[0]) if row else None


def start_turn(chat, seconds):
    """Only one reply at a time in a chat. False if one is being written. Runs out by itself, in
    case the site stops halfway."""
    until = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="microseconds")
    with _open() as run:
        started = run(
            "INSERT INTO turns (chat, until) VALUES (?, ?) ON CONFLICT (chat) "
            "DO UPDATE SET until = excluded.until WHERE turns.until < ? RETURNING chat",
            [chat, until, _now()],
        ).fetchone()
        return bool(started)


def end_turn(chat):
    with _open() as run:
        run("DELETE FROM turns WHERE chat = ?", [chat])


def allow(who, limit, hours=1):
    """Counts one use. False once `who` has reached the limit for the last few hours."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="microseconds")
    with _open() as run:
        used = run("SELECT COUNT(*) FROM hits WHERE who = ? AND at > ?", [who, since]).fetchone()[0]
        if used >= limit:
            return False
        run("INSERT INTO hits (who, at) VALUES (?, ?)", [who, _now()])
        return True
