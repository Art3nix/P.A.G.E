-- Long jobs that the owner wants to follow, by the log file that each one writes.
CREATE TABLE machine_watches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    file TEXT NOT NULL,
    -- A regular expression whose first group is how far the job is.
    pattern TEXT NOT NULL,
    total REAL NOT NULL CHECK (total > 0),
    -- Text in the log that means the end. Empty if reaching the total is the end.
    done TEXT NOT NULL,
    -- Where this run was when it was first seen, to work out its speed.
    first_value REAL,
    first_at TEXT,
    value REAL,
    changed_at TEXT,
    finished_at TEXT
) STRICT;
