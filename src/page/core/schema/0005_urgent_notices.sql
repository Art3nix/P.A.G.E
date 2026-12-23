-- Whether a message is worth calling the owner for.
ALTER TABLE core_notices ADD COLUMN urgent INTEGER NOT NULL DEFAULT 0 CHECK (urgent IN (0, 1));
