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
