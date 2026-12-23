-- Where the owner is, for the weather. At most one row.
CREATE TABLE world_place (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL
) STRICT;

CREATE TABLE world_hours (
    at TEXT PRIMARY KEY,
    temperature REAL NOT NULL,
    rain REAL NOT NULL,
    gusts REAL NOT NULL,
    code INTEGER NOT NULL
) STRICT;

CREATE TABLE world_feeds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    -- Why the last visit failed, or empty.
    problem TEXT NOT NULL DEFAULT ''
) STRICT;

CREATE TABLE world_headlines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id INTEGER NOT NULL REFERENCES world_feeds (id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    link TEXT NOT NULL,
    published_at TEXT
) STRICT;

CREATE INDEX world_headlines_by_feed ON world_headlines (feed_id);

INSERT INTO world_feeds (url, name) VALUES
    ('https://www.nasa.gov/feed/', 'NASA'),
    ('https://feeds.bbci.co.uk/news/science_and_environment/rss.xml', 'BBC Science'),
    ('https://hnrss.org/frontpage', 'Hacker News');
