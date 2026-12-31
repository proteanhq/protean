"""The configuration, scripts and ``protean`` commands of Bookshelf chapters 12 to 22.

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
from unittest.mock import patch

import pytest
import typer
from typer.testing import CliRunner

from protean.cli import app
from protean.exceptions import TransactionError
from protean.utils.processing import Priority
from tests.docs.support import (
    DOCS_SRC,
    REPO_ROOT,
    fail_repository_loads,
    latest_fact_event,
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
    @pytest.mark.parametrize("page", ["12-going-async.md", "22-full-picture.md"])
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

    @pytest.mark.parametrize("page", ["12-going-async.md", "22-full-picture.md"])
    def test_page_starts_message_db(self, page):
        assert "ethangarofolo/message-db:1.3.1" in _shell_fences(page)

    @pytest.mark.parametrize("page", ["12-going-async.md", "22-full-picture.md"])
    def test_message_db_listens_on_loopback_only(self, page):
        # The container trusts every connection, so only localhost may reach it.
        assert "-p 127.0.0.1:5433:5432" in _shell_fences(page)

    def test_no_page_exposes_the_observatory_beyond_localhost(self):
        for page in ("18-monitoring.md", "22-full-picture.md"):
            for line in _shell_fences(page).splitlines():
                if "protean observatory" in line:
                    assert "--host" not in line
                    assert "--domain bookshelf" in line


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


@pytest.mark.parametrize("chapter", ["ch14", "ch15", "ch21"])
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


class TestMessageTracing:
    def test_trace_script_and_cli_print_the_same_chain(
        self, project, monkeypatch, capsys
    ):
        # Chapter 15 turned on fact events for Book, so the trace holds one.
        models = project / "bookshelf" / "models.py"
        source, edits = re.subn(
            r"class Book\(\s*Aggregate\b",
            r"\g<0>, fact_events=True",
            models.read_text(),
        )
        assert edits == 1, "models.py has no Book aggregate declaration to change"
        models.write_text(source)
        load_example("guides/getting-started/tutorial/ch16/domain.py")
        script = project / "trace_book.py"
        shutil.copy(TUTORIAL_SRC / "ch16" / "domain.py", script)

        _run_script(script, monkeypatch=monkeypatch)

        lines = capsys.readouterr().out.splitlines()
        assert lines[0].startswith("Correlation ID: ")
        assert lines[1:] == [
            "Bookshelf.AddBook.v1 (COMMAND)",
            "  Bookshelf.BookAdded.v1 (EVENT)",
            "  Bookshelf.BookFactEvent.v1 (EVENT)",
        ]
        correlation_id = lines[0].removeprefix("Correlation ID: ")

        monkeypatch.setattr(
            sys.modules["bookshelf"].domain, "init", lambda *args, **kwargs: None
        )
        result = _invoke("events", "trace", correlation_id)

        assert result.exit_code == 0
        assert "CMD Bookshelf.AddBook.v1" in result.output
        assert "EVT Bookshelf.BookAdded.v1" in result.output
        assert "EVT Bookshelf.BookFactEvent.v1" in result.output
        assert (
            f"Causation tree: 3 message(s) for correlation ID '{correlation_id}'"
            in result.output
        )

    def test_trace_of_an_unknown_id(self, project):
        result = _invoke("events", "trace", "abc-123")

        assert result.exit_code == 0
        assert "No events found for correlation ID 'abc-123'" in result.output


class TestDeadLetterQueues:
    def test_fixed_handler_stores_upper_case_isbns(self):
        ch17 = load_example("guides/getting-started/tutorial/ch17/domain.py")
        with ch17.domain.domain_context():
            repo = ch17.domain.repository_for(ch17.Book)
            with_isbn = ch17.Book(
                title="1984",
                author="George Orwell",
                isbn="978045x",
                price=ch17.Money(amount=14.99),
            )
            without_isbn = ch17.Book(title="Brave New World", author="Aldous Huxley")
            repo.add(with_isbn)
            repo.add(without_isbn)

            reports = ch17.domain.repository_for(ch17.BookReport)
            assert reports.get(with_isbn.book_id).isbn == "978045X"
            assert reports.get(with_isbn.book_id).price == 14.99
            assert reports.get(without_isbn.book_id).isbn == ""

    def test_fixed_handler_updates_the_stored_report(self):
        ch17 = load_example("guides/getting-started/tutorial/ch17/domain.py")
        with ch17.domain.domain_context():
            repo = ch17.domain.repository_for(ch17.Book)
            book = ch17.Book(
                title="1984",
                author="George Orwell",
                isbn="978045x",
                price=ch17.Money(amount=14.99),
            )
            repo.add(book)
            book.price = ch17.Money(amount=9.99)
            repo.add(book)

            report = ch17.domain.repository_for(ch17.BookReport).get(book.book_id)
            assert (report.price, report.isbn) == (9.99, "978045X")

    def test_fixed_handler_lets_a_load_failure_propagate(self, monkeypatch):
        ch17 = load_example("guides/getting-started/tutorial/ch17/domain.py")
        with ch17.domain.domain_context():
            book = ch17.Book(title="1984", author="George Orwell")
            ch17.domain.repository_for(ch17.Book).add(book)
            fact = latest_fact_event(ch17.domain, ch17.Book, book.book_id)
            fail_repository_loads(
                monkeypatch, ch17.domain.repository_for(ch17.BookReport)
            )

            with pytest.raises(ConnectionError, match="database unavailable"):
                ch17.BookReportHandler().on_book_fact(fact)

    def test_the_bug_fails_on_a_book_without_an_isbn(self, tmp_path):
        source = (TUTORIAL_SRC / "ch17" / "domain.py").read_text(encoding="utf-8")
        assert source.count('(event.isbn or "").upper()') == 2
        buggy = tmp_path / "ch17" / "domain.py"
        buggy.parent.mkdir()
        buggy.write_text(
            source.replace('(event.isbn or "").upper()', "event.isbn.upper()")
        )
        ch17 = load_example("ch17/domain.py", root=tmp_path)

        with ch17.domain.domain_context():
            book = ch17.Book(title="Brave New World", author="Aldous Huxley")
            # Sync processing runs the handler inside the save's unit of work
            with pytest.raises(TransactionError, match="has no attribute 'upper'"):
                ch17.domain.repository_for(ch17.Book).add(book)

    @pytest.fixture
    def dead_letter(self, project, monkeypatch):
        """Put one failed fact event in the DLQ of ``bookshelf::book``, as the server does."""
        _keep_domain_state(monkeypatch)
        import bookshelf

        broker = bookshelf.domain.brokers["default"]
        return broker.publish(
            "bookshelf::book:dlq",
            {
                "data": {"title": "Brave New World", "isbn": None},
                "metadata": {"headers": {"type": "Bookshelf.BookFactEvent.v1"}},
                "_dlq_metadata": {
                    "original_stream": "bookshelf::book",
                    "original_id": "1-0",
                    "consumer_group": "bookshelf.handlers.BookReportHandler",
                    "failed_at": "2026-12-22T03:37:44+00:00",
                    "retry_count": 3,
                },
            },
        )

    def test_list_shows_the_entry(self, dead_letter):
        result = _invoke("dlq", "list")

        assert result.exit_code == 0
        for column in ("DLQ ID", "Subscription", "Consumer Group", "Failure Reason"):
            assert column in result.output
        assert "unknown" in result.output
        assert "1 DLQ message(s) found." in result.output

    def test_inspect_shows_the_payload(self, dead_letter):
        result = _invoke("dlq", "inspect", dead_letter)

        assert result.exit_code == 0
        assert "Consumer Group:  bookshelf.handlers.BookReportHandler" in result.output
        assert "DLQ Stream:      bookshelf::book:dlq" in result.output
        assert "Retry Count:     3" in result.output
        assert '"isbn": null' in result.output

    def test_replay_one_message(self, dead_letter):
        result = _invoke("dlq", "replay", dead_letter)

        assert result.exit_code == 0
        assert (
            f"Replayed message '{dead_letter}' to stream 'bookshelf::book'."
            in result.output
        )

    def test_replay_all_and_purge(self, dead_letter):
        replay = _invoke(
            "dlq", "replay-all", "--subscription", "bookshelf::book", "--yes"
        )
        purge = _invoke("dlq", "purge", "--subscription", "bookshelf::book", "--yes")
        listing = _invoke("dlq", "list")

        assert replay.exit_code == 0
        assert "Replayed 1 message(s) to stream 'bookshelf::book'." in replay.output
        assert purge.exit_code == 0
        assert "Purged 0 message(s) from DLQ." in purge.output
        assert "No DLQ messages found." in listing.output

    @pytest.mark.parametrize("command", ["replay-all", "purge"])
    def test_bulk_commands_need_a_subscription(self, command):
        dlq = typer.main.get_command(app).commands["dlq"]
        options = {param.name: param for param in dlq.commands[command].params}

        assert options["subscription"].required


class TestMonitoring:
    def test_status_lists_every_subscription(self, project):
        result = _invoke("subscriptions", "status")

        assert result.exit_code == 0
        assert "Subscriptions: bookshelf" in result.output
        for column in ("Handler", "Lag", "Pending", "DLQ", "Consumers", "Status"):
            assert column in result.output
        assert "OutboxProcessor" in result.output
        assert "subscription(s)" in result.output

    def test_observatory_listens_on_localhost(self, project):
        with patch("protean.server.observatory.Observatory") as observatory:
            result = _invoke("observatory", "--port", "9000")

        assert result.exit_code == 0
        observatory.return_value.run.assert_called_once_with(
            host="127.0.0.1", port=9000
        )


class TestPriorityLanes:
    def test_import_script_adds_every_row_at_bulk_priority(
        self, project, monkeypatch, capsys
    ):
        load_example("guides/getting-started/tutorial/ch19/import_vintage_press.py")
        script = project / "import_vintage_press.py"
        shutil.copy(TUTORIAL_SRC / "ch19" / "import_vintage_press.py", script)
        csv_sample = re.search(
            r"```text\n(title,author,isbn,price\n.*?)```",
            _page("19-priority-lanes.md"),
            flags=re.DOTALL,
        ).group(1)
        (project / "vintage_press.csv").write_text(csv_sample)

        _run_script(script, "vintage_press.csv", monkeypatch=monkeypatch)

        assert capsys.readouterr().out.splitlines() == [
            "Import complete: 3 books imported with BULK priority."
        ]
        domain = sys.modules["bookshelf"].domain
        with domain.domain_context():
            rows = domain._get_outbox_repo("default")._dao.query.all().items
        added = [row for row in rows if row.type == "Bookshelf.BookAdded.v1"]
        assert len(added) == 3
        assert {row.priority for row in added} == {Priority.BULK.value}
