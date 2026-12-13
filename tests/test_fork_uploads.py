"""Fork: uploading your own files (remove ads, or already clean and straight to the OpenSwim folder)."""
import asyncio
import io
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mutagen.easyid3 import EasyID3
from starlette.middleware.sessions import SessionMiddleware

from app.core import openswim_export as ox
from app.core import uploads
from app.core.config import settings
from app.core.sources import get_source_adapter
from app.infra.database import get_db_connection, init_db
from app.web.auth import require_admin, require_auth
from app.web.openswim import router as openswim_router

ADMIN = SimpleNamespace(id=0, is_admin=True)
FRAME = b"\xff\xfb\x90\x64" + b"\x00" * 413  # MPEG-1 Layer III 128 kbps frame (~26 ms)


def mp3_bytes(seconds=5, **tags) -> bytes:
    """A small valid MP3 (silent frames) with optional ID3 tags."""
    buffer = io.BytesIO(FRAME * int(seconds * 38.28))
    if tags:
        id3 = EasyID3()
        for key, value in tags.items():
            id3[key] = value
        buffer.seek(0)
        id3.save(buffer)
    return buffer.getvalue()


@pytest.fixture
def env(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(settings, "EXPORT_DIR", str(isolated_data_dir / "openswim_ready"))
    monkeypatch.setattr(settings, "EXPORT_ENABLED", True)
    init_db()
    # No FFmpeg needed: copy files as they are.
    ox.save_export_settings({"max_part_minutes": 0, "loudness": "off", "audio_format": "original"})
    return isolated_data_dir


def stage(tmp_path, name, data):
    path = tmp_path / f"in-{name}"
    path.write_bytes(data)
    return uploads.save_stream(io.BytesIO(data).read, name)


def test_save_stream_validates_type_size_and_emptiness(env):
    with pytest.raises(uploads.UploadError, match="unsupported file type"):
        uploads.save_stream(io.BytesIO(b"x").read, "notes.txt")
    with pytest.raises(uploads.UploadError, match="empty"):
        uploads.save_stream(io.BytesIO(b"").read, "a.mp3")
    with pytest.raises(uploads.UploadError, match="upload limit"):
        uploads.save_stream(io.BytesIO(b"x" * 3_000_000).read, "a.mp3", limit=2_000_000)
    assert os.listdir(Path(settings.DATA_DIR) / "uploads-incoming") == []  # nothing left behind


def test_read_metadata_uses_tags_then_filename(env, tmp_path):
    tagged = stage(tmp_path, "x.mp3", mp3_bytes(title="Chapter 3", album="Big Book", tracknumber="3/12"))
    meta = uploads.read_metadata(tagged, "x.mp3")
    assert (meta["title"], meta["album"], meta["track"]) == ("Chapter 3", "Big Book", 3)
    assert 4 < meta["duration"] < 6
    plain = stage(tmp_path, "My_Episode_42.mp3", mp3_bytes())
    assert uploads.read_metadata(plain, "My_Episode_42.mp3")["title"] == "My Episode 42"
    junk = stage(tmp_path, "junk.mp3", b"not audio at all" * 100)
    with pytest.raises(uploads.UploadError, match="not a readable audio file"):
        uploads.read_metadata(junk, "junk.mp3")


def test_sort_uploads_uses_disc_track_then_natural_names():
    items = [{"original_name": n, "track": t, "disc": d} for n, t, d in
             [("Chapter 10.mp3", None, None), ("Chapter 2.mp3", None, None), ("Intro.mp3", None, None)]]
    assert [i["original_name"] for i in uploads.sort_uploads(items)] == ["Chapter 2.mp3", "Chapter 10.mp3", "Intro.mp3"]
    tracked = [{"original_name": "b", "track": 2, "disc": 1}, {"original_name": "a", "track": 1, "disc": 2},
               {"original_name": "c", "track": 1, "disc": 1}]
    assert [i["original_name"] for i in uploads.sort_uploads(tracked)] == ["c", "b", "a"]


def test_upload_show_is_created_once_per_kind_and_name(env):
    first = uploads.upload_subscription("clean", "Big Book", None)
    assert uploads.upload_subscription("clean", "Big Book", None) == first
    assert uploads.upload_subscription("podcast", "Big Book", None) != first
    with get_db_connection() as conn:
        row = conn.execute("SELECT source_type, keep_whole_show, title FROM subscriptions WHERE id=?", (first,)).fetchone()
    assert tuple(row) == ("upload", 1, "Big Book")
    with pytest.raises(uploads.UploadError):
        uploads.upload_subscription("bogus", "x", None)


def test_clean_upload_is_completed_and_exported_in_book_order(env, tmp_path):
    sub = uploads.upload_subscription("clean", "Big Book", None)
    staged = [dict(uploads.read_metadata(p, n), _path=p) for n, p in
              [(n, stage(tmp_path, n, mp3_bytes(title=n.split(".")[0]))) for n in ["Chapter 10.mp3", "Chapter 2.mp3"]]]
    ids = [uploads.add_upload(m["_path"], m, kind="clean", subscription_id=sub, order_index=i)
           for i, m in enumerate(uploads.sort_uploads(staged))]
    with get_db_connection() as conn:
        rows = [dict(r) for r in conn.execute("SELECT id, status, local_filename, publication_pending FROM episodes ORDER BY id")]
    assert [r["status"] for r in rows] == ["completed", "completed"]
    for row in rows:
        assert Path(row["local_filename"]).is_file()
        assert f"episode-{row['id']}/upload/" in row["local_filename"]
    assert ox.sync()["exported"] == 2
    assert sorted(os.listdir(settings.EXPORT_DIR)) == ["001_Big_Book_-_Chapter_2.mp3", "002_Big_Book_-_Chapter_10.mp3"]
    assert ids[0] < ids[1]


def test_podcast_upload_is_queued_and_downloaded_from_storage(env, tmp_path):
    sub = uploads.upload_subscription("podcast", "My Show", None)
    path = stage(tmp_path, "ep.mp3", mp3_bytes(title="Episode 7"))
    episode_id = uploads.add_upload(path, uploads.read_metadata(path, "ep.mp3"), kind="podcast", subscription_id=sub)
    with get_db_connection() as conn:
        ep = conn.execute("SELECT status, original_url, is_manual_download FROM episodes WHERE id=?", (episode_id,)).fetchone()
        job = conn.execute("SELECT status FROM jobs WHERE episode_id=?", (episode_id,)).fetchone()
    assert ep["status"] == "pending" and ep["is_manual_download"] == 1 and job["status"] == "queued"
    adapter = get_source_adapter("upload")
    assert asyncio.run(adapter.discover("upload", "upload://podcast/my-show")).entries == []
    target = tmp_path / "work"
    downloaded = asyncio.run(adapter.download(ep["original_url"], str(target)))
    assert Path(downloaded).read_bytes() == uploads.stored_upload_path(ep["original_url"]).read_bytes()


@pytest.mark.parametrize("reference", ["upload:../../etc/passwd", "upload:/etc/passwd", "upload://clean/x", "https://x/y.mp3"])
def test_stored_upload_path_stays_inside_the_podcasts_folder(env, reference):
    with pytest.raises(ValueError):
        uploads.stored_upload_path(reference)


@pytest.fixture
def client(env):
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-only")
    app.include_router(openswim_router)
    app.dependency_overrides[require_admin] = lambda: ADMIN
    app.dependency_overrides[require_auth] = lambda: ADMIN
    return TestClient(app, raise_server_exceptions=False)


def test_upload_endpoint_clean_files_go_to_the_folder(client):
    files = [("files", ("Chapter 2.mp3", mp3_bytes(album="Big Book", title="Chapter 2"), "audio/mpeg")),
             ("files", ("Chapter 1.mp3", mp3_bytes(album="Big Book", title="Chapter 1"), "audio/mpeg")),
             ("files", ("notes.txt", b"hello", "text/plain"))]
    response = client.post("/api/openswim/uploads", files=files, data={"kind": "clean", "name": ""})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [c["title"] for c in body["created"]] == ["Chapter 1", "Chapter 2"]
    assert len(body["errors"]) == 1 and "notes.txt" in body["errors"][0]
    ox.sync()
    assert sorted(os.listdir(settings.EXPORT_DIR)) == ["001_Big_Book_-_Chapter_1.mp3", "002_Big_Book_-_Chapter_2.mp3"]
    assert os.listdir(Path(settings.DATA_DIR) / "uploads-incoming") == []


def test_upload_endpoint_rejections_and_deletion_removes_the_upload(client):
    assert client.post("/api/openswim/uploads", files=[("files", ("a.mp3", mp3_bytes(), "audio/mpeg"))],
                       data={"kind": "bogus"}).status_code == 422
    bad = client.post("/api/openswim/uploads", files=[("files", ("a.mp3", b"junk" * 50, "audio/mpeg"))],
                      data={"kind": "clean"})
    assert bad.status_code == 422 and "not a readable audio file" in bad.json()["detail"]
    ok = client.post("/api/openswim/uploads", files=[("files", ("a.mp3", mp3_bytes(), "audio/mpeg"))],
                     data={"kind": "clean", "name": "Solo"}).json()
    ox.sync()
    episode_id = ok["created"][0]["episode_id"]
    with get_db_connection() as conn:
        stored = Path(conn.execute("SELECT local_filename FROM episodes WHERE id=?", (episode_id,)).fetchone()[0])
    assert stored.is_file()
    cleared = client.post("/api/openswim/clear", json={"episode_ids": [episode_id], "delete_source": True}).json()
    assert cleared == {"status": "ok", "cleared": 1, "deleted": 1, "renumbered": 0}
    assert not stored.exists() and os.listdir(settings.EXPORT_DIR) == []
