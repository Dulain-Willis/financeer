-- When a transaction was put in its Fund (ISO time to the microsecond, by the
-- app's clock, like the other Funds times). A Fund's history is ordered by
-- when things happened to the Fund: the Funds walk places a transaction no
-- earlier than this, so a charge the owner puts in a Fund after contributing
-- to it comes out of that contribution, however old its date.
-- Set when the transaction's category becomes a Fund (or another Fund), kept
-- while it stays in that Fund, NULL while it is in no Fund.
ALTER TABLE transactions ADD COLUMN fund_assigned_at TEXT;

-- The same, as it was before a change: Undo puts it back with the category.
ALTER TABLE change_prior_states ADD COLUMN fund_assigned_at TEXT;

-- Transactions already in a Fund. One the owner put there (a category change
-- not undone, made on it or on the pending transaction it posted from, that
-- moved it into this Fund) gets the time of the latest such change: changes
-- recorded only seconds, so the end of that second, after every entry the
-- owner made before it. Any other (synced in by a saved categorization, or
-- from before change history) stays NULL: the walk places it as before, at its
-- own time (end of its date, or when first seen if earlier).
UPDATE transactions SET fund_assigned_at = (
    SELECT ch.made_at || '.999999'
    FROM changes ch JOIN change_prior_states p ON p.change_id = ch.id
    WHERE (p.plaid_id = transactions.plaid_id OR p.plaid_id = transactions.pending_plaid_id)
      AND ch.category_id = transactions.category_id
      AND p.category_id IS NOT transactions.category_id
      AND ch.undone_at IS NULL
    ORDER BY ch.id DESC LIMIT 1)
WHERE category_id IN (SELECT id FROM categories WHERE type = 'fund');
