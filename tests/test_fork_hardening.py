"""Fork roadmap P6 and fixes: large feeds, fast parsing without weakening output escaping."""
import feedparser
import pytest

from app.core import feed as feed_module
from app.core.config import Settings, settings
from app.core.feed import FeedManager, parse_feed_bytes

HOSTILE = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Show</title>
<item><guid>1</guid><title>Ep &lt;b&gt;1&lt;/b&gt;</title>
<description><![CDATA[<p>Notes</p><script>alert(1)</script><img src=x onerror=alert(2)> <a href="/rel">link</a>]]></description>
<enclosure url="https://example.com/1.mp3" type="audio/mpeg" length="1"/></item></channel></rss>"""


def test_default_feed_limit_fits_long_running_shows():
    assert Settings.model_fields["MAX_FEED_BYTES"].default == 64 * 1024 * 1024


def test_too_large_message_says_size_limit_and_setting(monkeypatch):
    monkeypatch.setattr(settings, "MAX_FEED_BYTES", 10 * 1024 * 1024)
    message = feed_module._too_large(30_711_631)
    assert "larger than the configured maximum" in message
    assert "29.3 MB" in message and "limit 10.0 MB" in message and "MAX_FEED_BYTES" in message


def test_feeds_are_parsed_without_feedparser_sanitizing(monkeypatch):
    seen = {}
    real = feedparser.parse

    def spy(data, **kwargs):
        seen.update(kwargs)
        return real(data, **kwargs)

    monkeypatch.setattr(feed_module.feedparser, "parse", spy)
    monkeypatch.setattr(FeedManager, "_fetch_feed", staticmethod(lambda url: HOSTILE))
    episodes = FeedManager.parse_episodes("https://example.com/feed")
    assert seen == {"sanitize_html": False, "resolve_relative_uris": False}
    assert len(episodes) == 1 and "<script>" in episodes[0]["description"]  # stored as published


def test_unsanitized_descriptions_are_still_escaped_when_rendered():
    from app.web.router import templates
    episode = FeedManager.episodes_from_parsed(parse_feed_bytes(HOSTILE))[0]
    episode.update(id=1, status="unprocessed", is_manual_download=0, listen_count=0, pub_date=None,
                   duration=60, ai_summary=None, processing_step=None, local_filename=None,
                   transcript_path=None, report_path=None, ad_report_path=None, progress=0, error_message=None)
    html = templates.get_template("_episode_cards.html").render(
        episodes=[episode], format_duration=lambda s: "1:00", can_manage_subscription=True)
    # Tags from the feed never reach the page as markup; at most their text survives, escaped.
    assert "<script" not in html and "<img" not in html and "onerror" not in html
    assert 'href="/rel"' not in html
    assert "Notes" in html


# --- P6: every fork route is protected ---------------------------------------------------------------

from starlette.requests import Request  # noqa: E402
from starlette.responses import Response  # noqa: E402

from app.infra.database import get_db_connection, init_db  # noqa: E402
from app.web.auth import auth_middleware, require_admin, require_auth  # noqa: E402


def _fork_routes():
    from app.web.episode_picker import router as picker
    from app.web.openswim import router as openswim
    for router in (picker, openswim):
        for route in router.routes:
            yield route


def _guards(route):
    stack, found = list(route.dependant.dependencies), set()
    while stack:
        dep = stack.pop()
        found.add(dep.call)
        stack.extend(dep.dependencies)
    return found


def test_every_fork_route_requires_login_and_the_page_requires_admin():
    routes = list(_fork_routes())
    assert len(routes) >= 10
    for route in routes:
        guards = _guards(route)
        assert guards & {require_admin, require_auth}, f"{route.path} has no auth dependency"
        if route.path.startswith("/api/openswim") and route.path != "/api/openswim/episodes/{episode_id}":
            assert require_admin in guards, f"{route.path} should be admin-only"
    page = next(r for r in routes if r.path == "/openswim")
    assert require_admin in _guards(page)


def _request(path, method, origin=None, session=None):
    headers = [(b"origin", origin.encode())] if origin else []
    return Request({"type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
                    "headers": headers, "client": ("203.0.113.10", 1), "scheme": "http",
                    "server": ("testserver", 80), "session": session or {}})


def _mutating_fork_paths():
    for route in _fork_routes():
        for method in route.methods - {"GET", "HEAD"}:
            yield method, route.path.replace("{subscription_id}", "1").replace("{episode_id}", "1")


@pytest.mark.asyncio
async def test_fork_writes_reject_cross_origin_even_with_login_off(isolated_data_dir):
    init_db()
    passed = []

    async def call_next(request):
        passed.append(request.url.path)
        return Response("ok")

    for method, path in _mutating_fork_paths():
        response = await auth_middleware(_request(path, method, origin="https://evil.example"), call_next)
        assert response.status_code == 403, f"{method} {path} accepted a cross-origin write"
    assert passed == []
    response = await auth_middleware(_request("/api/openswim/clear", "POST", origin="http://testserver"), call_next)
    assert passed == ["/api/openswim/clear"]  # same-origin requests still work


@pytest.mark.asyncio
async def test_fork_writes_need_a_session_when_login_is_on(isolated_data_dir):
    init_db()
    with get_db_connection() as conn:
        conn.execute("UPDATE app_settings SET auth_enabled=1 WHERE id=1")
        conn.commit()
    passed = []

    async def call_next(request):
        passed.append(request.url.path)
        return Response("ok")

    for method, path in _mutating_fork_paths():
        response = await auth_middleware(_request(path, method, origin="http://testserver"), call_next)
        assert response.status_code in (302, 303, 307, 401), f"{method} {path} -> {response.status_code}"
    assert passed == []


# --- P6: crash leftovers are cleaned up ---------------------------------------------------------------

def test_sync_removes_stale_temporaries_but_nothing_else(isolated_data_dir, monkeypatch):
    import os
    import time
    from pathlib import Path
    from app.core import openswim_export as ox
    export = isolated_data_dir / "swim"
    monkeypatch.setattr(settings, "EXPORT_DIR", str(export))
    monkeypatch.setattr(settings, "EXPORT_ENABLED", True)
    init_db()
    export.mkdir()
    for name in [".001_Show_-_Ep.mp3.partial", ".episode-12.work.mp3"]:
        (export / name).write_bytes(b"x")
    for name in ["001_Show_-_Ep.mp3", "notes.partial", ".hidden-user-file"]:
        (export / name).write_bytes(b"keep")
    incoming = Path(settings.DATA_DIR) / "uploads-incoming"
    incoming.mkdir()
    old, fresh = incoming / ("a" * 32 + ".mp3"), incoming / ("b" * 32 + ".mp3")
    old.write_bytes(b"x")
    fresh.write_bytes(b"x")
    stale = time.time() - 7 * 3600
    os.utime(old, (stale, stale))
    ox.sync()
    assert sorted(os.listdir(export)) == [".hidden-user-file", "001_Show_-_Ep.mp3", "notes.partial"]
    assert not old.exists() and fresh.exists()


# --- Performance: configurable Whisper beam size -------------------------------------------------------

@pytest.mark.parametrize("beam", [1, 5])
def test_whisper_beam_size_setting_reaches_single_and_chunked_transcription(tmp_path, monkeypatch, beam):
    from types import SimpleNamespace
    from app.core.ai_services import Transcriber
    from app.core.audio import AudioProcessor
    monkeypatch.setattr(settings, "WHISPER_BEAM_SIZE", beam)
    seen = []

    def transcribe(path, **kwargs):
        seen.append(kwargs.get("beam_size"))
        segment = SimpleNamespace(id=0, start=0.0, end=1.0, text="hi", seek=0, tokens=[], temperature=0,
                                  avg_logprob=0, compression_ratio=1, no_speech_prob=0)
        return iter([segment]), SimpleNamespace(language="en", language_probability=1.0)

    def prepare(source, destination, **kwargs):
        open(destination, "wb").close()

    def chunks(*args, **kwargs):
        paths = [str(tmp_path / f"c{i}.wav") for i in range(2)]
        for path in paths:
            open(path, "wb").close()
        return paths

    monkeypatch.setattr(AudioProcessor, "prepare_for_transcription", prepare)
    monkeypatch.setattr(AudioProcessor, "create_audio_chunks", chunks)
    worker = Transcriber()
    worker.model = SimpleNamespace(transcribe=transcribe)
    monkeypatch.setattr(worker, "load_model", lambda *a, **k: None)
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"x")
    monkeypatch.setattr(AudioProcessor, "get_duration", lambda path: 60.0)
    worker._transcribe_local(str(audio), runtime_settings={"ffmpeg_threads": 0})
    worker._transcribe_chunked(str(audio), 2500.0, None)
    assert seen == [beam, beam, beam]


def test_whisper_beam_size_defaults_and_env_example():
    from pathlib import Path
    assert Settings.model_fields["WHISPER_BEAM_SIZE"].default == 5  # upstream behaviour unless configured
    assert "WHISPER_BEAM_SIZE=1" in Path("env.example").read_text()


# --- Branding: "OpenSwim Edition" marker -------------------------------------------------------------

def test_pages_show_the_openswim_edition_marker():
    from pathlib import Path
    base = Path("app/web/templates/base.html").read_text()
    assert "<title>Podcast Ad Remover · OpenSwim Edition</title>" in base
    assert base.count('<span class="fork-edition">OpenSwim Edition</span>') == 2  # sidebar + phone app bar
    assert 'class="fork-edition">OpenSwim Edition' in Path("app/web/templates/login.html").read_text()
    assert ".fork-edition" in Path("app/web/static/css/v2.css").read_text()
