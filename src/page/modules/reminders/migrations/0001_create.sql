CREATE TABLE reminders_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL CHECK (text <> ''),
    -- The next time to remind. Something to do without a date has none.
    due_at TEXT,
    repeat TEXT NOT NULL CHECK (repeat IN ('never', 'daily', 'weekdays', 'weekly')),
    -- The owner's local date and time that repeats are counted from, so that nine o'clock stays
    -- nine o'clock when the clocks change.
    starts_local TEXT,
    -- The due time that a message was sent for.
    sent_for TEXT,
    -- The text of a private one is never shown to a cloud model.
    private INTEGER NOT NULL CHECK (private IN (0, 1)),
    created_at TEXT NOT NULL,
    done_at TEXT,
    -- Repeating a request with the same key does not add it twice.
    request_key TEXT UNIQUE,
    CHECK (repeat = 'never' OR due_at IS NOT NULL),
    CHECK ((due_at IS NULL) = (starts_local IS NULL))
) STRICT;

CREATE INDEX reminders_items_open ON reminders_items (due_at) WHERE done_at IS NULL;
