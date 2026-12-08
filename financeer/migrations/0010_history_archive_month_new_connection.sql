-- 1. Change history keeps the category's name, and no longer holds a foreign
--    key to categories: a category that only undone changes refer to can be
--    deleted, and the Recent changes list still names it.
-- 2. categories.archived_from: the month ('YYYY-MM') a category was archived.
--    Its budget stops counting from that month on; earlier months keep it.
-- 3. connection.new_connection: 1 until the first sync after a brand-new
--    connection, which matches the re-sent history to the existing rows.

CREATE TABLE changes_new (
    id                           INTEGER PRIMARY KEY,
    kind                         TEXT    NOT NULL CHECK (kind IN ('bulk', 'single')),
    made_at                      TEXT    NOT NULL,
    category_id                  INTEGER NOT NULL,
    category_name                TEXT    NOT NULL,
    matching_key                 TEXT,
    created_saved_categorization INTEGER NOT NULL DEFAULT 0,
    previous_saved_category_id   INTEGER,
    transaction_name             TEXT,
    transaction_date             TEXT,
    undone_at                    TEXT
);
INSERT INTO changes_new
SELECT ch.id, ch.kind, ch.made_at, ch.category_id, c.name, ch.matching_key, ch.created_saved_categorization,
       ch.previous_saved_category_id, ch.transaction_name, ch.transaction_date, ch.undone_at
FROM changes ch JOIN categories c ON c.id = ch.category_id;

CREATE TABLE change_prior_states_new (
    change_id                 INTEGER NOT NULL REFERENCES changes_new (id),
    plaid_id                  TEXT    NOT NULL,
    category_id               INTEGER,
    category_set_individually INTEGER NOT NULL,
    PRIMARY KEY (change_id, plaid_id)
);
INSERT INTO change_prior_states_new SELECT change_id, plaid_id, category_id, category_set_individually
FROM change_prior_states;

DROP TABLE change_prior_states;
DROP TABLE changes;
ALTER TABLE changes_new RENAME TO changes;
ALTER TABLE change_prior_states_new RENAME TO change_prior_states;

ALTER TABLE categories ADD COLUMN archived_from TEXT;

ALTER TABLE connection ADD COLUMN new_connection INTEGER NOT NULL DEFAULT 0;
