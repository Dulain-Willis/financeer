-- Funds (ticket #22): a third kind of category, next to Income and Spending.
-- SQLite cannot change a CHECK constraint in place, so the categories table is
-- rebuilt (the runner turns foreign keys off around a migration, so nothing that
-- points at a category is touched, and checks them afterwards).
--
-- A Fund keeps its settings on its category row: its Fund target and an
-- optional Monthly fund contribution, in cents. Only a Fund has them, and a
-- Fund never belongs to a category group.

CREATE TABLE categories_new (
    id                   INTEGER PRIMARY KEY,
    name                 TEXT    NOT NULL UNIQUE,
    type                 TEXT    NOT NULL CHECK (type IN ('income', 'spending', 'fund')),
    group_id             INTEGER REFERENCES category_groups (id) ON DELETE SET NULL,  -- Spending only
    archived             INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
    archived_from        TEXT,
    fund_target_cents    INTEGER CHECK (fund_target_cents > 0),
    fund_monthly_cents   INTEGER CHECK (fund_monthly_cents > 0),  -- NULL: no Monthly fund contribution
    CHECK ((type = 'fund') = (fund_target_cents IS NOT NULL)),
    CHECK (type = 'fund' OR fund_monthly_cents IS NULL),
    CHECK (type != 'fund' OR group_id IS NULL)
);
INSERT INTO categories_new (id, name, type, group_id, archived, archived_from)
SELECT id, name, type, group_id, archived, archived_from FROM categories;

DROP TABLE categories;
ALTER TABLE categories_new RENAME TO categories;
