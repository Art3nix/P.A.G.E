-- Greetings; this comment has a semicolon to exercise the statement splitter.
CREATE TABLE sample_greetings (
    id INTEGER PRIMARY KEY,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX sample_greetings_created_at ON sample_greetings (created_at);
