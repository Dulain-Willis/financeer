-- Whether a transaction in a Fund draws from the Fund's money: the owner's
-- answer for a charge from an earlier month put in a Fund ("Pay from this
-- month's <Fund> money" or "Just label it"). 'pay': the Funds walk counts it in
-- the Fund (a charge from the current month gets 'pay' without asking).
-- 'label': it only has the Fund as its category; it counts as ordinary spending
-- in Available. NULL while it is in no Fund, and while an earlier-month charge
-- a sync put in a Fund waits for the owner's answer (it does not draw yet).
-- Set where a category is set (categorization.set_categories), cleared when the
-- category changes.
ALTER TABLE transactions ADD COLUMN fund_answer TEXT CHECK (fund_answer IN ('pay', 'label'));

-- The same, as it was before a change: Undo puts it back with the category.
ALTER TABLE change_prior_states ADD COLUMN fund_answer TEXT;

-- Everything already in a Fund keeps drawing from it, as before this answer
-- existed: no balance changes. So does an Undo back into a Fund.
UPDATE transactions SET fund_answer = 'pay'
WHERE category_id IN (SELECT id FROM categories WHERE type = 'fund');

UPDATE change_prior_states SET fund_answer = 'pay'
WHERE category_id IN (SELECT id FROM categories WHERE type = 'fund');
