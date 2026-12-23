-- How many requests each cloud model got on a day, to stay within a free quota.
CREATE TABLE core_usage (
    model TEXT NOT NULL,
    -- The day as the service counts it.
    day TEXT NOT NULL,
    requests INTEGER NOT NULL,
    PRIMARY KEY (model, day)
) STRICT;

-- What a service said about its limits when it refused a request.
CREATE TABLE core_limits (
    model TEXT PRIMARY KEY,
    daily_limit INTEGER,
    blocked_until TEXT NOT NULL
) STRICT;

-- Choices that the owner makes while P.A.G.E runs.
CREATE TABLE core_choices (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
) STRICT;
