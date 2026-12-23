-- Messages from P.A.G.E to the owner that are not answers, such as reminders.
CREATE TABLE core_notices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    module TEXT NOT NULL,
    -- The same key from the same module is stored only once.
    key TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (module, key)
) STRICT;

-- How far each channel, such as the web page, has delivered them.
CREATE TABLE core_cursors (
    channel TEXT PRIMARY KEY,
    notice_id INTEGER NOT NULL
) STRICT;
