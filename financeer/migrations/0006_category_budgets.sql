-- Category budgets (ticket #7). A row says: from month `effective_from` on,
-- the category's monthly budget is `amount_cents` (NULL = no budget). The
-- amount for a month is the newest row whose effective_from is not after it,
-- so changing a budget in December leaves November's amount as it was.
CREATE TABLE category_budgets (
    id INTEGER PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    effective_from TEXT NOT NULL,  -- "YYYY-MM"
    amount_cents INTEGER,
    UNIQUE (category_id, effective_from)
);
