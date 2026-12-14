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
        # These fixtures use stand-in MP3 bytes, so exports are plain copies unless a test opts in.
        conn.execute("INSERT INTO fork_settings (key, value) VALUES ('export.loudness','off'), ('export.audio_format','original')")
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


def test_processor_loop_runs_export_sync_in_the_background():
    source = Path("app/core/processor.py").read_text()
    assert "start_background_sync(self)" in source


def test_background_sync_runs_one_at_a_time(monkeypatch):
    import asyncio
    import threading
    release = threading.Event()
    calls = []

    def slow_sync():
        calls.append(1)
        release.wait(5)

    monkeypatch.setattr(ox, "sync", slow_sync)
    owner = SimpleNamespace()

    async def scenario():
        assert ox.start_background_sync(owner) is True
        await asyncio.sleep(0.05)
        assert ox.start_background_sync(owner) is False  # still running: no second copy
        release.set()
        await owner._openswim_sync_task
        assert ox.start_background_sync(owner) is True
        await owner._openswim_sync_task

    asyncio.run(scenario())
    assert len(calls) == 2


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
    assert "not a writable directory" not in empty.text and library.is_dir()  # fresh install: folder created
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
    assert result == {"status": "ok", "cleared": 1, "deleted": 1, "renumbered": 0}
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


# --- P4: splitting long episodes ----------------------------------------------------------------------

def test_parse_silences_from_ffmpeg_log():
    log = ("[silencedetect @ 0x1] silence_start: -0.01\n[silencedetect @ 0x1] silence_end: 1.5 | silence_duration: 1.5\n"
           "noise\n[silencedetect @ 0x1] silence_start: 140.2\n[silencedetect @ 0x1] silence_end: 143.1 | silence_duration: 2.9\n"
           "[silencedetect @ 0x1] silence_start: 299.0\n")  # unterminated at end of file: ignored
    assert ox.parse_silences(log) == [(0.0, 1.5), (140.2, 143.1)]


def test_plan_split_points():
    hour = 3600
    assert ox.plan_split_points(3000, hour, []) == []           # short enough
    assert ox.plan_split_points(5400, 0, []) == []              # splitting off
    assert ox.plan_split_points(5400, hour, []) == [2700.0]     # 90 min -> 2 x 45, no pauses: ideal point
    silences = [(2600, 2601), (2750, 2753), (2690, 2690.5), (3100, 3110)]  # last is outside the 3-min window
    assert ox.plan_split_points(5400, hour, silences) == [2751.5]          # longest pause near the target
    assert ox.plan_split_points(9000, hour, []) == [3000.0, 6000.0]        # 150 min -> 3 x 50
    points = ox.plan_split_points(4 * hour + 120, hour, [(1000, 1010)])
    assert len(points) == 4 and points == sorted(points)
    # Grace margin: exactly or barely over 2 h stays two parts of ~60 min, not three of 40.
    assert ox.part_count(7200.03, hour) == 2 and ox.part_count(7250, hour) == 2
    assert ox.part_count(7300, hour) == 3 and ox.part_count(3600, hour) == 1 and ox.part_count(3700, hour) == 2
    assert ox.plan_split_points(7200.03, hour, []) == [3600.015]


def test_part_names_sort_with_ten_or_more_parts():
    names = ox.export_names(7, "Show", "Long", ".mp3", 12)
    assert names[0] == "007_Show_-_Long_Part01.mp3" and names[-1] == "007_Show_-_Long_Part12.mp3"
    assert names == sorted(names)
    assert ox.export_names(7, "Show", "Long", ".mp3", 3)[1] == "007_Show_-_Long_Part2.mp3"


def test_unreadable_audio_length_exports_unsplit(library, monkeypatch):
    monkeypatch.setattr(settings, "EXPORT_MAX_PART_MINUTES", 1)
    monkeypatch.setattr(ox, "audio_duration", lambda path: (_ for _ in ()).throw(ValueError("bad header")))
    assert ox.sync()["exported"] == 2
    assert all("_Part" not in name for name in os.listdir(library))


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")


def _tone_with_pauses(path: Path, seconds: int, pauses: list[tuple[float, float]]):
    mute = "*".join(f"not(between(t,{a},{b}))" for a, b in pauses) or "1"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"aevalsrc=exprs='0.4*sin(2*PI*440*t)*{mute}':s=22050:d={seconds}",
                    "-ac", "1", "-c:a", "libmp3lame", "-q:a", "9", str(path)], check=True)


@needs_ffmpeg
def test_long_episode_is_split_at_the_pause_and_rebuilt_when_the_setting_changes(library, monkeypatch):
    source = Path(settings.PODCASTS_DIR) / "cafe/episode-2/attempt-a/processed.mp3"
    # 5 minutes; ideal cut at 150 s; a long pause at 140-143 s beats a short one at 160 s.
    _tone_with_pauses(source, 300, [(140, 143), (160, 160.5)])
    monkeypatch.setattr(settings, "EXPORT_MAX_PART_MINUTES", 3)
    ox.sync()
    files = json.loads(rows()[2]["files"])
    assert files == ["001_Cafe_Talk_History_Now_-_Ep_2_Vikings_Part1.mp3",
                     "001_Cafe_Talk_History_Now_-_Ep_2_Vikings_Part2.mp3"]
    first, second = (library / name for name in files)
    assert abs(ox.audio_duration(first) - 141.5) < 0.5
    assert abs(ox.audio_duration(first) + ox.audio_duration(second) - 300) < 0.5
    assert str(ID3(first)["TIT2"]) == "Ep 2 — Vikings (Part 1 of 2)"
    assert str(ID3(second)["TIT2"]) == "Ep 2 — Vikings (Part 2 of 2)" and str(ID3(second)["TRCK"]) == "1"
    assert rows()[2]["bytes"] == first.stat().st_size + second.stat().st_size
    # Episode 1 (fake bytes, unreadable length) stays whole.
    assert json.loads(rows()[1]["files"]) == ["002_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3"]

    # Reordering renames every part.
    ox.reorder([1, 2])
    assert sorted(os.listdir(library)) == ["001_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3",
                                           "002_Cafe_Talk_History_Now_-_Ep_2_Vikings_Part1.mp3",
                                           "002_Cafe_Talk_History_Now_-_Ep_2_Vikings_Part2.mp3"]
    assert str(ID3(library / "002_Cafe_Talk_History_Now_-_Ep_2_Vikings_Part2.mp3")["TRCK"]) == "2"

    # Turning splitting off and re-exporting replaces the parts with one file at the same number.
    monkeypatch.setattr(settings, "EXPORT_MAX_PART_MINUTES", 0)
    assert ox.reexport_all() == 2
    ox.sync()
    assert sorted(os.listdir(library)) == ["001_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3",
                                           "002_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3"]
    assert abs(ox.audio_duration(library / "002_Cafe_Talk_History_Now_-_Ep_2_Vikings.mp3") - 300) < 0.5


@needs_ffmpeg
def test_split_without_pauses_cuts_at_equal_lengths(library, monkeypatch):
    source = Path(settings.PODCASTS_DIR) / "cafe/episode-2/attempt-a/processed.mp3"
    _tone_with_pauses(source, 400, [])
    monkeypatch.setattr(settings, "EXPORT_MAX_PART_MINUTES", 3)  # 400 s -> 3 parts of ~133 s
    ox.sync()
    parts = [library / name for name in json.loads(rows()[2]["files"])]
    assert len(parts) == 3
    for part in parts:
        assert abs(ox.audio_duration(part) - 133.3) < 1.0


def test_reexport_endpoint_and_page_note(client, library):
    client.post("/api/openswim/sync")
    page = client.get("/openswim").text
    assert 'data-openswim-action="reexport"' in page and 'name="max_part_minutes" min="0" max="600" step="1" value="60"' in page
    response = client.post("/api/openswim/reexport").json()
    assert response["requeued"] == 2 and response["exported"] == 2
    assert sorted(os.listdir(library)) == [V1, R2]



# --- P5: export settings, loudness and format --------------------------------------------------------

def test_export_settings_defaults_and_validation(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(settings, "EXPORT_MAX_PART_MINUTES", 45)
    init_db()
    assert ox.export_settings() == {"max_part_minutes": 45, "loudness": "running", "audio_format": "speech"}
    assert ox.needs_processing(ox.export_settings())
    saved = ox.save_export_settings({"max_part_minutes": "0", "loudness": "standard"})
    assert saved == {"max_part_minutes": 0, "loudness": "standard", "audio_format": "speech"}
    assert ox.export_settings() == saved
    for bad in ({"max_part_minutes": 3}, {"max_part_minutes": 700}, {"max_part_minutes": "x"},
                {"loudness": "loud"}, {"audio_format": "flac"}):
        with pytest.raises(ValueError):
            ox.save_export_settings(bad)
    assert ox.export_settings() == saved
    ox.save_export_settings({"loudness": "off", "audio_format": "original"})
    assert not ox.needs_processing(ox.export_settings())


def test_settings_api_and_page(client, library):
    page = client.get("/openswim").text
    assert 'id="export-settings-form"' in page and 'name="max_part_minutes"' in page
    assert '<option value="off" selected>' in page and '<option value="original" selected>' in page
    response = client.post("/api/openswim/settings", json={"max_part_minutes": 50, "loudness": "running", "audio_format": "speech"})
    assert response.status_code == 200 and response.json()["settings"]["max_part_minutes"] == 50
    assert client.post("/api/openswim/settings", json={"max_part_minutes": 2}).status_code == 422
    page = client.get("/openswim").text
    assert 'value="50"' in page and '<option value="running" selected>' in page and '<option value="speech" selected>' in page


@needs_ffmpeg
def test_running_loudness_and_speech_format(library, tmp_path):
    from mutagen.mp3 import MP3
    quiet = tmp_path / "quiet.mp3"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc=exprs='0.02*sin(2*PI*300*t)*(1+0.8*sin(2*PI*0.2*t))':s=44100:c=stereo:d=60",
                    "-c:a", "libmp3lame", "-b:a", "192k", str(quiet)], check=True)
    assert ox.measure_loudness(quiet, []) < -30
    out = tmp_path / "out.mp3"
    info = ox.process_audio(quiet, out, {"loudness": "running", "audio_format": "speech", "max_part_minutes": 0})
    assert info["gain_db"] > 10
    assert abs(ox.measure_loudness(out, []) - (-14)) < 1.5
    audio = MP3(out).info
    assert audio.channels == 1 and audio.bitrate == 96000 and abs(audio.length - 60) < 0.5

    standard = tmp_path / "standard.mp3"
    ox.process_audio(quiet, standard, {"loudness": "standard", "audio_format": "stereo", "max_part_minutes": 0})
    assert abs(ox.measure_loudness(standard, []) - (-16)) < 1.5
    assert MP3(standard).info.channels == 2 and MP3(standard).info.bitrate == 128000


def _loudness_stats(path):
    """(integrated LUFS, loudness range LU, true peak dBFS) via FFmpeg ebur128."""
    import re
    log = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                          "ebur128=framelog=quiet:peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
    last = lambda pattern: float(re.findall(pattern, log)[-1])
    return last(r"I:\s+(-?[\d.]+) LUFS"), last(r"LRA:\s+(-?[\d.]+) LU"), last(r"Peak:\s+(-?[\d.]+) dBFS")


@needs_ffmpeg
def test_running_mode_evens_out_dynamics_without_clipping(tmp_path):
    # Speech-like bursts alternating between quiet and loud minutes (a wide loudness range).
    source = tmp_path / "dynamic.mp3"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "aevalsrc=exprs='(0.05+0.6*gt(mod(t,60),30))*sin(2*PI*180*t)*(0.6+0.4*sin(2*PI*3*t))*gt(mod(t,4),0.6)'"
                    ":s=44100:c=stereo:d=180", "-c:a", "libmp3lame", "-b:a", "128k", str(source)], check=True)
    _src_i, src_lra, _ = _loudness_stats(source)
    running, standard = tmp_path / "running.mp3", tmp_path / "standard.mp3"
    ox.process_audio(source, running, {"loudness": "running", "audio_format": "speech", "max_part_minutes": 0})
    ox.process_audio(source, standard, {"loudness": "standard", "audio_format": "speech", "max_part_minutes": 0})
    run_i, run_lra, run_peak = _loudness_stats(running)
    std_i, std_lra, std_peak = _loudness_stats(standard)
    assert abs(run_i - (-14)) < 1.5 and abs(std_i - (-16)) < 1.5
    assert run_lra < std_lra - 3          # compression narrows the gap between quiet and loud passages
    assert std_lra > src_lra - 3          # standard keeps the dynamics
    assert run_peak <= -1.0 and std_peak <= -1.0   # no clipping after mono downmix and MP3 encoding


@needs_ffmpeg
def test_processed_long_episode_is_split_mono_and_tagged(library, monkeypatch):
    from mutagen.mp3 import MP3
    source = Path(settings.PODCASTS_DIR) / "cafe/episode-2/attempt-a/processed.mp3"
    _tone_with_pauses(source, 300, [(140, 143)])
    ox.save_export_settings({"max_part_minutes": 5, "loudness": "running", "audio_format": "compact"})
    monkeypatch.setattr(ox, "MAX_PART_LIMITS", (1, 600))
    with get_db_connection() as conn:  # 3-minute parts for a short test file
        conn.execute("UPDATE fork_settings SET value='3' WHERE key='export.max_part_minutes'")
        conn.commit()
    ox.sync()
    files = [library / name for name in json.loads(rows()[2]["files"])]
    assert [f.name for f in files] == ["001_Cafe_Talk_History_Now_-_Ep_2_Vikings_Part1.mp3",
                                       "001_Cafe_Talk_History_Now_-_Ep_2_Vikings_Part2.mp3"]
    assert abs(ox.audio_duration(files[0]) - 141.5) < 0.6
    for f in files:
        assert MP3(f).info.channels == 1 and MP3(f).info.bitrate == 64000
    assert str(ID3(files[1])["TIT2"]) == "Ep 2 — Vikings (Part 2 of 2)"
    assert not [n for n in os.listdir(library) if n.startswith(".")]  # no work/partial files left


# --- Bulk removal renumbers the rest -------------------------------------------------------------------

def test_reorder_without_a_list_compacts_gaps(library):
    ox.sync()
    ox.clear([2])  # leaves episode 1 at number 002
    assert rows()[1]["position"] == 2
    assert ox.reorder(None)["renamed"] == 1
    assert rows()[1]["position"] == 1
    assert os.listdir(library) == ["001_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3"]


def test_clear_api_renumbers_when_asked(client, library):
    client.post("/api/openswim/sync")
    result = client.post("/api/openswim/clear", json={"episode_ids": [2], "renumber": True}).json()
    assert result == {"status": "ok", "cleared": 1, "deleted": 0, "renumbered": 1}
    assert os.listdir(library) == ["001_Cafe_Talk_History_Now_-_Ep_1_Rome.mp3"]
    # Without renumber the gap stays (upstream-compatible default).
    ox.queue_episode(2); ox.sync()
    client.post("/api/openswim/clear", json={"episode_ids": [1]})
    assert rows()[2]["position"] == 2


def test_page_has_selection_controls(client, library):
    client.post("/api/openswim/sync")
    page = client.get("/openswim").text
    assert 'id="select-all-exports"' in page and page.count('class="export-select') == 2
    assert 'id="selection-bar"' in page and 'data-selection-action="remove"' in page
    assert page.count("data-remove-above=") == 2


def test_page_shows_backup_and_restore_help(client, library):
    import re
    from pathlib import Path

    for html in (client.get("/openswim").text, (client.post("/api/openswim/sync"), client.get("/openswim").text)[1]):
        assert 'id="backup-help"' in html and "Backup and restore" in html
        assert "docker compose up -d --build --force-recreate" in html
        # Every script the help names must exist in the checkout.
        scripts = set(re.findall(r"scripts\\windows\\([\w-]+\.ps1)", html))
        assert {"backup-settings.ps1", "backup-par.ps1"} <= scripts
        root = Path(__file__).resolve().parents[1]
        assert all((root / "scripts" / "windows" / name).is_file() for name in scripts)
