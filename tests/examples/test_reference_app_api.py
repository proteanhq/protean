"""The FastAPI app in ``examples/reference_app/app`` is outside the package tree, so the tests load it by file path.

``tests/examples/test_reference_app_quickstart.py`` loads ``blog.py`` the same
way. The app runs on SQLite. The tests carry no adapter marker, so the
default ``protean test`` run includes them.

The tests enter ``TestClient`` as a context manager. A bare
``TestClient(app)`` skips FastAPI's lifespan events. ``domain.init()`` and
``domain.setup_database()`` then never run, and the SQLite tables are missing.
"""

import importlib.util
import inspect
import os
import sys
import types
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

_APP_DIR = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__), "..", "..", "examples", "reference_app", "app"
    )
)
_API_PATH = os.path.join(_APP_DIR, "api.py")
_BLOG_PATH = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__), "..", "..", "examples", "reference_app", "blog.py"
    )
)


def _pin_config_env(monkeypatch, db_path) -> None:
    """Pin every env var the app's ``domain.toml`` reads.

    ``domain.toml`` resolves its provider and URI from the environment, so a
    machine with ``DATABASE_PROVIDER`` or ``BROKER_PROVIDER`` set would move
    these tests onto PostgreSQL or Redis.
    """
    monkeypatch.setenv("DATABASE_PROVIDER", "sqlite")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("BROKER_PROVIDER", "inline")
    monkeypatch.delenv("BROKER_URL", raising=False)


def _load_module(name: str, path: str) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, (
        f"Could not build a loadable module spec from {path}"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _drop_blog_module():
    yield
    # ``app/api.py`` enters ``blog.py`` in ``sys.modules`` as it loads it.
    sys.modules.pop("reference_app_blog", None)


@pytest.mark.no_test_domain
class TestReferenceAppApi:
    @pytest.fixture()
    def client(self, tmp_path, monkeypatch):
        db_path = tmp_path / "reference_app.db"
        _pin_config_env(monkeypatch, db_path)

        api = _load_module("reference_app_api", _API_PATH)
        with TestClient(api.app) as client:
            # The app is built on the in-memory default. Only the lifespan
            # applies the SQLite config.
            assert api.domain.config["databases"]["default"]["provider"] == "sqlite"
            assert api.domain.config["brokers"]["default"]["provider"] == "inline"
            yield client

    def test_post_then_get_returns_the_published_post(self, client):
        response = client.post(
            "/posts",
            json={"title": "Hello, Protean!", "body": "My first published post."},
        )
        assert response.status_code == 201, response.text
        post_id = response.json()["id"]
        assert post_id

        feed = client.get("/posts")
        assert feed.status_code == 200, feed.text
        posts = feed.json()["posts"]
        assert len(posts) == 1
        assert posts[0]["post_id"] == post_id
        assert posts[0]["title"] == "Hello, Protean!"

    def test_two_posts_both_appear_in_the_feed(self, client):
        first = client.post("/posts", json={"title": "First", "body": "one"})
        second = client.post("/posts", json={"title": "Second", "body": "two"})
        assert first.status_code == 201, first.text
        assert second.status_code == 201, second.text
        ids = {first.json()["id"], second.json()["id"]}
        assert len(ids) == 2

        feed = client.get("/posts")
        assert feed.status_code == 200, feed.text
        posts = feed.json()["posts"]
        assert len(posts) == 2
        assert {post["post_id"] for post in posts} == ids
        assert {post["title"] for post in posts} == {"First", "Second"}

    def test_empty_title_is_a_400(self, client):
        """An empty title raises ``ValidationError`` when the command is built.

        ``register_exception_handlers`` turns the error into ``{"error": ...}``
        with status 400.
        """
        response = client.post("/posts", json={"title": "", "body": "no title"})
        assert response.status_code == 400, response.text
        body = response.json()
        assert "error" in body
        assert "title" in body["error"]

        feed = client.get("/posts")
        assert feed.json()["posts"] == []

    def test_unknown_field_is_a_400(self, client):
        """Protean commands set ``extra="forbid"``, so an unexpected key raises ``ValidationError``.

        The exception handler turns the error into a 400.
        """
        response = client.post("/posts", json={"title": "Hi", "body": "x", "bogus": 1})
        assert response.status_code == 400, response.text
        assert "error" in response.json()

        feed = client.get("/posts")
        assert feed.json()["posts"] == []

    def test_endpoints_are_sync_functions(self, tmp_path, monkeypatch):
        """FastAPI runs a plain ``def`` endpoint in a threadpool.

        ``domain.process()`` and the projection query both block on I/O. An
        ``async def`` endpoint would run that work on the event loop thread and
        stall every other request while it waits.
        """
        _pin_config_env(monkeypatch, tmp_path / "reference_app.db")

        api = _load_module("reference_app_api", _API_PATH)
        assert not inspect.iscoroutinefunction(api.create_post)
        assert not inspect.iscoroutinefunction(api.list_posts)

    def test_app_config_does_not_leak_into_the_quickstart(self, tmp_path, monkeypatch):
        """A fresh ``blog.py`` resolves memory where the app resolves SQLite in the same process.

        ``blog.py`` fixes the ``root_path`` of its ``Domain`` to its own
        directory. Config resolution never reads the ``app`` subfolder.
        """
        db_path = tmp_path / "reference_app.db"
        _pin_config_env(monkeypatch, db_path)

        api = _load_module("reference_app_api", _API_PATH)
        with TestClient(api.app):
            assert api.domain.config["databases"]["default"]["provider"] == "sqlite"
        # The app's live domain holds the folder of ``blog.py``, so the fresh
        # copy loads after the app has closed it.
        blog = _load_module("reference_app_blog", _BLOG_PATH)
        assert blog.domain.config["databases"]["default"]["provider"] == "memory"

    def test_lifespan_closes_the_domain_when_database_setup_fails(
        self, tmp_path, monkeypatch
    ):
        _pin_config_env(monkeypatch, tmp_path / "reference_app.db")

        api = _load_module("reference_app_api", _API_PATH)
        failing_setup = patch.object(
            api.domain, "setup_database", side_effect=RuntimeError("setup failed")
        )
        with patch.object(api.domain, "close", wraps=api.domain.close) as close:
            with failing_setup, pytest.raises(RuntimeError, match="setup failed"):
                with TestClient(api.app):
                    pass

        close.assert_called_once_with()
