CREATE TABLE projects_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    goal TEXT NOT NULL,
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    created_at TEXT NOT NULL,
    request_key TEXT UNIQUE
) STRICT;

CREATE TABLE projects_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects_items (id) ON DELETE CASCADE,
    name TEXT NOT NULL COLLATE NOCASE,
    text TEXT NOT NULL,
    -- 1 while it is an agent's work that the owner has not accepted.
    draft INTEGER NOT NULL DEFAULT 0 CHECK (draft IN (0, 1)),
    updated_at TEXT NOT NULL,
    request_key TEXT UNIQUE,
    UNIQUE (project_id, name)
) STRICT;

CREATE TABLE projects_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects_items (id) ON DELETE CASCADE,
    agent TEXT NOT NULL,
    instructions TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('waiting', 'working', 'done', 'failed', 'cancelled')),
    step TEXT NOT NULL DEFAULT '',
    problem TEXT NOT NULL DEFAULT '',
    file_id INTEGER REFERENCES projects_files (id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    -- Who is working on it, and when they last said so. A task whose worker is silent is given up.
    worker TEXT,
    seen_at TEXT,
    -- Set when the model had no room, so that the task waits before it is tried again.
    not_before TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    request_key TEXT UNIQUE
) STRICT;

CREATE INDEX projects_tasks_by_project ON projects_tasks (project_id);
CREATE INDEX projects_tasks_by_file ON projects_tasks (file_id);

-- One agent works at a time, whatever the code does.
CREATE UNIQUE INDEX projects_one_working ON projects_tasks (status) WHERE status = 'working';
