"""Fork: settings-only backup (scripts/export_settings_backup.py)."""
import json
import sqlite3
from contextlib import closing
from xml.etree import ElementTree as ET

import pytest

from app.core.config import settings
from app.infra.database import get_db_connection, init_db
from scripts.export_settings_backup import REDACTED, export_settings_backup


@pytest.fixture
def populated_db(isolated_data_dir):
    init_db()
    with get_db_connection() as conn:
        conn.execute("INSERT INTO subscriptions (id,feed_url,title,slug,description,remove_intros) VALUES "
                     "(1,'https://example.com/a.xml','Alpha','alpha','long text',1),"
                     "(2,'upload:book/my-book','My Book','my-book',NULL,0)")
        for ep_id in (10, 11):
            conn.execute("INSERT INTO episodes (id,subscription_id,guid,title,original_url,status) "
                         "VALUES (?,1,?,?,?, 'completed')", (ep_id, f"g{ep_id}", f"Ep {ep_id}", f"https://e/{ep_id}"))
        conn.execute("INSERT INTO fork_episode_picker (subscription_id,start_episode_id) VALUES (1,11)")
        conn.execute("INSERT INTO fork_exports (episode_id,position,status) VALUES (11,1,'exported'),(10,2,'exported')")
        conn.execute("INSERT INTO fork_settings (key,value) VALUES ('loudness','running')")
        conn.execute("UPDATE app_settings SET gemini_api_key='sk-secret-value' WHERE id=1")
        conn.commit()
    return settings.DB_PATH


def test_backup_holds_snapshot_opml_and_readable_summary(populated_db, tmp_path):
    out = export_settings_backup(populated_db, tmp_path / "settings-1")

    assert sorted(p.name for p in out.iterdir()) == ["podcasts.db", "subscriptions.opml", "summary.json"]
    with closing(sqlite3.connect(out / "podcasts.db")) as snap:
        assert snap.execute("SELECT start_episode_id FROM fork_episode_picker").fetchone() == (11,)

    outlines = ET.parse(out / "subscriptions.opml").getroot().findall("./body/outline")
    assert [(o.get("title"), o.get("xmlUrl")) for o in outlines] == [("Alpha", "https://example.com/a.xml")]

    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["fork_settings"] == {"loudness": "running"}
    assert [p["title"] for p in summary["podcasts"]] == ["Alpha", "My Book"]
    assert "description" not in summary["podcasts"][0]
    assert summary["podcasts"][0]["remove_intros"] == 1
    assert [(s["podcast"], s["episode"]) for s in summary["episode_start_points"]] == [("Alpha", "Ep 11")]
    assert [(x["position"], x["episode"]) for x in summary["openswim_list"]] == [(1, "Ep 11"), (2, "Ep 10")]


def test_summary_redacts_secrets_but_snapshot_keeps_them(populated_db, tmp_path):
    out = export_settings_backup(populated_db, tmp_path / "settings-1")
    text = (out / "summary.json").read_text(encoding="utf-8")
    assert "sk-secret-value" not in text
    assert json.loads(text)["app_settings"][0]["gemini_api_key"] == REDACTED
    with closing(sqlite3.connect(out / "podcasts.db")) as snap:
        assert snap.execute("SELECT gemini_api_key FROM app_settings").fetchone() == ("sk-secret-value",)


def test_refuses_an_existing_output_folder(populated_db, tmp_path):
    (tmp_path / "taken").mkdir()
    with pytest.raises(FileExistsError):
        export_settings_backup(populated_db, tmp_path / "taken")
