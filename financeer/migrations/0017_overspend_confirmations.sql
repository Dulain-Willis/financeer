-- Overspends the owner confirmed in the overspend popup (ticket #27): the
-- transaction, the Fund it took below $0 and by how much. The "overspent
-- without you" notice (#28) is derived from overspends found by the walk that
-- have no confirmation covering them. plaid_id is not a foreign key: a pending
-- transaction's confirmation still covers the posted one (pending_plaid_id).
CREATE TABLE overspend_confirmations (
    id INTEGER PRIMARY KEY,
    plaid_id TEXT NOT NULL,
    fund_id INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE,
    cents INTEGER NOT NULL CHECK (cents > 0),
    at TEXT NOT NULL
);
CREATE INDEX overspend_confirmations_by_transaction ON overspend_confirmations (plaid_id, fund_id);
