CREATE TABLE focus_sessions (
    id INTEGER PRIMARY KEY,
    task TEXT NOT NULL,
    planned_seconds INTEGER NOT NULL CHECK (planned_seconds > 0),
    status TEXT NOT NULL CHECK (status IN ('running', 'paused', 'finished')),
    started_at TEXT NOT NULL,
    -- Seconds worked before the last pause. A running session adds the time since resumed_at.
    worked_seconds INTEGER NOT NULL DEFAULT 0,
    resumed_at TEXT,
    finished_at TEXT,
    -- Repeating a request with the same key does not start a second session.
    request_key TEXT UNIQUE,
    CHECK ((status = 'running') = (resumed_at IS NOT NULL)),
    CHECK ((status = 'finished') = (finished_at IS NOT NULL))
) STRICT;

CREATE INDEX focus_sessions_started_at ON focus_sessions (started_at);

-- At most one session that is not finished, whatever happens at the same moment.
CREATE UNIQUE INDEX focus_sessions_one_open ON focus_sessions ((1)) WHERE status <> 'finished';
