-- At most one row: when the daily briefing is sent.
CREATE TABLE briefing_schedule (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    -- Local time of day, such as 07:30.
    at TEXT NOT NULL,
    -- The local date of the last one that was sent, or skipped.
    last_day TEXT NOT NULL
) STRICT;
