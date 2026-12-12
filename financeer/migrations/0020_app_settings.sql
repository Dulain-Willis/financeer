-- App settings (ticket #37): a small key-value table for the owner's choices
-- on the Settings page. A missing key means the default (see
-- financeer/app_settings.py). First key: 'funds_layout' = 'table' | 'cards'.
CREATE TABLE app_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
