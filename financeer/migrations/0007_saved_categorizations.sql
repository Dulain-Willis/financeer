-- Saved categorizations: transactions with this matching key get this category,
-- unless the owner set a category on the transaction individually.
-- At most one per matching key.
CREATE TABLE saved_categorizations (
    id           INTEGER PRIMARY KEY,
    matching_key TEXT    NOT NULL UNIQUE,
    category_id  INTEGER NOT NULL REFERENCES categories (id)
);
