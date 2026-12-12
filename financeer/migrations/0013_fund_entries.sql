-- The fund ledger (ticket #23): what the owner (and later the monthly step) did
-- to a Fund, with the time it happened. A Current fund balance is never
-- stored: the Funds module works it out by walking these entries, and the
-- transactions in the Fund, in time order.
--
-- kind:
--   contribution  a Fund contribution by hand (a new Fund's starting amount too)
--   monthly       a Monthly fund contribution (ticket #32)
--   withdrawal    a Fund withdrawal (the one archiving makes too, ticket #35)
--   target        the Fund target changed to amount_cents (ticket #25)
-- amount_cents is always positive; the kind gives its direction.
-- An Undo right after a contribution or withdrawal deletes its entry.
CREATE TABLE fund_entries (
    id           INTEGER PRIMARY KEY,
    fund_id      INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE,
    kind         TEXT    NOT NULL CHECK (kind IN ('contribution', 'monthly', 'withdrawal', 'target')),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    at           TEXT    NOT NULL  -- ISO time, by the app's clock
);
CREATE INDEX fund_entries_by_time ON fund_entries (at, id);
