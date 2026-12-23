-- The mails of the last two weeks in the inbox, with only the beginning of their text.
CREATE TABLE mail_messages (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    remote_id TEXT NOT NULL UNIQUE,
    sender TEXT NOT NULL,
    address TEXT NOT NULL,
    answer_to TEXT NOT NULL,
    subject TEXT NOT NULL,
    message_id TEXT NOT NULL,
    received_at TEXT NOT NULL,
    newsletter INTEGER NOT NULL CHECK (newsletter IN (0, 1)),
    beginning TEXT NOT NULL,
    unread INTEGER NOT NULL CHECK (unread IN (0, 1))
) STRICT;

CREATE INDEX mail_messages_received_at ON mail_messages (received_at);

-- Words that the owner waits for, such as a name.
CREATE TABLE mail_watches (
    words TEXT PRIMARY KEY COLLATE NOCASE
) STRICT;

-- At most one row: how the last look into the inbox went.
CREATE TABLE mail_status (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    synced_at TEXT,
    tried_at TEXT,
    problem_code TEXT NOT NULL DEFAULT '',
    problem TEXT NOT NULL DEFAULT ''
) STRICT;
