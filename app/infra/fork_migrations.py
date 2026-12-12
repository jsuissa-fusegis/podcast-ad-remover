"""Fork-only formal migrations, kept separate from upstream's list to ease upstream merges.

Each entry is (version, [sql, ...]) and is appended to ``FORMAL_MIGRATIONS`` in
``app/infra/database.py``. Versions carry a ``fork`` marker so they never collide with upstream ids.
All fork migrations must be additive: older (upstream) code simply ignores them.
"""

EPISODE_PICKER_MIGRATION = "20261212_fork_0001_episode_picker"
OPENSWIM_EXPORT_MIGRATION = "20261212_fork_0002_openswim_export"
FORK_SETTINGS_MIGRATION = "20261212_fork_0003_settings"

FORK_MIGRATIONS = [
    (
        # Roadmap P1: optional manual "start the episode list here" marker per podcast.
        # Rollback: the table is unused by upstream code; `DROP TABLE fork_episode_picker` removes it.
        EPISODE_PICKER_MIGRATION,
        [
            """
            CREATE TABLE IF NOT EXISTS fork_episode_picker (
                subscription_id INTEGER PRIMARY KEY,
                start_episode_id INTEGER,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
        ],
    ),
    (
        # Roadmap P2: one row per exported episode (files written to EXPORT_DIR).
        # Rollback: unused by upstream code; `DROP TABLE fork_exports` removes it. Exported files in the
        # export folder are plain copies and can be deleted by hand.
        OPENSWIM_EXPORT_MIGRATION,
        [
            """
            CREATE TABLE IF NOT EXISTS fork_exports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                episode_id INTEGER NOT NULL UNIQUE,
                position INTEGER,
                status TEXT NOT NULL DEFAULT 'pending',
                files TEXT NOT NULL DEFAULT '[]',
                bytes INTEGER,
                duration INTEGER,
                source_processed_at TEXT,
                error TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                exported_at TIMESTAMP,
                cleared_at TIMESTAMP,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_fork_exports_status_position ON fork_exports(status, position)",
        ],
    ),
    (
        # Roadmap P5: fork-only settings edited in the UI (export part length, loudness, audio format).
        # Rollback: unused by upstream code; `DROP TABLE fork_settings` reverts to the .env defaults.
        FORK_SETTINGS_MIGRATION,
        [
            """
            CREATE TABLE IF NOT EXISTS fork_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """,
        ],
    ),
]
