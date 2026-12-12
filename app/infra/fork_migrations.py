"""Fork-only formal migrations, kept separate from upstream's list to ease upstream merges.

Each entry is (version, [sql, ...]) and is appended to ``FORMAL_MIGRATIONS`` in
``app/infra/database.py``. Versions carry a ``fork`` marker so they never collide with upstream ids.
All fork migrations must be additive: older (upstream) code simply ignores them.
"""

EPISODE_PICKER_MIGRATION = "20261212_fork_0001_episode_picker"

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
]
