-- The owner's answers to over-target questions (ticket #29).
--
-- When a category change (a refund into a Fund, a charge moved out of one)
-- would take a Fund past its Fund target, the owner is asked first, and their
-- answer is recorded here in the same database transaction as the change.
-- The Funds module's walk reads it at the event where the Fund went past its
-- target:
--   fit    keep the Fund at its target; the rest stays in Available
--   raise  the target rises to take the whole amount
-- An overflow with no answer is held at the target too (and #30 shows a banner).
--
-- event names the overflowing event in the walk: 't<transactions.id>' for a
-- transaction in the Fund, 'e<fund_entries.id>' for a ledger entry. cents is
-- how much past the target the answer was given for: if a later change makes
-- that event go further past the target, the rest has no answer yet.
CREATE TABLE fund_answers (
    id          INTEGER PRIMARY KEY,
    fund_id     INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE,
    event       TEXT    NOT NULL,
    answer      TEXT    NOT NULL CHECK (answer IN ('fit', 'raise')),
    cents       INTEGER NOT NULL CHECK (cents > 0),
    answered_at TEXT    NOT NULL,  -- ISO time, by the app's clock
    UNIQUE (fund_id, event)
);

-- When the app first saw a transaction (sync, by the app's clock). The Funds
-- walk places a transaction at the end of its date, or when it was first seen
-- if that is earlier, so a Fund contribution made after a charge appeared
-- comes after it. NULL for rows synced before this migration: end of their date.
ALTER TABLE transactions ADD COLUMN seen_at TEXT;
