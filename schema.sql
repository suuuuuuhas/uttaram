-- Works on Postgres (Neon) and on the local test file (SQLite).
CREATE TABLE IF NOT EXISTS complaints (
    id          TEXT PRIMARY KEY,
    reference   TEXT NOT NULL UNIQUE,
    phone       TEXT NOT NULL,
    language    TEXT NOT NULL,
    channel     TEXT NOT NULL,
    category    TEXT NOT NULL,
    state       TEXT NOT NULL,
    urgency     TEXT NOT NULL,
    title       TEXT NOT NULL,
    complaint   TEXT NOT NULL,
    status      TEXT NOT NULL,
    call_back   INTEGER NOT NULL,
    source_id   TEXT UNIQUE,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS updates (
    id           TEXT PRIMARY KEY,
    complaint_id TEXT NOT NULL REFERENCES complaints (id) ON DELETE CASCADE,
    status       TEXT NOT NULL,
    note         TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS updates_by_complaint ON updates (complaint_id, created_at);
CREATE TABLE IF NOT EXISTS hits (
    who TEXT NOT NULL,
    at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS hits_by_who ON hits (who, at);
CREATE TABLE IF NOT EXISTS calls (
    call_id    TEXT PRIMARY KEY,
    notes      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rings (
    id           TEXT PRIMARY KEY,
    update_id    TEXT NOT NULL REFERENCES updates (id) ON DELETE CASCADE,
    result       TEXT NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS rings_by_update ON rings (update_id);
CREATE TABLE IF NOT EXISTS messages (
    id         TEXT PRIMARY KEY,
    chat       TEXT NOT NULL,
    said       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_by_chat ON messages (chat, created_at);
CREATE TABLE IF NOT EXISTS sounds (
    id         TEXT PRIMARY KEY,
    sound      TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turns (
    chat  TEXT PRIMARY KEY,
    until TEXT NOT NULL
);
