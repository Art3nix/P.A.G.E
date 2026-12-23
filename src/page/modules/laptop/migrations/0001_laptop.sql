-- What the laptop said about itself the last time it asked for orders. At most one row.
CREATE TABLE laptop_report (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    report TEXT NOT NULL,
    seen_at TEXT NOT NULL
) STRICT;

-- What the laptop should do now. A row is deleted when its result was picked up or came too late.
CREATE TABLE laptop_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    taken_at TEXT,
    worked INTEGER CHECK (worked IN (0, 1)),
    result TEXT,
    CHECK ((worked IS NULL) = (result IS NULL))
) STRICT;
