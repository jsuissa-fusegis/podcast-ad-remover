"""Write a small settings-only backup: no audio, transcripts, artwork or models (fork helper).

The output folder holds:

- ``podcasts.db``: an online, integrity-checked snapshot of the whole database. It holds every
  setting, the podcast list with per-podcast settings, episode state and history, the episode
  picker's start points and the OpenSwim list order. Restore from this file. It also holds the
  provider API keys and login hashes, so keep backups private.
- ``subscriptions.opml``: the original source feeds, importable into PAR or any podcast app.
- ``summary.json``: a readable copy of the settings, podcasts, start points and OpenSwim order,
  with secret values replaced by ``"<redacted>"``. It is for reference, not for restoring.

Usage (inside the container): python scripts/export_settings_backup.py --output /data/backups/x
"""
import argparse
import json
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SECRET_COLUMN = re.compile(r"key|secret|token|password|hash", re.IGNORECASE)
REDACTED = "<redacted>"


def _tables(conn) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _rows(conn, sql: str, params=()) -> list[dict]:
    cursor = conn.execute(sql, params)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _redact(row: dict) -> dict:
    return {name: (REDACTED if value not in (None, "") and SECRET_COLUMN.search(name) else value)
            for name, value in row.items()}


def build_summary(conn) -> dict:
    tables = _tables(conn)
    summary = {"created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if "app_settings" in tables:
        summary["app_settings"] = [_redact(row) for row in _rows(conn, "SELECT * FROM app_settings")]
    if "fork_settings" in tables:
        summary["fork_settings"] = {row["key"]: row["value"]
                                    for row in _rows(conn, "SELECT key, value FROM fork_settings ORDER BY key")}
    if "subscriptions" in tables:
        # Descriptions are long and come back from the feed, so they are left out.
        summary["podcasts"] = [_redact({k: v for k, v in row.items() if k != "description"})
                               for row in _rows(conn, "SELECT * FROM subscriptions ORDER BY title COLLATE NOCASE")]
    if {"fork_episode_picker", "subscriptions", "episodes"} <= tables:
        summary["episode_start_points"] = _rows(conn, """
            SELECT s.id AS podcast_id, s.title AS podcast, e.id AS episode_id, e.guid,
                   e.title AS episode, e.pub_date, p.updated_at
            FROM fork_episode_picker p
            JOIN subscriptions s ON s.id = p.subscription_id
            LEFT JOIN episodes e ON e.id = p.start_episode_id
            ORDER BY s.title COLLATE NOCASE""")
    if {"fork_exports", "episodes"} <= tables:
        summary["openswim_list"] = _rows(conn, """
            SELECT x.position, x.status, e.id AS episode_id, e.guid, e.title AS episode,
                   s.title AS podcast, x.files
            FROM fork_exports x
            JOIN episodes e ON e.id = x.episode_id
            LEFT JOIN subscriptions s ON s.id = e.subscription_id
            WHERE x.cleared_at IS NULL
            ORDER BY x.position IS NULL, x.position, x.id""")
    return summary


def build_opml(conn) -> bytes:
    root = ET.Element("opml", version="2.0")
    ET.SubElement(ET.SubElement(root, "head"), "title").text = "PAR source feeds"
    body = ET.SubElement(root, "body")
    if "subscriptions" in _tables(conn):
        for row in _rows(conn, "SELECT feed_url, title FROM subscriptions ORDER BY title COLLATE NOCASE"):
            url = row["feed_url"] or ""
            if not url.lower().startswith(("http://", "https://")):
                continue  # uploads have no feed to re-subscribe to
            title = row["title"] or url
            ET.SubElement(body, "outline", text=title, title=title, type="rss", xmlUrl=url)
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def export_settings_backup(db_path: str | Path, output_dir: str | Path) -> Path:
    from app.infra.backup import backup_database

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)  # never mix with an earlier backup
    snapshot = backup_database(db_path, output_dir / "podcasts.db")
    # Read the snapshot, not the live database, so all three files describe the same moment.
    # immutable=1 stops SQLite creating -wal/-shm files beside it.
    with closing(sqlite3.connect(snapshot.as_uri() + "?immutable=1", uri=True)) as conn:
        (output_dir / "subscriptions.opml").write_bytes(build_opml(conn))
        (output_dir / "summary.json").write_text(
            json.dumps(build_summary(conn), indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return output_dir


def main():
    from app.core.config import settings

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db-path", type=Path, default=Path(settings.DB_PATH))
    parser.add_argument("--output", type=Path, required=True, help="new folder to create")
    args = parser.parse_args()
    print(export_settings_backup(args.db_path, args.output))


if __name__ == "__main__":
    main()
