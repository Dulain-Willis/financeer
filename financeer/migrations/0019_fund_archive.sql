-- Archive and restore in the fund ledger (ticket #35). SQLite cannot change a
-- CHECK in place, so fund_entries is rebuilt (ids kept) with two more kinds:
--   archive  the Fund was archived: from here on the walk keeps it at $0 and
--            passes everything through to Available (the withdrawal of its
--            balance is a separate 'withdrawal' entry just before)
--   restore  the Fund was restored: it counts again, starting from $0
-- Those two carry no amount (amount_cents = 0); every other kind is > 0.
-- Ledger and archive events share one id sequence, so their order is kept
-- even when several happen at the same moment.
CREATE TABLE fund_entries_new (
    id           INTEGER PRIMARY KEY,
    fund_id      INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE,
    kind         TEXT    NOT NULL CHECK (kind IN ('contribution', 'monthly', 'withdrawal', 'target',
                                                  'archive', 'restore')),
    amount_cents INTEGER NOT NULL CHECK (CASE WHEN kind IN ('archive', 'restore') THEN amount_cents = 0
                                              ELSE amount_cents > 0 END),
    at           TEXT    NOT NULL  -- ISO time, by the app's clock
);
INSERT INTO fund_entries_new (id, fund_id, kind, amount_cents, at)
    SELECT id, fund_id, kind, amount_cents, at FROM fund_entries;
DROP TABLE fund_entries;
ALTER TABLE fund_entries_new RENAME TO fund_entries;
CREATE INDEX fund_entries_by_time ON fund_entries (at, id);
