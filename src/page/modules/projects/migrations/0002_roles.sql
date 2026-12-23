-- Roles that the owner added. The ones that come with P.A.G.E are in the code.
CREATE TABLE projects_roles (
    name TEXT PRIMARY KEY COLLATE NOCASE,
    description TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;
