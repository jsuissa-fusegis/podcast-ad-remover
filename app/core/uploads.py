"""Fork: add your own audio files (roadmap P6 extra).

Uploaded files are grouped under a show or book name, as a local "podcast" with ``source_type``
'upload' (feed URL ``upload://<kind>/<name-slug>``). Two kinds:

* ``podcast``: an episode with ads. It is queued like a hand-picked episode: the upload source
  adapter "downloads" it by copying the stored file, then the normal pipeline transcribes it, removes
  ads and exports it.
* ``clean``: already ad-free, for example an audiobook. It is stored as a finished episode and goes
  straight into the OpenSwim folder (with the export loudness, format and splitting settings).

The uploaded file is kept in the episode's own storage folder (``<podcasts>/<slug>/episode-<id>/
upload/``), so deleting the episode removes it with everything else. Upload shows keep every episode
(``keep_whole_show``): only you delete them.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Callable

from app.core.artifacts import episode_directory
from app.core.config import settings
from app.core.feed import slugify
from app.core.time_utils import now_utc
from app.infra.database import get_db_connection

logger = logging.getLogger(__name__)

UPLOAD_KINDS = {
    "podcast": ("Remove ads (podcast episode)", "My uploads"),
    "clean": ("Already clean (audiobook): straight to the OpenSwim folder", "Audiobooks"),
}
ALLOWED_EXTENSIONS = {".mp3", ".m4a", ".m4b", ".aac", ".ogg", ".opus", ".wav", ".flac"}
URL_PREFIX = "upload://"
MEDIA_PREFIX = "upload:"


class UploadError(ValueError):
    """An upload was rejected (bad file, bad kind, too large)."""


# --- source adapter -----------------------------------------------------------------------------------

class UploadSourceAdapter:
    """Adapter for upload shows: nothing to discover; "downloading" copies the stored upload."""

    source_types = frozenset({"upload"})

    def resolve(self, url: str):
        raise ValueError("Uploaded files are added on the OpenSwim page, not by URL")

    async def discover(self, source_type: str, canonical_url: str):
        from app.core.sources import SourceDiscovery
        return SourceDiscovery(entries=[])

    async def download(self, media_url: str, episode_dir: str, *,
                       progress_callback: Callable[[int], None] | None = None,
                       cancellation_callback: Callable[[], bool] | None = None) -> str:
        source = stored_upload_path(media_url)
        if not source.is_file():
            raise FileNotFoundError("The uploaded file is no longer available")
        directory = Path(episode_dir)
        directory.mkdir(parents=True, exist_ok=True)
        final_path = directory / "original.mp3"  # the name the pipeline expects; FFmpeg probes the format
        partial = directory / "original.mp3.part"
        await asyncio.to_thread(shutil.copyfile, source, partial)
        os.replace(partial, final_path)
        if progress_callback:
            progress_callback(100)
        return str(final_path)


UPLOAD_SOURCE_ADAPTER = UploadSourceAdapter()


def stored_upload_path(media_url: str) -> Path:
    """Resolve ``upload:<path relative to the podcasts folder>`` safely inside that folder."""
    from app.core.media_storage import safe_path
    if not media_url.startswith(MEDIA_PREFIX) or media_url.startswith(URL_PREFIX):
        raise ValueError("Not an uploaded file reference")
    return safe_path(settings.PODCASTS_DIR, media_url[len(MEDIA_PREFIX):])


# --- metadata -----------------------------------------------------------------------------------------

def _natural_key(text: str):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text or "")]


def read_metadata(path: Path, original_name: str) -> dict:
    """Title, album/artist, track, date and duration from tags, with filename fallbacks."""
    import mutagen
    try:
        audio = mutagen.File(path, easy=True)
    except Exception as exc:  # noqa: BLE001 - mutagen raises many types for junk files
        raise UploadError(f"{original_name}: not a readable audio file ({exc})") from None
    if audio is None or not getattr(audio, "info", None) or not getattr(audio.info, "length", 0):
        raise UploadError(f"{original_name}: not a readable audio file")
    tags = audio.tags or {}

    def tag(name):
        value = tags.get(name) if hasattr(tags, "get") else None
        return str(value[0]).strip() if value else ""

    stem = Path(original_name).stem
    track = tag("tracknumber").split("/")[0]
    disc = tag("discnumber").split("/")[0]
    return {
        "title": tag("title") or re.sub(r"[_]+", " ", stem).strip() or "Untitled",
        "album": tag("album"),
        "artist": tag("artist") or tag("albumartist"),
        "track": int(track) if track.isdigit() else None,
        "disc": int(disc) if disc.isdigit() else None,
        "date": tag("date"),
        "duration": float(audio.info.length),
        "original_name": original_name,
    }


def sort_uploads(items: list[dict]) -> list[dict]:
    """Book/album order: disc, track, then natural filename order (Chapter 2 before Chapter 10)."""
    return sorted(items, key=lambda m: (m.get("disc") or 0, m.get("track") or 0, _natural_key(m["original_name"])))


# --- storage --------------------------------------------------------------------------------------------

def upload_subscription(kind: str, name: str, owner_user_id: int | None) -> int:
    """Find or create the upload show for ``kind`` and ``name``; returns its id."""
    from app.core.models import SubscriptionCreate
    from app.infra.repository import SubscriptionRepository
    if kind not in UPLOAD_KINDS:
        raise UploadError("Unknown upload type")
    name = (name or "").strip()[:120] or UPLOAD_KINDS[kind][1]
    feed_url = f"{URL_PREFIX}{kind}/{slugify(name) or 'uploads'}"
    repo = SubscriptionRepository()
    existing = repo.get_by_url(feed_url)
    if existing:
        if owner_user_id:
            repo.add_to_user_library(owner_user_id, existing.id)
        return existing.id
    slug = repo.available_slug(slugify(f"upload {name}") or "upload", None)
    description = ("Your own uploaded episodes; ads are removed like any podcast." if kind == "podcast"
                   else "Your own ad-free files (audiobooks and similar), exported without processing.")
    created = repo.create(SubscriptionCreate(feed_url=feed_url), name, slug, description=description,
                          retention_limit=0, owner_user_id=owner_user_id, inherit_retention=False,
                          source_type="upload")
    with get_db_connection() as conn:
        conn.execute("UPDATE subscriptions SET keep_whole_show=1, inherit_retention=0 WHERE id=?", (created.id,))
        conn.commit()
    return created.id


def add_upload(temp_path: Path, meta: dict, *, kind: str, subscription_id: int, order_index: int = 0) -> int:
    """Store one validated upload as an episode; returns the episode id.

    ``podcast`` uploads are queued for processing; ``clean`` uploads are completed immediately so the
    export picks them up. ``order_index`` keeps files from one upload in book order.
    """
    ext = Path(meta["original_name"]).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadError(f"{meta['original_name']}: unsupported file type")
    # Stable order within one upload; stored as text in the app's naive-UTC format.
    stamp = (now_utc().replace(microsecond=0) + timedelta(seconds=order_index)).strftime("%Y-%m-%d %H:%M:%S")
    with get_db_connection() as conn:
        sub = conn.execute("SELECT slug FROM subscriptions WHERE id=? AND source_type='upload'", (subscription_id,)).fetchone()
        if not sub:
            raise UploadError("Upload show not found")
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """INSERT INTO episodes (subscription_id, guid, title, pub_date, original_url, duration, description,
                                     status, file_size, discovered_at, is_manual_download)
               VALUES (?, ?, ?, ?, '', ?, ?, 'unprocessed', ?, CURRENT_TIMESTAMP, 1)""",
            (subscription_id, f"upload-{uuid.uuid4().hex}", meta["title"][:500], stamp,
             int(meta["duration"]) or None, f"Uploaded file: {meta['original_name']}", temp_path.stat().st_size),
        )
        episode_id = cursor.lastrowid
        folder = episode_directory(sub["slug"], episode_id) / "upload"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            stored = folder / f"source{ext}"
            shutil.move(str(temp_path), stored)
            relative = stored.resolve().relative_to(Path(settings.PODCASTS_DIR).resolve()).as_posix()
            if kind == "clean":
                conn.execute(
                    """UPDATE episodes SET status='completed', original_url=?, local_filename=?, processed_at=?,
                           processed_at_is_utc=1, publication_pending=0, output_duration=?, progress=100,
                           processing_step='uploaded (no processing)'
                       WHERE id=?""",
                    (f"{MEDIA_PREFIX}{relative}", str(stored), stamp, meta["duration"], episode_id))
            else:
                conn.execute("UPDATE episodes SET original_url=? WHERE id=?", (f"{MEDIA_PREFIX}{relative}", episode_id))
            conn.commit()
        except Exception:
            conn.rollback()
            shutil.rmtree(folder.parent, ignore_errors=True)  # this episode's folder only; the row was rolled back
            raise
    if kind == "podcast":
        from app.infra.repository import EpisodeRepository
        EpisodeRepository().update_status(episode_id, "pending")  # queues the processing job
    return episode_id


def save_stream(read_chunk, original_name: str, limit: int | None = None) -> Path:
    """Write an uploaded stream to an incoming temp file, enforcing the size limit; returns the path."""
    ext = Path(original_name or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadError(f"{original_name}: unsupported file type (use {', '.join(sorted(ALLOWED_EXTENSIONS))})")
    limit = limit or settings.MAX_DOWNLOAD_BYTES
    incoming = Path(settings.DATA_DIR) / "uploads-incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(incoming).free < settings.MIN_FREE_SPACE_BYTES:
        raise UploadError("Not enough free disk space for uploads")
    target = incoming / f"{uuid.uuid4().hex}{ext}"
    total = 0
    try:
        with open(target, "wb") as handle:
            while True:
                chunk = read_chunk(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise UploadError(f"{original_name}: larger than the {limit // 1048576} MB upload limit")
                handle.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    if total == 0:
        target.unlink(missing_ok=True)
        raise UploadError(f"{original_name}: empty file")
    return target
