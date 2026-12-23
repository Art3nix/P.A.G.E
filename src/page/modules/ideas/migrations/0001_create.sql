CREATE TABLE ideas_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL CHECK (text <> ''),
    topic TEXT NOT NULL,
    -- A private idea is never shown to a cloud model.
    private INTEGER NOT NULL CHECK (private IN (0, 1)),
    created_at TEXT NOT NULL,
    -- When it was last written to or looked after.
    touched_at TEXT NOT NULL,
    set_aside_at TEXT,
    -- Repeating a request with the same key does not save the idea twice.
    request_key TEXT UNIQUE
) STRICT;

-- Thoughts that were added to an idea later.
CREATE TABLE ideas_notes (
    id INTEGER PRIMARY KEY,
    idea_id INTEGER NOT NULL REFERENCES ideas_items (id) ON DELETE CASCADE,
    text TEXT NOT NULL CHECK (text <> ''),
    created_at TEXT NOT NULL,
    request_key TEXT UNIQUE
) STRICT;

CREATE INDEX ideas_notes_idea ON ideas_notes (idea_id);
