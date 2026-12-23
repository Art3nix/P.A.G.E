-- What a change to the owner's calendar needs to know. The next sync fills it in.

-- Where the event is at the calendar service. Empty until then.
ALTER TABLE calendar_events ADD COLUMN address TEXT NOT NULL DEFAULT '';
-- Which repetition this is, by its original start. Empty if the event does not repeat.
ALTER TABLE calendar_events ADD COLUMN occurrence TEXT NOT NULL DEFAULT '';
-- 1 if other people are invited.
ALTER TABLE calendar_events ADD COLUMN guests INTEGER NOT NULL DEFAULT 0 CHECK (guests IN (0, 1));

CREATE INDEX calendar_events_address ON calendar_events (address);

-- The calendars that the last sync found.
CREATE TABLE calendar_sources (
    address TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    writable INTEGER NOT NULL CHECK (writable IN (0, 1))
) STRICT;
