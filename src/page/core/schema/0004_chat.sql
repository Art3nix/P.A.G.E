-- The conversation of each channel, one row per question with its answer. Nothing private is in here.
CREATE TABLE core_chat (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    lines TEXT NOT NULL,
    messages TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX core_chat_by_channel ON core_chat (channel, id);
