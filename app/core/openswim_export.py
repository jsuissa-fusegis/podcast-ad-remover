"""Fork: copy finished episodes into a flat, numbered OpenSwim folder (roadmap P2).

Every completed, published episode gets a copy in ``EXPORT_DIR`` named
``NNN_Show_-_Episode_Title.mp3``. The name is FAT32-safe, and the copy carries ID3 tags (title,
show, track number, year). The published audio, the feeds and retention are untouched: exporting
only ever *reads* the published file, and failures never affect processing.

State lives in ``fork_exports`` (one row per episode):

* ``pending``: queued for export (new, re-exported after reprocessing, or re-added by hand)
* ``exported``: the files in ``files`` were written to the export folder
* ``failed``: the last attempt failed. Retried automatically up to ``MAX_AUTO_ATTEMPTS``, then manually
* ``cleared``: removed from the folder by the user. Never re-exported automatically, unless the
  episode is processed again.

The app only deletes files it recorded in ``files`` and only inside ``EXPORT_DIR``.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import unicodedata
from pathlib import Path, PurePosixPath

from filelock import FileLock

from app.core.config import settings
from app.infra.database import get_db_connection

logger = logging.getLogger(__name__)

MAX_AUTO_ATTEMPTS = 3
FREE_SPACE_MARGIN_BYTES = 50 * 1024 * 1024
MAX_NAME_CHARS = 100  # whole filename, including "NNN_" and ".mp3"
_INVALID = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


class ExportUnavailable(RuntimeError):
    """The export folder is missing, unsafe or not writable."""


# --- configuration -----------------------------------------------------------------------------

def enabled() -> bool:
    return bool(settings.EXPORT_ENABLED)


def export_dir() -> Path:
    return Path(settings.EXPORT_DIR or os.path.join(settings.DATA_DIR, "openswim_ready"))


def _protected_roots() -> list[Path]:
    data = Path(settings.DATA_DIR)
    roots = [data / "db", Path(settings.PODCASTS_DIR), Path(settings.FEEDS_DIR), Path(settings.ARTWORK_DIR),
             Path(settings.MODELS_DIR), data / "backups", data / "runtimes"]
    if settings.MEDIA_DIR:
        roots.append(Path(settings.MEDIA_DIR))
    return [r.resolve() for r in roots]


def check_export_dir(create: bool = True) -> Path:
    """Return the resolved export folder or raise ExportUnavailable when it is unsafe or unwritable."""
    folder = export_dir()
    if create:
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ExportUnavailable(f"Cannot create export folder {folder}: {exc}") from None
    folder = folder.resolve()
    data = Path(settings.DATA_DIR).resolve()
    if folder == data or data.is_relative_to(folder) or folder == Path(folder.anchor):
        raise ExportUnavailable("The export folder must be a dedicated folder, not the data folder or one of its parents.")
    for root in _protected_roots():
        if folder == root or folder.is_relative_to(root) or root.is_relative_to(folder):
            raise ExportUnavailable(f"The export folder must not overlap application data ({root}).")
    if not folder.is_dir() or not os.access(folder, os.W_OK):
        raise ExportUnavailable(f"The export folder {folder} is not a writable directory.")
    return folder


def _lock() -> FileLock:
    return FileLock(os.path.join(settings.DATA_DIR, ".openswim-export.lock"), timeout=60, thread_local=False)


# --- naming and tags -----------------------------------------------------------------------------

def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    text = _INVALID.sub(" ", text)
    text = re.sub(r"\s+", "_", text.strip())
    text = re.sub(r"_+", "_", text)
    return text.strip("._ ")


def export_filename(position: int, show: str, title: str, part: int | None = None, ext: str = ".mp3",
                    part_width: int = 1) -> str:
    """``NNN_Show_-_Title[_PartN].ext``: ASCII, FAT32-safe, at most MAX_NAME_CHARS characters.

    ``part_width`` zero-pads part numbers (``_Part01``) when an episode has 10+ parts, so names sort.
    """
    prefix = f"{position:03d}_"
    suffix = (f"_Part{part:0{part_width}d}" if part else "") + ext
    show_part, title_part = _clean(show) or "Podcast", _clean(title) or "Episode"
    budget = MAX_NAME_CHARS - len(prefix) - len(suffix)
    show_part = show_part[: max(12, budget // 3)].rstrip("._")
    body = f"{show_part}_-_{title_part}"[:budget].rstrip("._-")
    return f"{prefix}{body}{suffix}"


def write_tags(path: Path, *, title: str, show: str, track: int, year: str | None) -> None:
    """Set ID3v2.3 title/artist/album/track/genre/year, keeping any other existing frames."""
    from mutagen.id3 import ID3, ID3NoHeaderError, TALB, TCON, TDRC, TIT2, TPE1, TRCK
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.setall("TIT2", [TIT2(encoding=3, text=title)])
    tags.setall("TPE1", [TPE1(encoding=3, text=show)])
    tags.setall("TALB", [TALB(encoding=3, text=show)])
    tags.setall("TRCK", [TRCK(encoding=3, text=str(track))])
    tags.setall("TCON", [TCON(encoding=3, text="Podcast")])
    if year:
        tags.setall("TDRC", [TDRC(encoding=3, text=year)])
    tags.save(path, v2_version=3)


def set_track_number(path: Path, track: int) -> None:
    """Update only the ID3 track number (used when the list is reordered)."""
    from mutagen.id3 import ID3, ID3NoHeaderError, TRCK
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.setall("TRCK", [TRCK(encoding=3, text=str(track))])
    tags.save(path, v2_version=3)


def export_names(position: int, show: str, title: str, ext: str, count: int) -> list[str]:
    """Names for an episode's ``count`` files: one plain name, or ``_Part1``.. for split episodes."""
    if count <= 1:
        return [export_filename(position, show, title, ext=ext)]
    width = len(str(count))
    return [export_filename(position, show, title, part=i, ext=ext, part_width=width) for i in range(1, count + 1)]


# --- export settings (roadmap P5) ----------------------------------------------------------------------

AUDIO_FORMATS = {
    # key: (label, LAME arguments, channel layout set inside the filter chain, before the limiter)
    "speech": ("Mono 96 kbps (speech)", ["-ar", "44100", "-b:a", "96k"], "mono"),
    "compact": ("Mono 64 kbps (smaller)", ["-ar", "44100", "-b:a", "64k"], "mono"),
    "stereo": ("Stereo 128 kbps", ["-ar", "44100", "-b:a", "128k"], "stereo"),
    "original": ("Original", None, None),
}
LOUDNESS_MODES = {
    "running": ("Running: -14 LUFS, compressed", -14.0),
    "standard": ("Standard: -16 LUFS", -16.0),
    "off": ("Off", None),
}
MAX_PART_LIMITS = (5, 600)  # minutes, or 0 = never split
# Gentle speech compression, applied after the gain so it acts on normal-level audio: evens out quiet
# and loud voices for noisy surroundings.
COMPRESSOR = "acompressor=threshold=-20dB:ratio=3:attack=5:release=200:knee=4"
# About -2 dBFS with no automatic re-levelling. MP3 encoding can overshoot a -1 dBFS limit (measured
# +0.45 dBFS), so leave more headroom.
LIMITER = "alimiter=limit=0.79:level=0"
MAX_GAIN_DB = 20.0
_INTEGRATED = re.compile(r"I:\s*(-?[\d.]+)\s*LUFS")


def setting_defaults() -> dict:
    return {"max_part_minutes": int(settings.EXPORT_MAX_PART_MINUTES or 0), "loudness": "running",
            "audio_format": "speech"}


def export_settings(conn=None) -> dict:
    """Effective export settings: values saved on the OpenSwim page, else defaults (.env for part length)."""
    if conn is None:
        with get_db_connection() as own:
            return export_settings(own)
    values = setting_defaults()
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='fork_settings'").fetchone():
        for row in conn.execute("SELECT key, value FROM fork_settings WHERE key LIKE 'export.%'"):
            key = row["key"][len("export."):]
            if key == "max_part_minutes":
                try:
                    values[key] = int(row["value"])
                except ValueError:
                    pass
            elif key == "loudness" and row["value"] in LOUDNESS_MODES:
                values[key] = row["value"]
            elif key == "audio_format" and row["value"] in AUDIO_FORMATS:
                values[key] = row["value"]
    return values


def save_export_settings(values: dict) -> dict:
    """Validate and store export settings; raises ValueError with a readable message."""
    current = export_settings()
    if "max_part_minutes" in values:
        try:
            minutes = int(values["max_part_minutes"])
        except (TypeError, ValueError):
            raise ValueError("Part length must be a whole number of minutes") from None
        low, high = MAX_PART_LIMITS
        if minutes != 0 and not low <= minutes <= high:
            raise ValueError(f"Part length must be 0 (never split) or between {low} and {high} minutes")
        current["max_part_minutes"] = minutes
    if "loudness" in values:
        if values["loudness"] not in LOUDNESS_MODES:
            raise ValueError("Unknown loudness option")
        current["loudness"] = values["loudness"]
    if "audio_format" in values:
        if values["audio_format"] not in AUDIO_FORMATS:
            raise ValueError("Unknown audio format")
        current["audio_format"] = values["audio_format"]
    with get_db_connection() as conn:
        for key, value in current.items():
            conn.execute(
                "INSERT INTO fork_settings (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=CURRENT_TIMESTAMP",
                (f"export.{key}", str(value)))
        conn.commit()
    return current


def needs_processing(config: dict) -> bool:
    return config["loudness"] != "off" or config["audio_format"] != "original"


def _run_ffmpeg(command: list[str]):
    """Run FFmpeg at lower CPU priority so exporting never slows transcription much."""
    import subprocess
    kwargs = {"preexec_fn": lambda: os.nice(10)} if os.name == "posix" else {}
    return subprocess.run(command, capture_output=True, text=True, timeout=settings.FFMPEG_TIMEOUT_SECONDS, **kwargs)


def measure_loudness(source: Path, pre_filters: list[str]) -> float:
    """Integrated loudness (LUFS) of ``source`` after ``pre_filters``: one fast decode pass."""
    chain = ",".join([*pre_filters, "ebur128=framelog=quiet"])
    result = _run_ffmpeg(["ffmpeg", "-hide_banner", "-nostats", "-i", str(source), "-map", "0:a:0",
                          "-af", chain, "-f", "null", "-"])
    found = _INTEGRATED.findall(result.stderr)
    if result.returncode != 0 or not found:
        raise RuntimeError(f"Loudness measurement failed: {result.stderr[-300:]}")
    return float(found[-1])


def process_audio(source: Path, destination: Path, config: dict) -> dict:
    """Re-encode ``source`` to MP3 at ``destination`` with the configured loudness and format.

    Loudness is measured instead of using FFmpeg's ``loudnorm`` (about 4x slower here). The chain is:
    channel layout, then the gain to the target, then (running) compression plus a small measured
    correction, then a limiter. Downmixing and limiting come last so peaks can't exceed the ceiling.
    """
    label, codec, layout = AUDIO_FORMATS[config["audio_format"]]
    filters: list[str] = [f"aformat=channel_layouts={layout}"] if layout else []
    info: dict = {}
    target = LOUDNESS_MODES[config["loudness"]][1]
    if target is not None:
        measured = measure_loudness(source, filters)
        gain = 0.0 if measured <= -69 else max(-MAX_GAIN_DB, min(MAX_GAIN_DB, target - measured))  # -70 = silence
        filters.append(f"volume={gain:.2f}dB")
        info = {"measured_lufs": measured, "gain_db": round(gain, 2)}
        if config["loudness"] == "running":
            after = measure_loudness(source, [*filters, COMPRESSOR])
            correction = 0.0 if after <= -69 else max(-10.0, min(10.0, target - after))
            filters += [COMPRESSOR, f"volume={correction:.2f}dB"]
            info["correction_db"] = round(correction, 2)
        filters.append(LIMITER)
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-map", "0:a:0", "-vn"]
    if filters:
        command += ["-af", ",".join(filters)]
    command += ["-c:a", "libmp3lame", *(codec or ["-q:a", "2"]), "-map_metadata", "-1", "-f", "mp3", str(destination)]
    result = _run_ffmpeg(command)
    if result.returncode != 0:
        raise RuntimeError(f"Audio processing failed: {result.stderr[-300:]}")
    return info


# --- splitting long episodes (roadmap P4) --------------------------------------------------------------
#
# Split points come from silence detection on the *finished* (ad-free) file. Complete Timeline gaps are
# not used: their timestamps refer to the source audio before ads were cut out.

SILENCE_NOISE = "-35dB"
SILENCE_MIN_SECONDS = 0.4
MIN_PART_SECONDS = 120
_SILENCE = re.compile(r"silence_(start|end):\s*(-?[\d.]+)")


def audio_duration(path: Path) -> float:
    from mutagen.mp3 import MP3
    return float(MP3(path).info.length)


def parse_silences(ffmpeg_log: str) -> list[tuple[float, float]]:
    """(start, end) pairs from FFmpeg ``silencedetect`` output."""
    silences, start = [], None
    for kind, value in _SILENCE.findall(ffmpeg_log):
        if kind == "start":
            start = max(0.0, float(value))
        elif start is not None:
            silences.append((start, float(value)))
            start = None
    return silences


def part_count(duration: float, max_part_seconds: float) -> int:
    """Fewest equal parts no longer than the maximum, with a small grace margin.

    The grace (2% of the maximum, at most a minute) keeps an episode of exactly or barely over 2 h
    at a 60-minute maximum in two parts instead of three.
    """
    if max_part_seconds <= 0:
        return 1
    grace = min(60.0, 0.02 * max_part_seconds)
    return max(1, math.ceil((duration - grace) / max_part_seconds))


def _search_window(ideal_part_seconds: float) -> float:
    return min(180.0, 0.15 * ideal_part_seconds)


def plan_split_points(duration: float, max_part_seconds: float, silences: list[tuple[float, float]]) -> list[float]:
    """Cut times splitting ``duration`` into equal parts no longer than ``max_part_seconds``.

    Each cut moves to the longest pause within a window around its ideal time (closest wins a tie);
    with no pause there, it cuts at the ideal time.
    """
    count = part_count(duration, max_part_seconds)
    if count <= 1:
        return []
    ideal = duration / count
    window = _search_window(ideal)
    points: list[float] = []
    for k in range(1, count):
        target = k * ideal
        lower = max(target - window, (points[-1] if points else 0.0) + MIN_PART_SECONDS)
        upper = min(target + window, duration - MIN_PART_SECONDS)
        best = None
        for start, end in silences:
            middle = (start + end) / 2
            if lower <= middle <= upper:
                key = (round(end - start, 1), -abs(middle - target))
                if best is None or key > best[0]:
                    best = (key, middle)
        point = best[1] if best else min(max(target, lower), upper)
        points.append(round(point, 3))
    return points


def detect_silences(path: Path, start: float = 0.0, length: float | None = None) -> list[tuple[float, float]]:
    """Pauses in ``path`` (optionally only within ``start``..``start+length``), in absolute seconds."""
    import subprocess
    command = ["ffmpeg", "-hide_banner", "-nostats"]
    if start > 0:
        command += ["-ss", f"{start:.3f}"]
    command += ["-i", str(path)]
    if length is not None:
        command += ["-t", f"{length:.3f}"]
    command += ["-map", "0:a:0", "-af", f"silencedetect=noise={SILENCE_NOISE}:d={SILENCE_MIN_SECONDS}", "-f", "null", "-"]
    result = _run_ffmpeg(command)
    if result.returncode != 0:
        raise RuntimeError(f"Silence detection failed: {result.stderr[-300:]}")
    return [(a + start, b + start) for a, b in parse_silences(result.stderr)]


def split_audio(source: Path, points: list[float], destinations: list[Path]) -> None:
    """Cut ``source`` at ``points`` into ``destinations`` without re-encoding (MP3 frame accuracy)."""
    import subprocess
    bounds = [0.0, *points, None]
    for index, destination in enumerate(destinations):
        start, end = bounds[index], bounds[index + 1]
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.3f}", "-i", str(source)]
        if end is not None:
            command += ["-t", f"{end - start:.3f}"]
        command += ["-map", "0:a:0", "-c", "copy", "-map_metadata", "-1", "-f", "mp3", str(destination)]
        result = _run_ffmpeg(command)
        if result.returncode != 0:
            raise RuntimeError(f"Splitting failed: {result.stderr[-300:]}")


def split_points_for(source: Path, max_part_minutes: int | None = None) -> list[float]:
    """Where to cut ``source`` for export, or [] when it is short enough (or splitting is off)."""
    if max_part_minutes is None:
        max_part_minutes = export_settings()["max_part_minutes"]
    max_part = (max_part_minutes or 0) * 60
    if max_part <= 0 or source.suffix.lower() != ".mp3":
        return []
    try:
        duration = audio_duration(source)
    except Exception as exc:  # noqa: BLE001 - an unreadable header means "export whole", not "fail"
        logger.warning("Cannot read the length of %s, exporting it unsplit: %s", source.name, exc)
        return []
    count = part_count(duration, max_part)
    if count <= 1:
        return []
    # Only decode the audio around each ideal cut, not the whole episode.
    ideal = duration / count
    window = _search_window(ideal)
    silences: list[tuple[float, float]] = []
    for k in range(1, count):
        begin = max(0.0, k * ideal - window)
        silences += detect_silences(source, begin, 2 * window)
    return plan_split_points(duration, max_part, silences)


# --- source audio --------------------------------------------------------------------------------

def published_audio(local_filename: str) -> Path:
    """Resolve an episode's published audio exactly like the audio route does."""
    from app.core.media_storage import resolve
    path = Path(local_filename).resolve()
    root = Path(settings.PODCASTS_DIR).resolve()
    if not path.is_relative_to(root):
        raise FileNotFoundError("Published audio is outside the podcasts folder")
    source = resolve(path.relative_to(root).as_posix())
    if not source.is_file():
        raise FileNotFoundError("Published audio file not found")
    return source


# --- state ---------------------------------------------------------------------------------------

def _files(row) -> list[str]:
    try:
        names = json.loads(row["files"] or "[]")
    except (TypeError, ValueError):
        return []
    return [n for n in names if isinstance(n, str)]


def _owned_path(folder: Path, name: str) -> Path:
    """A recorded export filename as a path directly inside the export folder, or ValueError."""
    if not name or PurePosixPath(name).name != name or "\\" in name or name.startswith("."):
        raise ValueError("Unexpected export filename")
    path = folder / name
    if path.parent != folder:
        raise ValueError("Unexpected export filename")
    return path


def _next_position(conn) -> int:
    row = conn.execute("SELECT MAX(position) FROM fork_exports WHERE status IN ('exported','pending','failed')").fetchone()
    return (row[0] or 0) + 1


def _candidates(conn) -> list:
    """Completed, published episodes needing an export, oldest completion first."""
    return conn.execute(
        """
        SELECT e.id, e.title, e.pub_date, e.processed_at, e.local_filename, e.duration, e.output_duration,
               s.title AS show_title, x.status AS export_status, x.position, x.files, x.attempts
        FROM episodes e
        JOIN subscriptions s ON s.id = e.subscription_id
        LEFT JOIN fork_exports x ON x.episode_id = e.id
        WHERE e.status = 'completed' AND e.local_filename IS NOT NULL
          AND COALESCE(e.publication_pending, 0) = 0
          AND (
                x.id IS NULL
             OR x.status = 'pending'
             OR (x.status = 'failed' AND COALESCE(x.attempts, 0) < ?)
             OR (x.status IN ('exported', 'cleared', 'failed')
                 AND COALESCE(x.source_processed_at, '') != COALESCE(e.processed_at, ''))
          )
        ORDER BY e.processed_at ASC, e.id ASC
        """,
        (MAX_AUTO_ATTEMPTS,),
    ).fetchall()


def _export_one(conn, folder: Path, row) -> None:
    ep_id = row["id"]
    source = published_audio(row["local_filename"])
    position = row["position"] if row["export_status"] in ("exported", "pending", "failed") and row["position"] else _next_position(conn)
    ext = source.suffix.lower() or ".mp3"
    size = source.stat().st_size
    if shutil.disk_usage(folder).free < size + FREE_SPACE_MARGIN_BYTES:
        raise OSError("Not enough free space in the export folder")

    config = export_settings(conn)
    # Cut points come from the original audio (pauses are clearest before loudness processing);
    # re-encoding keeps the timeline, so the same points apply to the processed file.
    points = split_points_for(source, config["max_part_minutes"])
    process = needs_processing(config)
    if process:
        ext = ".mp3"
    count = len(points) + 1
    names = export_names(position, row["show_title"] or "", row["title"] or "", ext, count)
    targets = [_owned_path(folder, name) for name in names]
    temporaries = [folder / f".{name}.partial" for name in names]
    work = folder / f".episode-{ep_id}.work.mp3"
    if process:
        temporaries.append(work)  # cleaned up with the partials
    try:
        audio = source
        if process:
            process_audio(source, work, config)
            audio = work
        if count == 1:
            if process:
                os.replace(work, temporaries[0])
            else:
                shutil.copyfile(source, temporaries[0])
        else:
            split_audio(audio, points, temporaries[:count])
        for part, temporary in enumerate(temporaries[:count], start=1):
            if ext == ".mp3":
                year = (row["pub_date"] or "")[:4] if row["pub_date"] else None
                title = row["title"] or names[0]
                if count > 1:
                    title = f"{title} (Part {part} of {count})"
                write_tags(temporary, title=title, show=row["show_title"] or "Podcast", track=position, year=year)
            with open(temporary, "rb") as handle:
                os.fsync(handle.fileno())
        # Every part is ready: only now replace anything in the folder.
        for temporary, target in zip(temporaries[:count], targets):
            os.replace(temporary, target)
    finally:
        for temporary in temporaries:
            if temporary.exists():
                temporary.unlink()

    # A renamed, re-split or reprocessed episode replaces its previous files at the same position.
    for old in _files(row):
        if old not in names:
            try:
                _owned_path(folder, old).unlink(missing_ok=True)
            except ValueError:
                pass
    conn.execute(
        """
        INSERT INTO fork_exports (episode_id, position, status, files, bytes, duration, source_processed_at,
                                  error, attempts, exported_at, cleared_at, updated_at)
        VALUES (?, ?, 'exported', ?, ?, ?, ?, NULL, 0, CURRENT_TIMESTAMP, NULL, CURRENT_TIMESTAMP)
        ON CONFLICT(episode_id) DO UPDATE SET position=excluded.position, status='exported', files=excluded.files,
            bytes=excluded.bytes, duration=excluded.duration, source_processed_at=excluded.source_processed_at,
            error=NULL, attempts=0, exported_at=CURRENT_TIMESTAMP, cleared_at=NULL, updated_at=CURRENT_TIMESTAMP
        """,
        (ep_id, position, json.dumps(names), sum(os.path.getsize(t) for t in targets),
         int(row["output_duration"] or row["duration"] or 0) or None, row["processed_at"]),
    )


def _record_failure(conn, row, error: str) -> None:
    position = row["position"] if row["position"] and row["export_status"] in ("exported", "pending", "failed") else _next_position(conn)
    conn.execute(
        """
        INSERT INTO fork_exports (episode_id, position, status, files, error, attempts, source_processed_at, updated_at)
        VALUES (?, ?, 'failed', '[]', ?, 1, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(episode_id) DO UPDATE SET status='failed', error=excluded.error, position=excluded.position,
            attempts=COALESCE(fork_exports.attempts, 0) + 1, source_processed_at=excluded.source_processed_at,
            updated_at=CURRENT_TIMESTAMP
        """,
        (row["id"], position, error[:500], row["processed_at"]),
    )


_STALE_TEMPORARY = re.compile(r"^\.(?:.+\.partial|episode-\d+\.work\.mp3)$")
INCOMING_UPLOAD_MAX_AGE_SECONDS = 6 * 3600


def _remove_stale_temporaries(folder: Path) -> int:
    """Delete leftovers from an export or upload that was killed mid-way (crash, restart, power loss).

    Called while holding the export lock, so no export is writing: every ``.*.partial`` or work file
    in the export folder is stale. Incoming uploads are written outside the lock, so only old ones go.
    Only these app-owned temporary name patterns are ever touched.
    """
    import time
    removed = 0
    for path in folder.iterdir():
        if path.is_file() and _STALE_TEMPORARY.match(path.name):
            path.unlink(missing_ok=True)
            removed += 1
    incoming = Path(settings.DATA_DIR) / "uploads-incoming"
    if incoming.is_dir():
        cutoff = time.time() - INCOMING_UPLOAD_MAX_AGE_SECONDS
        for path in incoming.iterdir():
            if path.is_file() and re.fullmatch(r"[0-9a-f]{32}\.[a-z0-9]{2,5}", path.name) and path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
    if removed:
        logger.info("OpenSwim export: removed %s stale temporary file(s)", removed)
    return removed


def sync() -> dict:
    """Export every episode that needs it. Safe to call repeatedly and from several processes."""
    if not enabled():
        return {"exported": 0, "failed": 0, "skipped": "disabled"}
    try:
        folder = check_export_dir()
    except ExportUnavailable as exc:
        logger.warning("OpenSwim export skipped: %s", exc)
        return {"exported": 0, "failed": 0, "skipped": str(exc)}
    exported = failed = 0
    with _lock():
        with get_db_connection() as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='fork_exports'").fetchone():
                return {"exported": 0, "failed": 0, "skipped": "not migrated"}
            _finish_reorder(conn, folder)
            _remove_stale_temporaries(folder)
            for row in _candidates(conn):
                try:
                    _export_one(conn, folder, row)
                    exported += 1
                    logger.info("OpenSwim export: episode %s -> %s", row["id"], export_dir())
                except Exception as exc:  # noqa: BLE001 - never let exporting break processing
                    failed += 1
                    _record_failure(conn, row, f"{type(exc).__name__}: {exc}")
                    logger.warning("OpenSwim export failed for episode %s: %s", row["id"], exc)
                conn.commit()
    return {"exported": exported, "failed": failed}


def start_background_sync(owner) -> bool:
    """Start ``sync()`` in a worker thread unless the previous run on ``owner`` is still going.

    Called from the processor loop; returns True when a new run was started.
    """
    import asyncio
    task = getattr(owner, "_openswim_sync_task", None)
    if task is not None and not task.done():
        return False

    async def run():
        try:
            await asyncio.to_thread(sync)
        except Exception as exc:  # noqa: BLE001 - never let exporting break processing
            logger.warning("OpenSwim export sync failed: %s", exc)

    owner._openswim_sync_task = asyncio.get_running_loop().create_task(run())
    return True


# --- reordering ----------------------------------------------------------------------------------

_REORDER_TEMP = re.compile(r"^\.reorder-(\d+)-(\d+)\.tmp$")


def _reorder_temp(episode_id: int, index: int) -> str:
    return f".reorder-{episode_id}-{index}.tmp"


def _finish_reorder(conn, folder: Path) -> int:
    """Rename any ``.reorder-*`` temporaries to the names the database now records.

    Reordering moves affected files to temporaries, commits the new numbering, then calls this.
    After a crash at any point, calling it again (sync does) completes the job. Returns files renamed.
    """
    renamed = 0
    for temp in sorted(folder.glob(".reorder-*.tmp")):
        match = _REORDER_TEMP.match(temp.name)
        if not match:
            continue
        episode_id, index = int(match.group(1)), int(match.group(2))
        row = conn.execute("SELECT position, files FROM fork_exports WHERE episode_id=?", (episode_id,)).fetchone()
        names = _files(row) if row else []
        if index >= len(names):
            logger.warning("Leaving unexpected reorder temporary %s", temp.name)
            continue
        target = _owned_path(folder, names[index])
        os.replace(temp, target)
        if target.suffix.lower() == ".mp3" and row["position"]:
            try:
                set_track_number(target, row["position"])
            except Exception as exc:  # noqa: BLE001 - a stale tag must not block the rename
                logger.warning("Could not update track number on %s: %s", target.name, exc)
        renamed += 1
    return renamed


def reorder(episode_ids: list[int] | None = None) -> dict:
    """Renumber the export list to the given episode order (1..N) and rename the files to match.

    ``episode_ids`` must list exactly the episodes currently shown on the OpenSwim page; otherwise
    ValueError (the page is stale). With ``None``, the current order is kept and simply compacted to
    001, 002, ... (used after removals). Pending and failed rows only change number.
    """
    ids = None if episode_ids is None else [int(i) for i in episode_ids]
    folder = check_export_dir(create=False)
    with _lock():
        with get_db_connection() as conn:
            _finish_reorder(conn, folder)
            rows = {
                r["episode_id"]: r for r in conn.execute(
                    """
                    SELECT x.*, e.title, s.title AS show_title
                    FROM fork_exports x
                    JOIN episodes e ON e.id = x.episode_id
                    JOIN subscriptions s ON s.id = e.subscription_id
                    WHERE x.status IN ('exported', 'pending', 'failed')
                    """
                )
            }
            if ids is None:
                ids = [r["episode_id"] for r in sorted(rows.values(), key=lambda r: (r["position"] or 0, r["id"]))]
            if len(set(ids)) != len(ids) or set(ids) != set(rows):
                raise ValueError("The export list changed. Reload the page and try again.")
            plan = []
            for position, episode_id in enumerate(ids, start=1):
                row = rows[episode_id]
                old = _files(row)
                ext = Path(old[0]).suffix.lower() if old else ".mp3"
                new = export_names(position, row["show_title"] or "", row["title"] or "", ext, len(old)) if old else []
                plan.append((episode_id, position, old, new))

            # Phase 1: move every file whose name changes out of the way (no collisions possible).
            moved = 0
            for episode_id, _position, old, new in plan:
                if old == new:
                    continue
                for index, name in enumerate(old):
                    source = _owned_path(folder, name)
                    if source.exists():
                        os.replace(source, folder / _reorder_temp(episode_id, index))
                        moved += 1
            # Phase 2: record the new numbering, then rename temporaries to their final names.
            for episode_id, position, _old, new in plan:
                conn.execute("UPDATE fork_exports SET position=?, files=?, updated_at=CURRENT_TIMESTAMP "
                             "WHERE episode_id=?", (position, json.dumps(new), episode_id))
            conn.commit()
            renamed = _finish_reorder(conn, folder)
    return {"episodes": len(plan), "renamed": renamed, "moved": moved}


# --- user actions (web) ----------------------------------------------------------------------------

def list_exports() -> list[dict]:
    """Rows for the OpenSwim page, in position order, with on-disk presence."""
    try:
        folder = check_export_dir(create=False)
    except ExportUnavailable:
        folder = None
    with get_db_connection() as conn:
        rows = conn.execute(
            """
            SELECT x.*, e.title, e.pub_date, s.title AS show_title, s.id AS subscription_id
            FROM fork_exports x
            JOIN episodes e ON e.id = x.episode_id
            JOIN subscriptions s ON s.id = e.subscription_id
            WHERE x.status IN ('exported', 'pending', 'failed')
            ORDER BY x.position ASC, x.id ASC
            """
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["files"] = _files(row)
        item["present"] = bool(folder) and bool(item["files"]) and all(
            (folder / name).is_file() for name in item["files"])
        result.append(item)
    return result


def queue_episode(episode_id: int) -> None:
    """(Re-)add a completed episode to the export folder at the end of the list."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT status, local_filename FROM episodes WHERE id=?", (episode_id,)).fetchone()
        if row is None:
            raise LookupError("Episode not found")
        if row["status"] != "completed" or not row["local_filename"]:
            raise LookupError("Only downloaded, ad-free episodes can be exported")
        existing = conn.execute("SELECT status, position FROM fork_exports WHERE episode_id=?", (episode_id,)).fetchone()
        if existing and existing["status"] in ("exported", "pending"):
            return
        position = existing["position"] if existing and existing["status"] == "failed" else _next_position(conn)
        conn.execute(
            """
            INSERT INTO fork_exports (episode_id, position, status, files, attempts, updated_at)
            VALUES (?, ?, 'pending', '[]', 0, CURRENT_TIMESTAMP)
            ON CONFLICT(episode_id) DO UPDATE SET status='pending', position=excluded.position, attempts=0,
                error=NULL, cleared_at=NULL, updated_at=CURRENT_TIMESTAMP
            """,
            (episode_id, position),
        )
        conn.commit()


def clear(episode_ids: list[int] | None = None) -> list[int]:
    """Delete the app's exported files (all, or for the given episodes) and mark them cleared.

    Only names recorded in ``fork_exports.files`` are removed, and only from the export folder.
    Published audio is not touched here (the web action may also delete it through the processor's
    normal episode deletion). Returns the ids of the episodes cleared.
    """
    folder = check_export_dir(create=False)
    with _lock():
        with get_db_connection() as conn:
            query = "SELECT * FROM fork_exports WHERE status IN ('exported','pending','failed')"
            params: tuple = ()
            if episode_ids is not None:
                if not episode_ids:
                    return []
                query += f" AND episode_id IN ({','.join('?' * len(episode_ids))})"
                params = tuple(int(i) for i in episode_ids)
            rows = conn.execute(query, params).fetchall()
            for row in rows:
                for name in _files(row):
                    try:
                        _owned_path(folder, name).unlink(missing_ok=True)
                    except ValueError:
                        logger.warning("Refusing to delete unexpected export name %r", name)
                conn.execute(
                    "UPDATE fork_exports SET status='cleared', files='[]', cleared_at=CURRENT_TIMESTAMP, "
                    "updated_at=CURRENT_TIMESTAMP WHERE id=?", (row["id"],))
            conn.commit()
    return [row["episode_id"] for row in rows]


def reexport_all() -> int:
    """Rebuild every exported episode in place (same numbers), e.g. after changing the part length."""
    with get_db_connection() as conn:
        count = conn.execute("UPDATE fork_exports SET status='pending', attempts=0, error=NULL, "
                             "updated_at=CURRENT_TIMESTAMP WHERE status='exported'").rowcount
        conn.commit()
    return count


def retry_failed() -> int:
    with get_db_connection() as conn:
        count = conn.execute("UPDATE fork_exports SET status='pending', attempts=0, updated_at=CURRENT_TIMESTAMP "
                             "WHERE status='failed'").rowcount
        conn.commit()
    return count
