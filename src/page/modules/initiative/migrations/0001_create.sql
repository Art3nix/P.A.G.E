-- What was told already, so that nothing is said twice.
CREATE TABLE initiative_told (
    key TEXT PRIMARY KEY,
    told_at TEXT NOT NULL,
    urgent INTEGER NOT NULL CHECK (urgent IN (0, 1))
) STRICT;

CREATE INDEX initiative_told_by_time ON initiative_told (told_at);

-- When not to speak. Exactly one row.
CREATE TABLE initiative_quiet (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    -- Every night, in the owner's local time.
    from_time TEXT NOT NULL,
    to_time TEXT NOT NULL,
    -- Asked for once, such as "leave me alone for two hours".
    until TEXT
) STRICT;

INSERT INTO initiative_quiet (id, from_time, to_time) VALUES (1, '22:00', '07:30');
