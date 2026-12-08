-- What the Connection module needs to know about the bank connection.
ALTER TABLE connection ADD COLUMN institution_name TEXT;  -- the bank's name, from Plaid
-- 1 while Plaid says the bank login expired (ITEM_LOGIN_REQUIRED): the app shows a Reconnect banner.
ALTER TABLE connection ADD COLUMN login_required INTEGER NOT NULL DEFAULT 0 CHECK (login_required IN (0, 1));
