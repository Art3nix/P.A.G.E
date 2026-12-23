-- What the owner allowed the advisor to remember.
CREATE TABLE advisor_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('goal', 'value', 'fact')),
    text TEXT NOT NULL CHECK (text <> ''),
    created_at TEXT NOT NULL,
    request_key TEXT UNIQUE
) STRICT;

-- At most one row: the conversation with the advisor that is open now.
CREATE TABLE advisor_talk (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    touched_at TEXT NOT NULL
) STRICT;
