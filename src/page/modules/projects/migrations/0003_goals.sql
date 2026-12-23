-- Larger goals that several agents work on, one after the other.
CREATE TABLE projects_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects_items (id) ON DELETE CASCADE,
    goal TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'working'
        CHECK (status IN ('working', 'done', 'failed', 'cancelled')),
    -- The steps as JSON, once there is a plan. A review can add some.
    steps TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    finished_at TEXT,
    request_key TEXT UNIQUE
) STRICT;

CREATE INDEX projects_goals_by_project ON projects_goals (project_id);

-- The goal that a task belongs to, if any, and what kind of work it is.
ALTER TABLE projects_tasks ADD COLUMN goal_id INTEGER
    REFERENCES projects_goals (id) ON DELETE CASCADE;
ALTER TABLE projects_tasks ADD COLUMN kind TEXT NOT NULL DEFAULT 'write'
    CHECK (kind IN ('write', 'plan', 'review'));

CREATE INDEX projects_tasks_by_goal ON projects_tasks (goal_id);
