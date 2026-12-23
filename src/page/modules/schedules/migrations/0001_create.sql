CREATE TABLE schedules_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    -- A sentence that P.A.G.E understands without a model, such as the name of a protocol.
    sentence TEXT NOT NULL CHECK (sentence <> ''),
    -- Either a rhythm with a local time of day, or an event with an optional word to look for.
    every TEXT CHECK (every IN ('once', 'day', 'weekday', 'weekend', 'monday', 'tuesday',
        'wednesday', 'thursday', 'friday', 'saturday', 'sunday')),
    at TEXT,
    event TEXT,
    about TEXT NOT NULL DEFAULT '',
    -- When it runs next. None for an event, and for one that is over.
    next_at TEXT,
    paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
    -- The sentence of a private one is never shown to a cloud model.
    private INTEGER NOT NULL CHECK (private IN (0, 1)),
    created_at TEXT NOT NULL,
    CHECK ((every IS NULL) = (at IS NULL)),
    CHECK ((every IS NULL) <> (event IS NULL))
) STRICT;

-- The events that a schedule has reacted to already, or that were there before it.
CREATE TABLE schedules_seen (
    schedule_id INTEGER NOT NULL REFERENCES schedules_items (id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    seen_at TEXT NOT NULL,
    PRIMARY KEY (schedule_id, key)
) STRICT;
