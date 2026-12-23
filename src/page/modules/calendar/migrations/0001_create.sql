-- A copy of the owner's calendar around today. Every sync replaces all of it.
CREATE TABLE calendar_events (
    id INTEGER PRIMARY KEY,
    calendar TEXT NOT NULL,
    title TEXT NOT NULL,
    place TEXT NOT NULL,
    -- 0 if the event is marked as free time.
    busy INTEGER NOT NULL CHECK (busy IN (0, 1)),
    -- An event with times has these two, in UTC.
    starts_at TEXT,
    ends_at TEXT,
    -- An all-day event has these two instead, because a date is the same in every time zone.
    first_day TEXT,
    last_day TEXT,
    CHECK ((starts_at IS NULL) = (ends_at IS NULL)),
    CHECK ((first_day IS NULL) = (last_day IS NULL)),
    CHECK ((starts_at IS NULL) <> (first_day IS NULL))
) STRICT;

CREATE INDEX calendar_events_starts_at ON calendar_events (starts_at);

-- One row: how the last sync went.
CREATE TABLE calendar_status (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    -- The last sync that worked, and the days it covers. Empty if none has.
    synced_at TEXT,
    first_day TEXT,
    last_day TEXT,
    -- What that sync could not read, in words. Empty if nothing.
    gaps TEXT NOT NULL DEFAULT '',
    -- The last try, and what went wrong with it. Empty if nothing.
    tried_at TEXT,
    problem_code TEXT NOT NULL DEFAULT '',
    problem TEXT NOT NULL DEFAULT ''
) STRICT;
