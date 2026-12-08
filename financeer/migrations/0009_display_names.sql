-- Display names: a nickname for a matching key, shown on every transaction with
-- that key. Independent of saved categorizations.
CREATE TABLE display_names (
    matching_key TEXT PRIMARY KEY,
    name         TEXT NOT NULL
);
