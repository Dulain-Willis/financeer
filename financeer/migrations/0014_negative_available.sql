-- "Leave it" on the "Available is negative" banner (ticket #31). A row means
-- the owner chose to leave the current dip of Available below $0 alone, so the
-- banner stays hidden. The Funds module deletes it as soon as it sees
-- Available at or above $0, so a later dip shows the banner again.
CREATE TABLE negative_available_left (
    id INTEGER PRIMARY KEY CHECK (id = 1),  -- at most one dip at a time
    available_cents INTEGER NOT NULL CHECK (available_cents < 0),  -- what the banner said
    at TEXT NOT NULL
);
