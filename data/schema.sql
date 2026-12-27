PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_title TEXT NOT NULL,
    normalized_title TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    notes TEXT
);

CREATE TABLE IF NOT EXISTS store_games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id INTEGER NOT NULL,
    store TEXT NOT NULL,
    store_game_id TEXT NOT NULL,
    raw_title TEXT NOT NULL,
    redemption_platform TEXT,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    first_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (game_id) REFERENCES games(id) ON DELETE RESTRICT,
    UNIQUE(store, store_game_id)
);

CREATE INDEX IF NOT EXISTS idx_store_games_game_id ON store_games(game_id);
CREATE INDEX IF NOT EXISTS idx_store_games_store_active ON store_games(store, is_active);

CREATE TABLE IF NOT EXISTS inventory_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sync_run_id INTEGER NOT NULL,
    store_game_id INTEGER NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT (datetime('now')),
    event_type TEXT NOT NULL CHECK (
        event_type IN ('added', 'reactivated', 'deactivated', 'title_changed')
    ),
    old_value TEXT,
    new_value TEXT,
    FOREIGN KEY (sync_run_id) REFERENCES sync_runs(id) ON DELETE CASCADE,
    FOREIGN KEY (store_game_id) REFERENCES store_games(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_inventory_history_store_game
    ON inventory_history(store_game_id);
CREATE INDEX IF NOT EXISTS idx_inventory_history_sync_run
    ON inventory_history(sync_run_id);
