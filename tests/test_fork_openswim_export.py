"""Fork roadmap P2: OpenSwim export folder (copies, names, tags, clearing, safety)."""
import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mutagen.id3 import ID3
from starlette.middleware.sessions import SessionMiddleware

from app.core import openswim_export as ox
from app.core.config import settings
from app.infra.database import get_db_connection, init_db
from app.infra.fork_migrations import OPENSWIM_EXPORT_MIGRATION
from app.web.auth import require_admin, require_auth
from app.web.openswim import router as openswim_router

ADMIN = SimpleNamespace(id=91, is_admin=True)
READER = SimpleNamespace(id=92, is_admin=False)
AUDIO = b"\xff\xfb\x90\x00" + b"\x00" * 4096  # stands in for published MP3 bytes


@pytest.fixture
def library(isolated_data_dir, monkeypatch):
    export = isolated_data_dir / "openswim_ready"
    monkeypatch.setattr(settings, "EXPORT_DIR", str(export))
    monkeypatch.setattr(settings, "EXPORT_ENABLED", True)
    init_db()
    with get_db_connection() as conn:
        conn.execute("INSERT INTO users (id,username,password_hash) VALUES (91,'owner','x'), (92,'reader','x')")
        conn.execute("INSERT INTO subscriptions (id,feed_url,title,slug,owner_user_id) VALUES "
                     "(1,'https://example.com/f','Café Talk: History/Now','cafe',91)")
        for ep_id, title, processed, status, pending in [
            (1, "Ep 1: Rome?", "2026-12-01 10:00:00", "completed", 0),
            (2, "Ep 2 — Vikings", "2026-12-01 09:00:00", "completed", 0),   # finished first
            (3, "Ep 3: Not published yet", "2026-12-01 11:00:00", "completed", 1),
            (4, "Ep 4: Unprocessed", None, "unprocessed", 0),
        ]:
            path = None
            if status == "completed":
                folder = Path(settings.PODCASTS_DIR) / "cafe" / f"episode-{ep_id}" / "attempt-a"
                folder.mkdir(parents=True)
                path = folder / "processed.mp3"
                path.write_bytes(AUDIO)
            conn.execute(
                "INSERT INTO episodes (id,subscription_id,guid,title,original_url,status,pub_date,processed_at,"
                "local_filename,publication_pending,duration,output_duration) VALUES (?,1,?,?,?,?,?,?,?,?,3600,3000)",
                (ep_id, f"g{ep_id}", title, f"https://example.com/{ep_id}", status, f"2024-0{ep_id}-01 00:00:00",
                 processed, str(path) if path else None, pending))
        conn.commit()
    return export


def rows():
    with get_db_connection() as conn:
        return {r["episode_id"]: dict(r) for r in conn.execute("SELECT * FROM fork_exports")}


def test_migration_recorded(library):
    with get_db_connection() as conn:
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE version=?", (OPENSWIM_EXPORT_MIGRATION,)).fetchone()


@pytest.mark.parametrize("show,title,part,expected", [
    ("Show", "Title", None, "001_Show_-_Title.mp3"),
    ("Café Talk: History/Now", 'Ep 1: "Rome?" <live>', None, "001_Cafe_Talk_History_Now_-_Ep_1_Rome_live.mp3"),
    ("", "", None, "001_Podcast_-_Episode.mp3"),
    ("Show", "Title", 2, "001_Show_-_Title_Part2.mp3"),
])
def test_export_filename_is_fat32_safe(show, title, part, expected):
    assert ox.export_filename(1, show, title, part=part) == expected


def test_export_filename_is_capped():
    name = ox.export_filename(42, "A" * 300, "B" * 300, part=3)
    assert len(name) <= ox.MAX_NAME_CHARS
    assert name.startswith("042_") and name.endswith("_Part3.mp3")
    assert not any(c in name for c in '\\/:*?"<>|')


def test_sync_exports_published_episodes_in_completion_order_with_tags(library):
    result = ox.sync()
    assert result == {"exported": 2, "failed": 0}
    state = rows()
    assert set(state) == {1, 2}  # unpublished (3) and unprocessed (4) are not exported
    assert state[2]["position"] == 1 and state[1]["position"] == 2
    names = sorted(os.listdir(library))
    assert names == ["001_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3", "002_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3"]
    tags = ID3(library / names[0])
    assert str(tags["TIT2"]) == "Ep 2 — Vikings"
    assert str(tags["TPE1"]) == "Café Talk: History/Now" and str(tags["TALB"]) == "Café Talk: History/Now"
    assert str(tags["TRCK"]) == "1" and str(tags["TCON"]) == "Podcast" and str(tags["TDRC"]) == "2024"
    assert state[2]["duration"] == 3000 and state[2]["bytes"] == os.path.getsize(library / names[0])
    # The published audio is only read, never modified.
    assert (Path(settings.PODCASTS_DIR) / "cafe/episode-2/attempt-a/processed.mp3").read_bytes() == AUDIO
    assert not [n for n in os.listdir(library) if n.startswith(".")]  # no leftover partial files

    assert ox.sync() == {"exported": 0, "failed": 0}  # idempotent


def test_publication_finishing_later_is_exported_next(library):
    ox.sync()
    with get_db_connection() as conn:
        conn.execute("UPDATE episodes SET publication_pending=0 WHERE id=3")
        conn.commit()
    assert ox.sync()["exported"] == 1
    assert rows()[3]["position"] == 3


def test_reprocessed_episode_replaces_its_file_at_the_same_position(library):
    ox.sync()
    with get_db_connection() as conn:
        conn.execute("UPDATE episodes SET processed_at='2026-12-02 00:00:00', title='Ep 1: Rome (fixed)' WHERE id=1")
        conn.commit()
    assert ox.sync()["exported"] == 1
    names = sorted(os.listdir(library))
    assert names == ["001_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3", "002_Cafe_Talk_History_Now_-_Ep_1_Rome_(fixed).mp3"]
    assert rows()[1]["position"] == 2


def test_clear_removes_only_recorded_files_and_is_not_reexported(library):
    ox.sync()
    (library / "my-notes.txt").write_text("keep me")
    assert ox.clear([2]) == [2]
    assert not (library / "001_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3").exists()
    assert rows()[2]["status"] == "cleared"
    assert ox.sync()["exported"] == 0  # cleared stays cleared
    assert ox.clear() == [1]
    assert os.listdir(library) == ["my-notes.txt"]
    # Numbering restarts once the folder has been emptied.
    ox.queue_episode(2)
    ox.sync()
    assert rows()[2]["position"] == 1


def test_clear_refuses_paths_outside_the_folder(library, isolated_data_dir):
    ox.sync()
    outside = isolated_data_dir / "victim.mp3"
    outside.write_bytes(b"x")
    with get_db_connection() as conn:
        conn.execute("UPDATE fork_exports SET files=? WHERE episode_id=1", (json.dumps(["../victim.mp3", ".hidden"]),))
        conn.commit()
    ox.clear([1])
    assert outside.exists()


def test_reprocessing_a_cleared_episode_exports_it_again(library):
    ox.sync()
    ox.clear([1])
    with get_db_connection() as conn:
        conn.execute("UPDATE episodes SET processed_at='2026-12-03 00:00:00' WHERE id=1")
        conn.commit()
    assert ox.sync()["exported"] == 1
    assert rows()[1]["status"] == "exported"


def test_failures_are_recorded_retried_then_left_for_manual_retry(library):
    Path(settings.PODCASTS_DIR, "cafe/episode-1/attempt-a/processed.mp3").unlink()
    for attempt in range(1, ox.MAX_AUTO_ATTEMPTS + 1):
        assert ox.sync()["failed"] == 1
        assert rows()[1]["attempts"] == attempt
    assert ox.sync()["failed"] == 0  # stops retrying automatically
    assert "FileNotFoundError" in rows()[1]["error"]
    Path(settings.PODCASTS_DIR, "cafe/episode-1/attempt-a/processed.mp3").write_bytes(AUDIO)
    assert ox.retry_failed() == 1
    assert ox.sync()["exported"] == 1 and rows()[1]["status"] == "exported"


@pytest.mark.parametrize("target", ["data", "podcasts", "inside-podcasts", "parent-of-data"])
def test_unsafe_export_folders_are_refused(library, isolated_data_dir, monkeypatch, target):
    paths = {"data": isolated_data_dir, "podcasts": Path(settings.PODCASTS_DIR),
             "inside-podcasts": Path(settings.PODCASTS_DIR) / "export", "parent-of-data": isolated_data_dir.parent}
    monkeypatch.setattr(settings, "EXPORT_DIR", str(paths[target]))
    result = ox.sync()
    assert result["exported"] == 0 and result["skipped"]
    assert rows() == {}


def test_disabled_export_does_nothing(library, monkeypatch):
    monkeypatch.setattr(settings, "EXPORT_ENABLED", False)
    assert ox.sync()["skipped"] == "disabled"
    assert not library.exists() or os.listdir(library) == []


def test_queue_episode_rejects_unfinished_episodes(library):
    with pytest.raises(LookupError):
        ox.queue_episode(4)
    with pytest.raises(LookupError):
        ox.queue_episode(999)


def test_processor_loop_runs_export_sync():
    source = Path("app/core/processor.py").read_text()
    assert "from app.core.openswim_export import sync as openswim_sync" in source


# --- HTTP ------------------------------------------------------------------------------------------

@pytest.fixture
def client(library):
    from app.web import router as web
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-only")
    app.include_router(web.router)
    app.include_router(openswim_router)
    app.dependency_overrides[require_admin] = lambda: ADMIN
    app.dependency_overrides[require_auth] = lambda: ADMIN
    test_client = TestClient(app, raise_server_exceptions=False)
    test_client.app_ref = app
    return test_client


def test_page_lists_exports_and_actions(client, library):
    empty = client.get("/openswim")
    assert empty.status_code == 200 and "Nothing exported yet" in empty.text
    assert client.post("/api/openswim/sync").json()["exported"] == 2
    page = client.get("/openswim")
    assert page.status_code == 200
    html = page.text
    assert "001_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3" in html
    assert html.index("Ep 2 — Vikings") < html.index("Ep 1: Rome?")
    import re
    text = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    assert "2 episodes ready" in text
    assert 'data-openswim-action="clear-all"' in html


def test_api_clear_add_and_permissions(client, library):
    client.post("/api/openswim/sync")
    assert client.post("/api/openswim/clear", json={"episode_ids": [1]}).json()["cleared"] == 1
    assert client.post("/api/openswim/episodes/1").json()["exported"] == 1
    assert client.post("/api/openswim/episodes/4").status_code == 422
    assert client.post("/api/openswim/clear", json={"episode_ids": None}).json()["cleared"] == 2
    client.app_ref.dependency_overrides[require_auth] = lambda: READER
    assert client.post("/api/openswim/episodes/1").status_code == 403


def test_openswim_page_javascript(client, library):
    client.post("/api/openswim/sync")
    page = client.get("/openswim")
    result = subprocess.run([shutil.which("node"), "tests/fork_openswim_dom.cjs"], input=page.text,
                            text=True, encoding="utf-8", capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr + result.stdout


def test_clear_with_delete_source_removes_the_apps_audio_but_keeps_history(client, library):
    from app.core.statistics import record_completion
    client.post("/api/openswim/sync")
    with get_db_connection() as conn:
        record_completion(conn, 2)
        conn.commit()
    source = Path(settings.PODCASTS_DIR) / "cafe/episode-2/attempt-a/processed.mp3"
    assert source.exists()
    result = client.post("/api/openswim/clear", json={"episode_ids": [2], "delete_source": True}).json()
    assert result == {"status": "ok", "cleared": 1, "deleted": 1}
    assert not source.exists()
    with get_db_connection() as conn:
        assert conn.execute("SELECT status FROM episodes WHERE id=2").fetchone()[0] == "ignored"
        assert conn.execute("SELECT 1 FROM processing_history WHERE episode_id=2").fetchone()
    # Episode 1 (not cleared) keeps its export and its audio.
    assert (Path(settings.PODCASTS_DIR) / "cafe/episode-1/attempt-a/processed.mp3").exists()
    assert rows()[1]["status"] == "exported"
    # Without delete_source the app's audio stays.
    client.post("/api/openswim/clear", json={"episode_ids": [1]})
    assert (Path(settings.PODCASTS_DIR) / "cafe/episode-1/attempt-a/processed.mp3").exists()


# --- P3: reordering ----------------------------------------------------------------------------------

V1 = "001_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3"
R2 = "002_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3"


def test_reorder_renumbers_files_and_track_tags(library):
    ox.sync()
    assert sorted(os.listdir(library)) == [V1, R2]
    result = ox.reorder([1, 2])
    assert result["episodes"] == 2 and result["renamed"] == 2
    assert sorted(os.listdir(library)) == ["001_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3",
                                           "002_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3"]
    first = ID3(library / "001_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3")
    assert str(first["TIT2"]) == "Ep 1: Rome?" and str(first["TRCK"]) == "1"
    assert str(ID3(library / "002_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3")["TRCK"]) == "2"
    state = rows()
    assert (state[1]["position"], state[2]["position"]) == (1, 2)
    assert json.loads(state[1]["files"]) == ["001_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3"]
    # Saving the same order again renames nothing.
    assert ox.reorder([1, 2])["renamed"] == 0


@pytest.mark.parametrize("ids", [[1], [1, 2, 2], [1, 2, 99], []])
def test_reorder_rejects_a_stale_list(library, ids):
    ox.sync()
    with pytest.raises(ValueError):
        ox.reorder(ids)
    assert sorted(os.listdir(library)) == [V1, R2]


def test_reorder_moves_pending_rows_without_files(library):
    ox.sync()
    ox.queue_episode(3)  # publication still pending, so it waits without a file
    ox.reorder([3, 2, 1])
    state = rows()
    assert (state[3]["position"], state[2]["position"], state[1]["position"]) == (1, 2, 3)
    assert sorted(os.listdir(library)) == ["002_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3",
                                           "003_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3"]


def test_sync_finishes_a_reorder_interrupted_after_commit(library):
    ox.sync()
    # Crash after phase 1 and the database commit: file parked under its temporary name.
    os.replace(library / R2, library / ".reorder-1-0.tmp")
    with get_db_connection() as conn:
        conn.execute("UPDATE fork_exports SET position=3, files=? WHERE episode_id=1",
                     (json.dumps(["003_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3"]),))
        conn.commit()
    ox.sync()
    assert sorted(os.listdir(library)) == [V1, "003_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3"]
    assert str(ID3(library / "003_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3")["TRCK"]) == "3"


def test_sync_restores_a_reorder_interrupted_before_commit(library):
    ox.sync()
    os.replace(library / R2, library / ".reorder-1-0.tmp")  # database still has the old name
    ox.sync()
    assert sorted(os.listdir(library)) == [V1, R2]


def test_order_api_and_page(client, library):
    client.post("/api/openswim/sync")
    page = client.get("/openswim").text
    assert 'id="openswim-rows"' in page and 'data-order-sort="interleave"' in page
    assert "scripts\\windows\\copy-to-openswim.ps1" in page
    response = client.post("/api/openswim/order", json={"episode_ids": [1, 2]})
    assert response.status_code == 200 and response.json()["renamed"] == 2
    assert client.post("/api/openswim/order", json={"episode_ids": [1]}).status_code == 409
    page = client.get("/openswim").text
    assert page.index("Ep 1: Rome?") < page.index("Ep 2 — Vikings")
