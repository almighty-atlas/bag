-- Wiedervorlage (ADR-0045): an item has a reminder while remind_at is set, and is due once
-- that time has passed. Setting it again replaces it; "Erledigt" clears it. Like pinned_at it
-- is an item column: trash, restore, purge and export treat it like any other.
ALTER TABLE item ADD COLUMN remind_at timestamptz;

-- Due and upcoming reminders of one owner, soonest first; only rows with a reminder.
CREATE INDEX item_reminder_idx ON item (owner_id, remind_at, id)
    WHERE remind_at IS NOT NULL;
