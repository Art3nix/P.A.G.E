-- Folders that the owner lets P.A.G.E read.
CREATE TABLE files_folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    path TEXT NOT NULL UNIQUE,
    -- Whether cloud models may see what is in it.
    shared INTEGER NOT NULL CHECK (shared IN (0, 1)),
    -- When it was last read without a problem.
    read_at TEXT,
    -- Why it could not be read the last time.
    problem TEXT
) STRICT;

-- What is known about each file, to notice changes.
CREATE TABLE files_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folder_id INTEGER NOT NULL REFERENCES files_folders (id),
    name TEXT NOT NULL,
    size INTEGER NOT NULL,
    changed_at TEXT NOT NULL,
    -- Why it holds no passages.
    problem TEXT,
    UNIQUE (folder_id, name)
) STRICT;

-- The text, cut into passages. The rowid is the document's id times 100000 plus the position, so
-- that the passages of one document are found without searching.
CREATE VIRTUAL TABLE files_passages USING fts5 (
    file_name,
    heading,
    text,
    page UNINDEXED,
    line UNINDEXED,
    tokenize = 'porter unicode61 remove_diacritics 2'
);
