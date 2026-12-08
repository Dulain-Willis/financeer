-- Transactions, the categories they are assigned to, and the bank connection.
-- Money is whole cents in INTEGER columns. Dates are 'YYYY-MM-DD' text.

-- An optional grouping of Spending categories, such as Needs and Wants.
CREATE TABLE category_groups (
    id       INTEGER PRIMARY KEY,
    name     TEXT    NOT NULL UNIQUE,
    position INTEGER NOT NULL DEFAULT 0  -- display order
);

CREATE TABLE categories (
    id       INTEGER PRIMARY KEY,
    name     TEXT    NOT NULL UNIQUE,
    type     TEXT    NOT NULL CHECK (type IN ('income', 'spending')),
    group_id INTEGER REFERENCES category_groups (id) ON DELETE SET NULL,  -- Spending only
    archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1))
);

CREATE TABLE transactions (
    id                     INTEGER PRIMARY KEY,
    -- From Plaid. Sync replaces these when Plaid modifies the transaction.
    plaid_id               TEXT    NOT NULL UNIQUE,
    date                   TEXT    NOT NULL,  -- posted date (the pending date while pending)
    authorized_date        TEXT,
    amount_cents           INTEGER NOT NULL,  -- positive = money in, negative = money out
    name                   TEXT    NOT NULL,  -- Plaid's description of the transaction
    original_description   TEXT,              -- the bank's raw description
    merchant_name          TEXT,              -- Plaid's clean merchant name, when it has one
    suggested_category     TEXT,              -- Plaid's category code, e.g. FOOD_AND_DRINK
    suggested_category_detail TEXT,           -- e.g. FOOD_AND_DRINK_FAST_FOOD
    payment_channel        TEXT,              -- 'online', 'in store' or 'other'
    pending                INTEGER NOT NULL CHECK (pending IN (0, 1)),
    pending_plaid_id       TEXT,              -- on a posted transaction: the pending one it replaced
    matching_key           TEXT    NOT NULL,  -- see financeer/matching.py
    -- The owner's. Sync never overwrites these.
    category_id            INTEGER REFERENCES categories (id),
    category_set_individually INTEGER NOT NULL DEFAULT 0 CHECK (category_set_individually IN (0, 1)),
    note                   TEXT    NOT NULL DEFAULT ''
);
CREATE INDEX transactions_by_date ON transactions (date);
CREATE INDEX transactions_by_matching_key ON transactions (matching_key);

-- The one bank connection (a single row, id = 1).
CREATE TABLE connection (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    access_token    TEXT,                       -- unused while the environment provides one
    sync_cursor     TEXT    NOT NULL DEFAULT '', -- Plaid's cursor after the last successful sync
    last_synced_at  TEXT,                        -- ISO time of the last successful sync
    last_sync_error TEXT                         -- message from the last sync, if it failed
);
INSERT INTO connection (id) VALUES (1);
