-- Change history: every category change the owner makes on transactions, so
-- it can be undone. A "bulk" change is "Also apply to the N others like it"
-- (it also creates or changes the saved categorization for matching_key);
-- a "single" change sets a category on one transaction.
-- undone_at stays NULL until the change is undone; undone entries are kept.
CREATE TABLE changes (
    id                         INTEGER PRIMARY KEY,
    kind                       TEXT    NOT NULL CHECK (kind IN ('bulk', 'single')),
    made_at                    TEXT    NOT NULL,
    category_id                INTEGER NOT NULL REFERENCES categories (id),
    -- bulk: the saved categorization's key; whether this change created it,
    -- else the category it had before.
    matching_key               TEXT,
    created_saved_categorization INTEGER NOT NULL DEFAULT 0,
    previous_saved_category_id INTEGER REFERENCES categories (id),
    -- single: the transaction's list name and date when the change was made.
    transaction_name           TEXT,
    transaction_date           TEXT,
    undone_at                  TEXT
);

-- Each transaction a change touched, with its category before the change.
-- plaid_id is not a foreign key: a sync may remove the transaction later.
CREATE TABLE change_prior_states (
    change_id                 INTEGER NOT NULL REFERENCES changes (id),
    plaid_id                  TEXT    NOT NULL,
    category_id               INTEGER REFERENCES categories (id),
    category_set_individually INTEGER NOT NULL,
    PRIMARY KEY (change_id, plaid_id)
);
