CREATE TABLE protocols_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
) STRICT;

-- What a protocol does: sentences that P.A.G.E understands without a model, in this order.
CREATE TABLE protocols_steps (
    protocol_id INTEGER NOT NULL REFERENCES protocols_items (id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    sentence TEXT NOT NULL,
    PRIMARY KEY (protocol_id, position)
) STRICT;

-- A few to start with. They can be changed and deleted like all others.
INSERT INTO protocols_items (id, name, description, created_at) VALUES
    (1, 'good morning', 'Weather, appointments, things to do and news', '2026-01-01T00:00:00.000Z'),
    (2, 'good night', 'What tomorrow brings, a backup, and quiet until morning',
        '2026-01-01T00:00:00.000Z'),
    (3, 'deep work', 'No interruptions and a timer for 90 minutes', '2026-01-01T00:00:00.000Z'),
    (4, 'house party', 'Everyone reports: machine, jobs, agents and the world',
        '2026-01-01T00:00:00.000Z'),
    (5, 'welcome home', 'Ends the quiet and says what is still open', '2026-01-01T00:00:00.000Z');

INSERT INTO protocols_steps (protocol_id, position, sentence) VALUES
    (1, 1, 'say Good morning.'),
    (1, 2, 'brief me'),
    (2, 1, 'say Good night. This is what tomorrow brings.'),
    (2, 2, 'what''s on my calendar tomorrow'),
    (2, 3, 'make a backup'),
    (2, 4, 'leave me alone for 8 hours'),
    (3, 1, 'leave me alone for 90 minutes'),
    (3, 2, 'focus for 90 minutes'),
    (4, 1, 'say All hands on deck.'),
    (4, 2, 'system status'),
    (4, 3, 'what are my agents doing'),
    (4, 4, 'what''s the weather'),
    (4, 5, 'what''s in the news'),
    (5, 1, 'say Welcome home.'),
    (5, 2, 'you can talk again'),
    (5, 3, 'show my reminders'),
    (5, 4, 'what are my agents doing');
