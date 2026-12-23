CREATE TABLE brainstorm_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL CHECK (topic <> ''),
    -- A private session stays with the local model for good.
    private INTEGER NOT NULL CHECK (private IN (0, 1)),
    -- Whether the chat is in this session now.
    active INTEGER NOT NULL CHECK (active IN (0, 1)),
    started_at TEXT NOT NULL,
    touched_at TEXT NOT NULL,
    request_key TEXT UNIQUE
) STRICT;

CREATE UNIQUE INDEX brainstorm_sessions_one_active ON brainstorm_sessions (active) WHERE active = 1;

-- What is worth keeping from a session. Notes are only ever added.
CREATE TABLE brainstorm_notes (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES brainstorm_sessions (id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('note', 'summary')),
    text TEXT NOT NULL CHECK (text <> ''),
    created_at TEXT NOT NULL,
    request_key TEXT UNIQUE
) STRICT;

CREATE INDEX brainstorm_notes_session ON brainstorm_notes (session_id);
