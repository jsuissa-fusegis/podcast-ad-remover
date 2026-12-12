"""Fork: iTunes-style episode picker for a podcast (roadmap P1).

The podcast page lists every episode the feed has published, oldest first by default, and can
hide everything released before the listener's *resume point*:

* the newest-released episode that has ever finished processing for the podcast. This comes from
  ``processing_history``, which retention cleanup never deletes, so it survives the automatic
  deletion of the audio; and
* an optional manual marker ("start the list from this episode"), for shows partly heard elsewhere.

The later of the two (by release date) wins. Episodes with no release date are never hidden.
"""
from __future__ import annotations

from app.infra.database import get_db_connection

ORDERS = {
    # Newest keeps upstream's exact ordering.
    "newest": "pub_date DESC, id DESC",
    # Oldest first; undated episodes go last instead of SQLite's default NULLs-first.
    "oldest": "pub_date IS NULL, pub_date ASC, id ASC",
}


def order_clause(order: str) -> str:
    try:
        return ORDERS[order]
    except KeyError:
        raise ValueError("Unknown episode order") from None


def hide_before_clause(hide_before) -> tuple[str, list]:
    """SQL fragment keeping episodes released on/after ``hide_before`` (and undated ones)."""
    return "(pub_date IS NULL OR pub_date >= ?)", [hide_before]


def _row(row, source):
    if not row:
        return None
    return {"episode_id": row["id"], "title": row["title"], "pub_date": row["pub_date"], "source": source}


def resume_point(subscription_id: int, conn=None) -> dict | None:
    """The effective resume point, or None when nothing has been processed or marked."""
    if conn is None:
        with get_db_connection() as own:
            return resume_point(subscription_id, own)
    processed = conn.execute(
        """
        SELECT e.id, e.title, e.pub_date
        FROM processing_history h JOIN episodes e ON e.id = h.episode_id
        WHERE h.subscription_id = ? AND e.subscription_id = ? AND e.pub_date IS NOT NULL
        ORDER BY e.pub_date DESC, e.id DESC LIMIT 1
        """,
        (subscription_id, subscription_id),
    ).fetchone()
    manual = conn.execute(
        """
        SELECT e.id, e.title, e.pub_date
        FROM fork_episode_picker p JOIN episodes e ON e.id = p.start_episode_id
        WHERE p.subscription_id = ? AND e.subscription_id = ? AND e.pub_date IS NOT NULL
        """,
        (subscription_id, subscription_id),
    ).fetchone()
    candidates = [c for c in (_row(processed, "processed"), _row(manual, "manual")) if c]
    if not candidates:
        return None
    return max(candidates, key=lambda c: (c["pub_date"], c["source"] == "manual"))


def set_start_episode(subscription_id: int, episode_id: int) -> dict | None:
    """Mark ``episode_id`` as the manual start of the list. Raises LookupError for foreign/undated ids."""
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT pub_date FROM episodes WHERE id = ? AND subscription_id = ?",
            (episode_id, subscription_id),
        ).fetchone()
        if row is None:
            raise LookupError("Episode not found for this podcast")
        if row["pub_date"] is None:
            raise LookupError("Episode has no release date")
        conn.execute(
            """
            INSERT INTO fork_episode_picker (subscription_id, start_episode_id, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(subscription_id) DO UPDATE SET
                start_episode_id = excluded.start_episode_id, updated_at = CURRENT_TIMESTAMP
            """,
            (subscription_id, episode_id),
        )
        conn.commit()
        return resume_point(subscription_id, conn)


def clear_start_episode(subscription_id: int) -> dict | None:
    """Remove the manual marker; the processed-history resume point (if any) still applies."""
    with get_db_connection() as conn:
        conn.execute("DELETE FROM fork_episode_picker WHERE subscription_id = ?", (subscription_id,))
        conn.commit()
        return resume_point(subscription_id, conn)
