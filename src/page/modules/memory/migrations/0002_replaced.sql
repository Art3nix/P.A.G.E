-- A fact that is no longer true stays, and points to the one that took its place. Forgetting the new
-- one for good also deletes what it replaced.
ALTER TABLE memory_facts ADD COLUMN replaced_by INTEGER
    REFERENCES memory_facts (id) ON DELETE CASCADE;

-- What the owner said when it was saved, if that may be kept.
ALTER TABLE memory_facts ADD COLUMN said TEXT;

CREATE INDEX memory_facts_by_replacement ON memory_facts (replaced_by);
