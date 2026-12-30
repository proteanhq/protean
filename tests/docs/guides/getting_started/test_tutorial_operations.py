"""The configuration, scripts and ``protean`` commands of Bookshelf chapters 12 to 18.

The command tests copy the ``bookshelf`` package and the ``domain.toml`` from
Chapter 12 into a temporary project, as a reader's project has them. Protean's
pytest plugin sets ``PROTEAN_ENV=test``, so the ``[test]`` section of that file
gives the domain in-memory adapters and the tests need no running services.
"""

import re
import runpy
import shutil
import sys
import tomllib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from protean.cli import app
from tests.docs.support import (
    DOCS_SRC,
    REPO_ROOT,
    load_example,
)

pytestmark = pytest.mark.no_test_domain

TUTORIAL_DOCS = REPO_ROOT / "docs" / "tutorials" / "bookshelf"
TUTORIAL_SRC = DOCS_SRC / "guides" / "getting-started" / "tutorial"

runner = CliRunner()


def _page(name: str) -> str:
    return (TUTORIAL_DOCS / name).read_text(encoding="utf-8")


def _toml_fences(name: str) -> list[str]:
    return re.findall(r"```toml\n(.*?)```", _page(name), flags=re.DOTALL)


def _shell_fences(name: str) -> str:
    return "\n".join(re.findall(r"```shell\n(.*?)```", _page(name), flags=re.DOTALL))


class TestDomainConfiguration:
    @pytest.mark.parametrize("page", ["12-going-async.md", "18-full-picture.md"])
    def test_async_configuration_parses_with_its_keys_in_place(self, page):
        config = tomllib.loads(_toml_fences(page)[0])

        assert config["event_processing"] == "async"
        assert config["command_processing"] == "sync"
        assert "debug" not in config and "testing" not in config
        assert "enable_outbox" not in config
        assert set(config["brokers"]["default"]) == {"provider", "URI"}
        assert config["event_store"]["provider"] == "message_db"
        assert "MESSAGE_DB_URL" in config["event_store"]["database_uri"]
        assert config["server"]["default_subscription_type"] == "stream"

    def test_chapter_12_tests_run_synchronously_on_memory_adapters(self):
        overlay = tomllib.loads(_toml_fences("12-going-async.md")[0])["test"]

        assert overlay["event_processing"] == "sync"
        assert overlay["command_processing"] == "sync"
        assert overlay["databases"]["default"]["provider"] == "memory"
        assert overlay["event_store"]["provider"] == "memory"
        assert overlay["brokers"]["default"]["provider"] == "inline"

    @pytest.mark.parametrize("page", ["12-going-async.md", "18-full-picture.md"])
    def test_page_starts_message_db(self, page):
        assert "ethangarofolo/message-db:1.3.1" in _shell_fences(page)

    @pytest.mark.parametrize("page", ["12-going-async.md", "18-full-picture.md"])
    def test_message_db_listens_on_loopback_only(self, page):
        # The container trusts every connection, so only localhost may reach it.
        assert "-p 127.0.0.1:5433:5432" in _shell_fences(page)

    def test_no_page_exposes_the_observatory_beyond_localhost(self):
        commands = [
            line
            for page in sorted(TUTORIAL_DOCS.glob("*.md"))
            for line in _shell_fences(page.name).splitlines()
            if "protean observatory" in line
        ]

        assert commands
        for command in commands:
            assert "--host" not in command
            assert "--domain bookshelf" in command


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Yield a project with the ``bookshelf`` package and Chapter 12's ``domain.toml``.

    The project folder is the current folder for the test. The modules of
    the copied package replace any ``bookshelf`` modules already imported, and
    the originals come back after the test.
    """
    shutil.copytree(
        TUTORIAL_SRC / "bookshelf",
        tmp_path / "bookshelf",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (tmp_path / "domain.toml").write_text(_toml_fences("12-going-async.md")[0])

    saved = {
        name: module
        for name, module in sys.modules.items()
        if name == "bookshelf" or name.startswith("bookshelf.")
    }
    for name in saved:
        del sys.modules[name]

    monkeypatch.setenv("PROTEAN_ENV", "test")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.chdir(tmp_path)

    yield tmp_path

    added = [n for n in sys.modules if n == "bookshelf" or n.startswith("bookshelf.")]
    if "bookshelf" in sys.modules:
        sys.modules["bookshelf"].domain.close()
    for name in added:
        del sys.modules[name]
    sys.modules.update(saved)


def _invoke(*args: str):
    return runner.invoke(app, [*args, "--domain", "bookshelf"], catch_exceptions=False)


def _keep_domain_state(monkeypatch) -> None:
    """Make the commands use the domain the test initialised, with its in-memory data.

    Each command calls ``domain.init()``, which builds the in-memory adapters
    again and empties them.
    """
    import bookshelf

    bookshelf.domain.init()
    monkeypatch.setattr(bookshelf.domain, "init", lambda *args, **kwargs: None)


def _run_script(path: Path, *args: str, monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", [str(path), *args])
    runpy.run_path(str(path), run_name="__main__")


class TestGoingAsync:
    def test_db_setup_creates_the_tables(self, project):
        result = _invoke("db", "setup")

        assert result.exit_code == 0
        assert "Database tables created successfully." in result.output

    def test_server_starts_and_stops(self, project):
        result = _invoke("server", "--test-mode")

        assert result.exit_code == 0


@pytest.mark.parametrize("chapter", ["ch14", "ch15", "ch17"])
def test_import_keeps_the_processing_modes_from_domain_toml(chapter, tmp_path):
    shutil.copy(TUTORIAL_SRC / chapter / "domain.py", tmp_path / "bookshelf.py")
    (tmp_path / "domain.toml").write_text(
        'event_processing = "async"\ncommand_processing = "async"\n'
    )

    bookshelf = load_example("bookshelf.py", root=tmp_path)

    assert bookshelf.domain.config["event_processing"] == "async"
    assert bookshelf.domain.config["command_processing"] == "async"


def test_ch15_demo_builds_its_report_without_a_server(tmp_path):
    script = tmp_path / "bookshelf.py"
    shutil.copy(TUTORIAL_SRC / "ch15" / "domain.py", script)
    (tmp_path / "domain.toml").write_text('event_processing = "async"\n')

    demo = runpy.run_path(str(script), run_name="__main__")
    domain = demo["domain"]
    try:
        with domain.domain_context():
            report = domain.repository_for(demo["BookReport"]).get(
                demo["gatsby"].book_id
            )
    finally:
        domain.close()

    assert report.price == 15.99


class TestSubscribers:
    @pytest.fixture
    def ch14(self, tmp_path, monkeypatch):
        """Load a copy of Chapter 14 from its own folder.

        ``test_tutorial.py`` loads the chapter at import and holds its folder
        until its last test, so a second load from that folder fails.
        """
        copy = tmp_path / "ch14" / "domain.py"
        copy.parent.mkdir()
        shutil.copy(TUTORIAL_SRC / "ch14" / "domain.py", copy)
        (copy.parent / "domain.toml").write_text(_toml_fences("12-going-async.md")[0])
        monkeypatch.setenv("PROTEAN_ENV", "test")
        return load_example("ch14/domain.py", root=tmp_path)

    def test_stock_replenished_webhook_restocks_by_book_id(self, ch14):
        with ch14.domain.domain_context():
            ch14.test_stock_replenished_webhook()

    def test_restock_finds_the_inventory_of_an_added_book(self, ch14):
        with ch14.domain.domain_context():
            ch14.domain.process(
                ch14.AddBook(title="Dune", author="Frank Herbert", price_amount=15.99)
            )
            book = ch14.domain.repository_for(ch14.Book).query.all().first
            inventory = ch14.Inventory(
                book_id=book.book_id, title=book.title, quantity=10
            )
            ch14.domain.repository_for(ch14.Inventory).add(inventory)

            ch14.BookSupplyWebhookSubscriber()(
                {
                    "event_type": "stock_replenished",
                    "book_id": book.book_id,
                    "quantity": 5,
                }
            )

            restocked = ch14.domain.repository_for(ch14.Inventory).get(
                inventory.inventory_id
            )
            assert restocked.quantity == 15
