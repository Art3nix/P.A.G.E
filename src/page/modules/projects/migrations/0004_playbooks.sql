-- How the owner wants a kind of work done. Agents follow these texts.
CREATE TABLE projects_playbooks (
    name TEXT PRIMARY KEY COLLATE NOCASE,
    -- For which work it is. Agents see this line of every playbook.
    purpose TEXT NOT NULL,
    text TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
