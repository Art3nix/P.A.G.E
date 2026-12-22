-- Which modules the owner switched off. A module without a row is on.
CREATE TABLE core_modules (
    name TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1))
) STRICT;
