-- What went wrong, and what the owner wanted but P.A.G.E could not do.
CREATE TABLE repair_issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('failure', 'wish')),
    -- The same failure, or the same wish, is one issue that is counted.
    key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL CHECK (title <> ''),
    -- For failures: names from the code only, never any text of the owner.
    action TEXT NOT NULL,
    code TEXT NOT NULL,
    file TEXT NOT NULL,
    function TEXT NOT NULL,
    line INTEGER NOT NULL,
    -- A private wish never reaches an agent.
    private INTEGER NOT NULL CHECK (private IN (0, 1)),
    -- Taken from what the owner said, word for word. The owner has to look at it before any agent.
    own_words INTEGER NOT NULL CHECK (own_words IN (0, 1)),
    count INTEGER NOT NULL CHECK (count > 0),
    first_at TEXT NOT NULL,
    last_at TEXT NOT NULL,
    -- Repeating a request with the same key does not count the wish twice.
    request_key TEXT,
    status TEXT NOT NULL
        CHECK (status IN ('open', 'waiting', 'working', 'drafted', 'failed', 'fixed', 'ignored')),
    -- When the owner, or P.A.G.E by itself, last wanted a draft.
    wanted_at TEXT,
    -- When P.A.G.E started on it by itself. It does so only once per issue.
    unasked_at TEXT,
    not_before TEXT,
    worker TEXT,
    worker_until TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    step TEXT NOT NULL DEFAULT '',
    problem TEXT NOT NULL DEFAULT ''
) STRICT;

-- Every draft is kept, so asking again never destroys one.
CREATE TABLE repair_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL REFERENCES repair_issues (id) ON DELETE CASCADE,
    summary TEXT NOT NULL,
    patch TEXT NOT NULL CHECK (patch <> ''),
    created_at TEXT NOT NULL
) STRICT;

CREATE INDEX repair_drafts_issue ON repair_drafts (issue_id);
