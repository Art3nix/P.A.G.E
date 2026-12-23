-- One subject, like a file of its own. The names and descriptions together are the index.
CREATE TABLE memory_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    -- When to look in here.
    description TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE memory_facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_id INTEGER NOT NULL REFERENCES memory_topics (id) ON DELETE CASCADE,
    text TEXT NOT NULL CHECK (text <> ''),
    -- 1 if the owner approved it as personal. Cloud models never get it.
    private INTEGER NOT NULL DEFAULT 0 CHECK (private IN (0, 1)),
    created_at TEXT NOT NULL,
    -- Set by "undo". The fact is out of use, but can be brought back.
    undone_at TEXT,
    request_key TEXT UNIQUE
) STRICT;

CREATE INDEX memory_facts_by_topic ON memory_facts (topic_id);
