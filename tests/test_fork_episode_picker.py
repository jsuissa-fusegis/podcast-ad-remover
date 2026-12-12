"""Fork roadmap P1: iTunes-style episode picker (order, resume point, manual marker)."""
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from app.api import subscriptions
from app.core import episode_picker
from app.infra.database import get_db_connection, init_db
from app.infra.fork_migrations import EPISODE_PICKER_MIGRATION
from app.web import router as web
from app.web.auth import require_auth
from app.web.episode_picker import router as picker_router

OWNER = SimpleNamespace(id=91, is_admin=False)
READER = SimpleNamespace(id=92, is_admin=False)

# id -> (title, pub_date, status); id 7 is undated.
EPISODES = {
    1: ("Ep 1", "2020-01-01 10:00:00", "unprocessed"),
    2: ("Ep 2", "2020-02-01 10:00:00", "unprocessed"),
    3: ("Ep 3", "2020-03-01 10:00:00", "completed"),
    4: ("Ep 4", "2020-04-01 10:00:00", "unprocessed"),
    5: ("Ep 5", "2020-05-01 10:00:00", "unprocessed"),
    6: ("Ep 6", "2020-06-01 10:00:00", "unprocessed"),
    7: ("Ep undated", None, "unprocessed"),
}


@pytest.fixture
def picker_client(isolated_data_dir):
    init_db()
    with get_db_connection() as conn:
        conn.execute("INSERT INTO users (id,username,password_hash) VALUES (91,'owner','x'), (92,'reader','x')")
        conn.execute("INSERT INTO subscriptions (id,feed_url,title,slug,owner_user_id) VALUES "
                     "(90,'https://example.com/feed','Show','show',91), (99,'https://example.com/other','Other','other',91)")
        for ep_id, (title, pub_date, status) in EPISODES.items():
            conn.execute(
                "INSERT INTO episodes (id,subscription_id,guid,title,original_url,status,pub_date,description) "
                "VALUES (?,90,?,?,?,?,?,?)",
                (ep_id, f"g{ep_id}", title, f"https://example.com/{ep_id}", status, pub_date, f"About {title}"),
            )
        conn.execute("INSERT INTO episodes (id,subscription_id,guid,title,original_url,status,pub_date) "
                     "VALUES (50,99,'other','Other ep','https://example.com/o','unprocessed','2021-01-01 00:00:00')")
        conn.commit()
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-only")
    app.include_router(web.router)
    app.include_router(subscriptions.router, prefix="/api")
    app.include_router(picker_router)
    app.dependency_overrides[require_auth] = lambda: OWNER
    client = TestClient(app, raise_server_exceptions=False)
    client.app_ref = app
    return client


def processed(episode_id):
    """Record a finished episode exactly as the processor's statistics hook does."""
    from app.core.statistics import record_completion
    with get_db_connection() as conn:
        conn.execute("UPDATE episodes SET processed_at='2026-12-01 00:00:00' WHERE id=?", (episode_id,))
        record_completion(conn, episode_id)
        conn.commit()


def ids(client, **params):
    response = client.get("/api/subscriptions/90/episodes", params={"limit": 100, **params})
    assert response.status_code == 200, response.text
    data = response.json()
    return [e["id"] for e in data["episodes"]], data


def test_migration_creates_table_and_is_recorded(picker_client):
    with get_db_connection() as conn:
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE version=?", (EPISODE_PICKER_MIGRATION,)).fetchone()
        assert conn.execute("SELECT name FROM sqlite_master WHERE name='fork_episode_picker'").fetchone()


def test_oldest_first_puts_undated_last_and_newest_is_unchanged(picker_client):
    assert ids(picker_client, order="oldest")[0] == [1, 2, 3, 4, 5, 6, 7]
    # The API default stays upstream's newest-first ordering.
    assert ids(picker_client)[0] == [6, 5, 4, 3, 2, 1, 7]
    assert picker_client.get("/api/subscriptions/90/episodes", params={"order": "random"}).status_code == 422


def test_resume_point_hides_older_episodes_and_survives_retention(picker_client):
    assert ids(picker_client, hide_older="true")[1]["resume"] is None
    processed(3)
    listed, data = ids(picker_client, order="oldest", hide_older="true")
    assert listed == [3, 4, 5, 6, 7]  # the resume point itself and undated episodes stay visible
    assert data["total"] == 5
    assert data["resume"]["episode_id"] == 3 and data["resume"]["source"] == "processed"
    assert "<time" in data["resume_html"] and "last processed" in data["resume_html"]
    assert ids(picker_client, order="oldest", hide_older="false")[0] == [1, 2, 3, 4, 5, 6, 7]

    # Retention cleanup ignores the episode and removes its audio; the resume point remains.
    with get_db_connection() as conn:
        conn.execute("UPDATE episodes SET status='ignored', local_filename=NULL WHERE id=3")
        conn.commit()
    assert episode_picker.resume_point(90)["episode_id"] == 3

    # A newer processed episode moves the resume point forward.
    processed(5)
    assert ids(picker_client, order="oldest", hide_older="true")[0] == [5, 6, 7]


def test_hide_combines_with_filters_and_search(picker_client):
    processed(3)
    listed, data = ids(picker_client, order="oldest", hide_older="true", filter="not-downloaded")
    assert listed == [4, 5, 6, 7] and data["total"] == 4
    listed, data = ids(picker_client, order="oldest", hide_older="true", search="Ep 2")
    assert listed == [] and data["total"] == 0


def test_manual_marker_uses_the_later_point(picker_client):
    processed(3)
    response = picker_client.post("/api/subscriptions/90/resume-point", params={"episode_id": 5})
    assert response.status_code == 200
    body = response.json()
    assert body["resume"]["episode_id"] == 5 and body["resume"]["source"] == "manual"
    assert "marked by you" in body["resume_html"]
    assert ids(picker_client, order="oldest", hide_older="true")[0] == [5, 6, 7]

    # An earlier manual marker cannot pull the list back behind what was already processed.
    picker_client.post("/api/subscriptions/90/resume-point", params={"episode_id": 2})
    assert episode_picker.resume_point(90)["episode_id"] == 3

    cleared = picker_client.delete("/api/subscriptions/90/resume-point")
    assert cleared.status_code == 200 and cleared.json()["resume"]["source"] == "processed"
    with get_db_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM fork_episode_picker").fetchone()[0] == 0


def test_manual_marker_without_processing_history(picker_client):
    picker_client.post("/api/subscriptions/90/resume-point", params={"episode_id": 4})
    assert ids(picker_client, order="oldest", hide_older="true")[0] == [4, 5, 6, 7]


@pytest.mark.parametrize("episode_id", [50, 7, 999])  # other podcast, undated, missing
def test_manual_marker_rejects_foreign_undated_or_missing_episodes(picker_client, episode_id):
    response = picker_client.post("/api/subscriptions/90/resume-point", params={"episode_id": episode_id})
    assert response.status_code == 422
    assert episode_picker.resume_point(90) is None


def test_only_owner_or_admin_can_change_marker(picker_client):
    picker_client.app_ref.dependency_overrides[require_auth] = lambda: READER
    assert picker_client.post("/api/subscriptions/90/resume-point", params={"episode_id": 4}).status_code == 403
    assert picker_client.delete("/api/subscriptions/90/resume-point").status_code == 403
    assert picker_client.post("/api/subscriptions/12345/resume-point", params={"episode_id": 4}).status_code == 404
    assert episode_picker.resume_point(90) is None


def test_page_renders_oldest_first_from_resume_point_in_list_view(picker_client):
    processed(3)
    response = picker_client.get("/subscriptions/90")
    assert response.status_code == 200
    html = response.text
    assert 'id="episodes-grid" data-view="list"' in html
    assert 'id="episode-order"' in html and 'id="hide-older"' in html
    assert "Resume point: Ep 3" in html
    positions = [html.index(f'id="card-{i}"') for i in (3, 4, 5, 6)]
    assert positions == sorted(positions)
    assert 'id="card-1"' not in html and 'id="card-2"' not in html
    assert 'class="date-absolute"' in html and 'class="fork-desc-preview"' in html
    # Hovering the (possibly truncated) preview shows the full description.
    assert 'class="fork-desc-preview" title="About Ep 3"' in html


def test_shipped_javascript_picker_behaviour(picker_client):
    response = picker_client.get("/subscriptions/90")
    assert response.status_code == 200
    result = subprocess.run([shutil.which("node"), "tests/fork_episode_picker_dom.cjs"], input=response.text,
                            text=True, encoding="utf-8", capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr + result.stdout
