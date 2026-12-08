-- The short starter list of categories the app ships with, so it is usable on
-- day one. The owner can rename, regroup or add to these freely.

INSERT OR IGNORE INTO category_groups (name, position) VALUES
    ('Needs', 1),
    ('Wants', 2);

INSERT OR IGNORE INTO categories (name, type, group_id) VALUES
    ('Paycheck',       'income',   NULL),
    ('Other income',   'income',   NULL),
    ('Rent',           'spending', (SELECT id FROM category_groups WHERE name = 'Needs')),
    ('Groceries',      'spending', (SELECT id FROM category_groups WHERE name = 'Needs')),
    ('Utilities',      'spending', (SELECT id FROM category_groups WHERE name = 'Needs')),
    ('Transportation', 'spending', (SELECT id FROM category_groups WHERE name = 'Needs')),
    ('Medical',        'spending', (SELECT id FROM category_groups WHERE name = 'Needs')),
    ('Dining out',     'spending', (SELECT id FROM category_groups WHERE name = 'Wants')),
    ('Shopping',       'spending', (SELECT id FROM category_groups WHERE name = 'Wants')),
    ('Entertainment',  'spending', (SELECT id FROM category_groups WHERE name = 'Wants')),
    ('Gifts',          'spending', NULL);
