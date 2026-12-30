"""The ``--db``, ``--store`` and ``--broker`` flags reconfigure each chapter's domain.

The tests use in-memory adapters by default. Most chapters fail under ``--db``,
because these tests create no tables for them. Each test loads a chapter from
``docs_src`` and runs the same logic as the chapter's
``if __name__ == "__main__"`` block.

Chapter 9 splits the code into a ``bookshelf`` package next to the chapter
files. Chapter 10 adds ``bookshelf/api.py`` to the package.
"""

import functools
import importlib
import os
import re
import shutil
import subprocess
import sys
import tomllib
import types
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from protean.domain.config import Config2
from protean.exceptions import NotSupportedError, ValidationError
from protean.utils.processing import Priority
from tests.docs.support import (
    DOCS,
    DOCS_SRC,
    EXAMPLE_TESTS_TIMEOUT,
    _text,
    added_example_modules,
    close_examples,
    fail_repository_loads,
    latest_fact_event,
    load_example,
    outcome_counts,
    run_example_tests,
)
from tests.shared import provider_adapter
from tests.support.snippets import extract_toml_blocks

# Chapter 9's ``bookshelf`` package is in the tutorial folder. The module adds
# that folder to ``sys.path`` so the package imports by its name.
_TUTORIAL_DIR = str(DOCS_SRC / "guides" / "getting-started" / "tutorial")
if _TUTORIAL_DIR not in sys.path:
    sys.path.insert(0, _TUTORIAL_DIR)

# ``load_example`` runs a chapter afresh on every call, so the module loads each
# chapter once. Each chapter has its own Domain instance.
_BEFORE_CHAPTERS = set(sys.modules)
ch01 = load_example("guides/getting-started/tutorial/ch01/domain.py")
ch02 = load_example("guides/getting-started/tutorial/ch02/domain.py")
ch03 = load_example("guides/getting-started/tutorial/ch03/domain.py")
ch04 = load_example("guides/getting-started/tutorial/ch04/domain.py")
ch05 = load_example("guides/getting-started/tutorial/ch05/domain.py")
ch06 = load_example("guides/getting-started/tutorial/ch06/domain.py")
ch07 = load_example("guides/getting-started/tutorial/ch07/domain.py")
ch08 = load_example("guides/getting-started/tutorial/ch08/domain.py")

# Chapter 9 is the ``bookshelf`` package. Record what its modules registered before
# ``domain.init()``, whose traversal registers the elements again and would hide a
# module that registers nothing.
import bookshelf
import bookshelf.commands
import bookshelf.events
import bookshelf.handlers
import bookshelf.identities
import bookshelf.models
import bookshelf.projections

_BOOKSHELF_REGISTERED = set(bookshelf.domain.registry._elements_by_name)

import bookshelf.api

# The API calls ``init()`` when a server starts the app. The tests that call the
# API through a plain ``TestClient`` start no app, so the domain is initialised here.
bookshelf.domain.init()

ch12 = load_example("guides/getting-started/tutorial/ch12/domain.py")
ch13 = load_example("guides/getting-started/tutorial/ch13/domain.py")
ch14 = load_example("guides/getting-started/tutorial/ch14/domain.py")
ch15 = load_example("guides/getting-started/tutorial/ch15/domain.py")
ch16 = load_example("guides/getting-started/tutorial/ch16/domain.py")
ch19 = load_example("guides/getting-started/tutorial/ch19/domain.py")
ch20 = load_example("guides/getting-started/tutorial/ch20/domain.py")
ch21 = load_example("guides/getting-started/tutorial/ch21/domain.py")

# pytest imports this file once, so the chapters above load once and the
# per-test fixture never closes them. This fixture closes them after the last
# test in the file.
_CHAPTERS = added_example_modules(_BEFORE_CHAPTERS)


@pytest.fixture(scope="module", autouse=True)
def _close_chapters():
    yield
    close_examples(_CHAPTERS)


# On a real database, the tests create and drop the artifacts of these chapters'
# projections.
_HAS_PROJECTIONS = {ch07, bookshelf, bookshelf.api, ch21}


def _cleanup(domain) -> None:
    for provider_name in domain.databases:
        provider = provider_adapter(domain, provider_name)
        try:
            provider.clear()
        finally:
            provider.close()

    if domain.event_store._adapter:
        try:
            domain.event_store._adapter.clear()
        finally:
            domain.event_store._adapter.close()


def _configure_domain(
    domain, db_config: dict, store_config: dict, broker_config: dict
) -> None:
    domain.config["databases"]["default"] = db_config
    domain.config["event_store"] = store_config
    domain.config["brokers"]["default"] = broker_config
    domain.config["command_processing"] = "sync"
    domain.config["event_processing"] = "sync"
    domain._initialize()


class _TutorialBase:
    """Reconfigure each test's chapter domain with the session adapter configs.

    The autouse fixture applies ``db_config``, ``store_config`` and
    ``broker_config`` from ``conftest.py``.
    """

    _chapter_mod: types.ModuleType  # set by each subclass

    @pytest.fixture(autouse=True)
    def _configure_chapter(self, db_config, store_config, broker_config):
        mod = self._chapter_mod
        domain = mod.domain
        _configure_domain(domain, db_config, store_config, broker_config)

        has_projections = mod in _HAS_PROJECTIONS
        if has_projections:
            provider_adapter(domain, "default").create_schema()

        yield domain

        if has_projections:
            provider_adapter(domain, "default").drop_schema()

        _cleanup(domain)


@pytest.mark.no_test_domain
class TestTutorialCh01(_TutorialBase):
    _chapter_mod = ch01

    def test_first_aggregate(self):
        domain = ch01.domain
        with domain.domain_context():
            book = ch01.Book(
                title="The Great Gatsby",
                author="F. Scott Fitzgerald",
                isbn="9780743273565",
                price=12.99,
            )
            repo = domain.repository_for(ch01.Book)
            repo.add(book)

            saved = repo.get(book.book_id)
            assert saved.title == "The Great Gatsby"
            assert saved.author == "F. Scott Fitzgerald"
            assert saved.price == 12.99

    def test_script_prints_the_created_and_retrieved_book(self):
        # A fresh process runs the script: in this one, the module's ``ch01``
        # domain has already initialised the chapter's folder.
        result = subprocess.run(
            [
                sys.executable,
                str(DOCS_SRC / "guides/getting-started/tutorial/ch01/domain.py"),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=EXAMPLE_TESTS_TIMEOUT,
        )
        lines = result.stdout.splitlines()
        assert lines[0] == "Created: The Great Gatsby by F. Scott Fitzgerald"
        assert lines[1].startswith("ID: ")
        assert lines[2:] == [
            "Retrieved: The Great Gatsby ($12.99)",
            "All checks passed!",
        ]


@pytest.mark.no_test_domain
class TestTutorialCh02(_TutorialBase):
    _chapter_mod = ch02

    def test_rich_fields_and_value_objects(self):
        domain = ch02.domain
        with domain.domain_context():
            gatsby = ch02.Book(
                title="The Great Gatsby",
                author="F. Scott Fitzgerald",
                isbn="9780743273565",
                price=ch02.Money(amount=12.99),
                page_count=180,
                genre=ch02.Genre.FICTION.value,
                tags=["classic", "american"],
            )
            repo = domain.repository_for(ch02.Book)
            repo.add(gatsby)

            saved = repo.get(gatsby.book_id)
            assert saved.price.amount == 12.99
            assert saved.price.currency == "USD"

            price1 = ch02.Money(amount=12.99, currency="USD")
            price2 = ch02.Money(amount=12.99, currency="USD")
            price3 = ch02.Money(amount=14.99, currency="USD")
            assert price1 == price2
            assert price1 != price3

            addr = ch02.Address(
                street="123 Main St",
                city="Springfield",
                state="IL",
                zip_code="62704",
            )
            assert addr.country == "US"

    def test_price_a_book_prints_money(self, capsys):
        with ch02.domain.domain_context():
            book = ch02.price_a_book()
        # ``price_a_book`` passes no currency, and ``Money.currency`` defaults to "USD".
        assert book.price == ch02.Money(amount=12.99, currency="USD")
        assert capsys.readouterr().out == "Price: $12.99 USD\n"

    def test_value_objects_compare_by_value(self, capsys):
        with ch02.domain.domain_context():
            assert ch02.compare_prices() == (True, False)
        assert capsys.readouterr().out == "True\nFalse\n"


@pytest.mark.no_test_domain
class TestTutorialCh03(_TutorialBase):
    _chapter_mod = ch03

    def test_entities_and_associations(self):
        domain = ch03.domain
        with domain.domain_context():
            order = ch03.Order(
                customer_name="Alice Johnson",
                customer_email="alice@example.com",
                shipping_address=ch03.Address(
                    street="456 Oak Ave",
                    city="Portland",
                    state="OR",
                    zip_code="97201",
                ),
                items=[
                    ch03.OrderItem(
                        book_title="The Great Gatsby",
                        quantity=1,
                        unit_price=ch03.Money(amount=12.99),
                    ),
                    ch03.OrderItem(
                        book_title="Brave New World",
                        quantity=2,
                        unit_price=ch03.Money(amount=14.99),
                    ),
                ],
            )

            repo = domain.repository_for(ch03.Order)
            repo.add(order)

            saved = repo.get(order.order_id)
            assert saved.customer_name == "Alice Johnson"
            assert len(saved.items) == 2
            assert saved.shipping_address.city == "Portland"

            saved.items.append(
                ch03.OrderItem(
                    book_title="Sapiens",
                    quantity=1,
                    unit_price=ch03.Money(amount=18.99),
                )
            )
            repo.add(saved)

            updated = repo.get(order.order_id)
            assert len(updated.items) == 3


@pytest.mark.no_test_domain
class TestTutorialCh04(_TutorialBase):
    _chapter_mod = ch04

    def test_invariants(self):
        domain = ch04.domain
        with domain.domain_context():
            # A post-invariant requires the order to have items.
            with pytest.raises(ValidationError):
                ch04.Order(customer_name="Alice")

            order = ch04.Order(
                customer_name="Alice",
                items=[
                    ch04.OrderItem(
                        book_title="The Great Gatsby",
                        quantity=1,
                        unit_price=ch04.Money(amount=12.99),
                    ),
                ],
            )
            order.add_item("Brave New World", 2, ch04.Money(amount=14.99))
            assert len(order.items) == 2

            order.confirm()
            assert order.status.value == "CONFIRMED"
            order.ship()
            assert order.status.value == "SHIPPED"

            # A pre-invariant blocks changes to a shipped order.
            with pytest.raises(ValidationError):
                order.customer_name = "Bob"


@pytest.mark.no_test_domain
class TestTutorialCh05(_TutorialBase):
    _chapter_mod = ch05

    def test_commands_and_handlers(self):
        domain = ch05.domain
        with domain.domain_context():
            book_id = domain.process(
                ch05.AddBook(
                    title="The Great Gatsby",
                    author="F. Scott Fitzgerald",
                    isbn="9780743273565",
                    price_amount=12.99,
                )
            )

            book = domain.repository_for(ch05.Book).get(book_id)
            assert book.title == "The Great Gatsby"
            assert book.price.amount == 12.99

            book_id_2 = domain.process(
                ch05.AddBook(
                    title="Brave New World",
                    author="Aldous Huxley",
                    isbn="9780060850524",
                    price_amount=14.99,
                )
            )
            assert book_id_2 != book_id


@pytest.mark.no_test_domain
class TestTutorialCh06(_TutorialBase):
    _chapter_mod = ch06

    def test_events_and_reactions(self):
        domain = ch06.domain
        with domain.domain_context():
            # The added book's event runs BookEventHandler, which creates the Inventory.
            domain.process(
                ch06.AddBook(
                    title="The Great Gatsby",
                    author="F. Scott Fitzgerald",
                    isbn="9780743273565",
                    price_amount=12.99,
                )
            )

            inventories = domain.repository_for(ch06.Inventory).query.all()
            assert inventories.total == 1
            assert inventories.items[0].title == "The Great Gatsby"
            assert inventories.items[0].quantity == 10

            order_id = domain.process(
                ch06.PlaceOrder(
                    customer_name="Alice Johnson",
                    book_title="The Great Gatsby",
                    quantity=2,
                    unit_price_amount=12.99,
                )
            )

            domain.process(ch06.ConfirmOrder(order_id=order_id))
            domain.process(ch06.ShipOrder(order_id=order_id))

            order = domain.repository_for(ch06.Order).get(order_id)
            assert order.status.value == "SHIPPED"
            assert len(order.items) == 1


@pytest.mark.no_test_domain
class TestTutorialCh07(_TutorialBase):
    _chapter_mod = ch07

    def test_projections_and_projectors(self):
        domain = ch07.domain
        with domain.domain_context():
            book_repo = domain.repository_for(ch07.Book)
            catalog_repo = domain.repository_for(ch07.BookCatalog)

            # The domain runs the projector for each added book's event.
            gatsby = ch07.Book.add_to_catalog(
                title="The Great Gatsby",
                author="F. Scott Fitzgerald",
                isbn="9780743273565",
                price=12.99,
            )
            book_repo.add(gatsby)

            brave = ch07.Book.add_to_catalog(
                title="Brave New World",
                author="Aldous Huxley",
                isbn="9780060850524",
                price=14.99,
            )
            book_repo.add(brave)

            all_entries = domain.view_for(ch07.BookCatalog).query.all()
            assert all_entries.total == 2

            # The projector updates the catalog when the price changes.
            gatsby.update_price(15.99)
            book_repo.add(gatsby)

            updated = catalog_repo.get(gatsby.book_id)
            assert updated.price == 15.99
            assert updated.title == "The Great Gatsby"


def _indexes(aggregate_cls) -> dict[tuple[str, ...], bool]:
    """Map each index's fields to whether the index is unique."""
    return {index.fields: index.unique for index in aggregate_cls.meta_.indexes}


@pytest.mark.no_test_domain
class TestTutorialCh08(_TutorialBase):
    _chapter_mod = ch08

    def test_book_declares_its_indexes(self):
        assert _indexes(ch08.Book) == {("author",): False, ("isbn",): True}

    def test_second_book_with_the_same_isbn_is_rejected(self):
        domain = ch08.domain
        with domain.domain_context():
            repo = domain.repository_for(ch08.Book)
            repo.add(
                ch08.Book(isbn="9780441013593", title="Dune", author="Frank Herbert")
            )

            with pytest.raises(ValidationError) as exc:
                repo.add(
                    ch08.Book(
                        isbn="9780441013593", title="Dune again", author="Herbert"
                    )
                )
            assert "isbn" in exc.value.messages


@functools.cache
def _domain_toml(page: str) -> str:
    """Return the source of the one TOML block on a tutorial page."""
    text = (DOCS / "tutorials" / "bookshelf" / page).read_text(encoding="utf-8")
    [block] = extract_toml_blocks(text)
    return block.source


@pytest.mark.no_test_domain
class TestTutorialDomainToml:
    def test_chapter_9_test_section_sets_sync_processing_and_memory(self):
        test_section = tomllib.loads(_domain_toml("09-project-structure.md"))["test"]

        assert test_section == {
            "event_processing": "sync",
            "command_processing": "sync",
            "databases": {"default": {"provider": "memory"}},
        }

    @pytest.mark.parametrize("page", ["08-persistence.md", "09-project-structure.md"])
    def test_config_has_no_debug_key(self, page):
        assert "debug" not in tomllib.loads(_domain_toml(page))

    @pytest.mark.parametrize(
        ("env", "provider"), [("test", "memory"), (None, "postgresql")]
    )
    def test_chapter_9_database_depends_on_protean_env(
        self, monkeypatch, env, provider
    ):
        if env is None:
            monkeypatch.delenv("PROTEAN_ENV", raising=False)
        else:
            monkeypatch.setenv("PROTEAN_ENV", env)

        config = Config2.load_from_dict(
            tomllib.loads(_domain_toml("09-project-structure.md"))
        )

        assert config["databases"]["default"]["provider"] == provider
        assert config["event_processing"] == "sync"
        assert config["command_processing"] == "sync"


@pytest.mark.no_test_domain
class TestTutorialCh09(_TutorialBase):
    _chapter_mod = bookshelf

    def test_book_declares_the_chapter_8_indexes(self):
        assert _indexes(bookshelf.models.Book) == {("author",): False, ("isbn",): True}

    def test_package_registers_every_module(self):
        assert {
            "Book",
            "Order",
            "BookAdded",
            "AddBook",
            "BookCommandHandler",
            "BookCatalog",
            "BookCatalogProjector",
        } <= _BOOKSHELF_REGISTERED

    def test_importing_the_package_alone_registers_nothing(self):
        """``__init__.py`` only creates the domain, and the modules register elements."""
        code = (
            "import bookshelf; print(len(bookshelf.domain.registry._elements_by_name))"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            cwd=_TUTORIAL_DIR,
        )
        assert result.stdout.strip() == "0"

    def test_adding_a_book_fills_inventory_and_catalog(self):
        domain = bookshelf.domain
        with domain.domain_context():
            book_id = domain.process(
                bookshelf.commands.AddBook(
                    title="Dune",
                    author="Frank Herbert",
                    isbn="9780441013593",
                    price_amount=9.99,
                )
            )

            inventory = (
                domain.repository_for(bookshelf.models.Inventory)
                .query.filter(book_id=book_id)
                .all()
            )
            assert inventory.total == 1
            assert inventory.first.quantity == 10

            entry = domain.view_for(bookshelf.projections.BookCatalog).get(book_id)
            assert entry.title == "Dune"
            assert entry.price == 9.99

    def test_updating_a_price_raises_an_event_with_the_book_id(self):
        with bookshelf.domain.domain_context():
            book = bookshelf.models.Book(title="Dune", author="Frank Herbert")
            book.update_price(12.5)

            (event,) = book._events
            assert isinstance(event, bookshelf.events.BookPriceUpdated)
            assert (event.book_id, event.new_price) == (book.book_id, 12.5)


_DUNE = {"title": "Dune", "author": "Frank Herbert", "price_amount": 9.99}


@pytest.mark.no_test_domain
class TestTutorialCh10(_TutorialBase):
    _chapter_mod = bookshelf.api

    def test_chapter_uses_the_package_domain(self):
        assert bookshelf.api.domain is bookshelf.domain

    def test_added_book_shows_in_the_catalog(self):
        client = TestClient(bookshelf.api.app)

        response = client.post(
            "/books",
            json=_DUNE,
        )
        assert response.status_code == 200
        book_id = response.json()["book_id"]

        entry = client.get(f"/catalog/{book_id}")
        assert entry.status_code == 200
        assert entry.json()["title"] == "Dune"
        assert entry.json()["price"] == 9.99

    def test_returned_book_id_loads_the_book(self):
        client = TestClient(bookshelf.api.app)

        response = client.post(
            "/books",
            json=_DUNE,
        )

        with bookshelf.domain.domain_context():
            repo = bookshelf.domain.repository_for(bookshelf.models.Book)
            assert repo.get(response.json()["book_id"]).title == "Dune"

    def test_async_add_book_returns_the_id_of_the_book_it_creates(self, monkeypatch):
        domain = bookshelf.domain
        monkeypatch.setitem(domain.config, "command_processing", "async")
        client = TestClient(bookshelf.api.app)

        response = client.post("/books", json=_DUNE)
        book_id = response.json()["book_id"]

        with domain.domain_context():
            category = f"{bookshelf.models.Book.meta_.stream_category}:command"
            [stored] = domain.event_store.read(category)
            assert stored.data["book_id"] == book_id

    def test_order_is_placed_confirmed_and_shipped(self):
        client = TestClient(bookshelf.api.app)

        placed = client.post(
            "/orders",
            json={
                "customer_name": "Alice",
                "book_title": "The Great Gatsby",
                "quantity": 1,
                "unit_price_amount": 12.99,
            },
        )
        assert placed.status_code == 200
        order_id = placed.json()["order_id"]

        def status() -> str:
            with bookshelf.domain.domain_context():
                repo = bookshelf.domain.repository_for(bookshelf.models.Order)
                return repo.get(order_id).status.value

        assert status() == "PENDING"

        confirmed = client.post(f"/orders/{order_id}/confirm")
        assert confirmed.json() == {"status": "confirmed"}
        assert status() == "CONFIRMED"

        shipped = client.post(f"/orders/{order_id}/ship")
        assert shipped.json() == {"status": "shipped"}
        assert status() == "SHIPPED"


def _assert_passed(result, passed: int) -> None:
    assert result.returncode == 0, result.stdout + result.stderr
    assert outcome_counts(result) == {"passed": passed}


_PYPROJECT_PYTEST = (
    DOCS_SRC / "guides" / "getting-started" / "tutorial" / "pyproject_pytest.toml"
)


def _run_in_fresh_project(tmp_path, pyproject: str) -> subprocess.CompletedProcess[str]:
    """Run the tutorial's tests in a new project folder at ``tmp_path``.

    Copies the tutorial's ``bookshelf`` package and ``tests`` folder into
    ``tmp_path``, writes ``pyproject`` as its ``pyproject.toml`` and the
    chapter 9 configuration as its ``domain.toml``, and runs
    ``python -P -m pytest -p no:cacheprovider -p no:randomly`` there. With
    ``-P`` the working folder stays off ``sys.path``, as it does for the
    bare ``pytest`` command the chapter tells the reader to run. Returns
    the finished process with its output.

    Raises:
        TimeoutError: the run took longer than ``EXAMPLE_TESTS_TIMEOUT``
            seconds. The message holds the output written so far.
    """
    tutorial = DOCS_SRC / "guides" / "getting-started" / "tutorial"
    for folder in ("bookshelf", "tests"):
        shutil.copytree(
            tutorial / folder,
            tmp_path / folder,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    (tmp_path / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    (tmp_path / "domain.toml").write_text(
        _domain_toml("09-project-structure.md"), encoding="utf-8"
    )

    child_env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("PYTEST_")
        and name not in ("PYTHONPATH", "PROTEAN_ENV", "DATABASE_URL")
    }
    child_env["PYTHONDONTWRITEBYTECODE"] = "1"
    # ``python -m`` puts the working folder on ``sys.path``, which would let
    # ``bookshelf`` import without the ``pythonpath`` setting. ``-P`` turns
    # that off, so only the setting under test puts the folder there.
    command = [
        sys.executable,
        "-P",
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        "-p",
        "no:randomly",
    ]
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            cwd=tmp_path,
            env=child_env,
            timeout=EXAMPLE_TESTS_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        # pytest shows the exception message and not its attributes, so
        # the output the child wrote so far goes into the message.
        output = _text(exc.stdout) + _text(exc.stderr)
        raise TimeoutError(
            f"pytest in {tmp_path} ran longer than {EXAMPLE_TESTS_TIMEOUT}s. "
            f"Output so far:\n{output}"
        ) from exc


class TestTutorialCh11:
    """Ch11: The chapter's test files pass against the ``bookshelf`` package.

    The chapter's displayed pytest configuration also runs them in a new
    project folder, and the same folder without its ``pythonpath`` line
    cannot import ``bookshelf``.
    """

    def test_invariants(self):
        result = run_example_tests(
            "guides/getting-started/tutorial/tests/test_invariants.py"
        )
        _assert_passed(result, 2)

    def test_value_objects(self):
        result = run_example_tests(
            "guides/getting-started/tutorial/tests/test_value_objects.py"
        )
        _assert_passed(result, 1)

    def test_commands(self):
        result = run_example_tests(
            "guides/getting-started/tutorial/tests/test_commands.py"
        )
        _assert_passed(result, 2)

    def test_events(self):
        result = run_example_tests(
            "guides/getting-started/tutorial/tests/test_events.py"
        )
        _assert_passed(result, 1)

    def test_projections(self):
        result = run_example_tests(
            "guides/getting-started/tutorial/tests/test_projections.py"
        )
        _assert_passed(result, 1)

    def test_api(self):
        result = run_example_tests("guides/getting-started/tutorial/tests/test_api.py")
        _assert_passed(result, 3)

    def test_integration(self):
        result = run_example_tests(
            "guides/getting-started/tutorial/tests/test_integration.py"
        )
        _assert_passed(result, 1)

    def test_displayed_pytest_config_runs_the_tests_in_a_fresh_project(self, tmp_path):
        pyproject = _PYPROJECT_PYTEST.read_text(encoding="utf-8")

        result = _run_in_fresh_project(tmp_path, pyproject)

        _assert_passed(result, 11)

    def test_fresh_project_without_pythonpath_cannot_import_bookshelf(self, tmp_path):
        lines = _PYPROJECT_PYTEST.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [line for line in lines if not line.startswith("pythonpath")]
        assert len(kept) == len(lines) - 1

        result = _run_in_fresh_project(tmp_path, "".join(kept))

        output = result.stdout + result.stderr
        assert result.returncode != 0, output
        assert "No module named 'bookshelf'" in output, output


@pytest.mark.no_test_domain
class TestTutorialCh12(_TutorialBase):
    _chapter_mod = bookshelf

    def test_async_command_is_stored_not_handled(self):
        domain = bookshelf.domain
        domain.config["command_processing"] = "async"
        try:
            with domain.domain_context():
                ch12.queue_book()

                books = domain.repository_for(bookshelf.models.Book).query.all()
                assert books.total == 0

                category = f"{bookshelf.models.Book.meta_.stream_category}:command"
                stored = domain.event_store.read(category)
                assert [m.metadata.headers.type for m in stored] == [
                    "Bookshelf.AddBook.v1"
                ]
        finally:
            domain.config["command_processing"] = "sync"


@pytest.mark.no_test_domain
class TestTutorialCh13(_TutorialBase):
    _chapter_mod = ch13

    def test_domain_service_confirms_order(self):
        domain = ch13.domain
        with domain.domain_context():
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=10)
            order = ch13.Order(
                customer_name="Alice",
                items=[
                    ch13.OrderItem(
                        book_title="Dune",
                        quantity=2,
                        unit_price=ch13.Money(amount=15.99),
                    )
                ],
            )

            service = ch13.OrderFulfillmentService(order, [inv])
            service.confirm_order()

            assert order.status == "CONFIRMED"
            # The service does not change the stock. Inventory reserves it later,
            # through the OrderConfirmed event.
            assert inv.quantity == 10
            assert [type(e) for e in order._events] == [ch13.OrderConfirmed]
            assert order._events[0].items == [{"book_title": "Dune", "quantity": 2}]
            # Chapter 6's notification handler reads customer_name
            assert order._events[0].customer_name == "Alice"

    def test_domain_service_rejects_insufficient_stock(self):
        domain = ch13.domain
        with domain.domain_context():
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=1)
            order = ch13.Order(
                customer_name="Alice",
                items=[
                    ch13.OrderItem(
                        book_title="Dune",
                        quantity=5,
                        unit_price=ch13.Money(amount=15.99),
                    )
                ],
            )

            service = ch13.OrderFulfillmentService(order, [inv])
            with pytest.raises(ValidationError) as exc_info:
                service.confirm_order()
            assert "Insufficient stock" in str(exc_info.value.messages)

    def test_domain_service_via_command(self):
        domain = ch13.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch13.Inventory)
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv_repo.add(inv)

            order_repo = domain.repository_for(ch13.Order)
            order = ch13.Order(
                customer_name="Alice",
                items=[
                    ch13.OrderItem(
                        book_title="Dune",
                        quantity=3,
                        unit_price=ch13.Money(amount=15.99),
                    )
                ],
            )
            order_repo.add(order)

            domain.process(ch13.ConfirmOrder(order_id=order.order_id))

            confirmed = order_repo.get(order.order_id)
            assert confirmed.status == "CONFIRMED"

            # OrderEventHandler issues ReserveInventory on OrderConfirmed.
            # InventoryCommandHandler then reserves the stock.
            updated_inv = inv_repo.get(inv.inventory_id)
            assert updated_inv.quantity == 7  # 10 - 3
            assert updated_inv.reserved_order_ids == [order.order_id]

            confirmations = [
                event
                for event in (
                    message.to_domain_object()
                    for message in domain.event_store.read("$all")
                )
                if isinstance(event, ch13.OrderConfirmed)
            ]
            assert [(e.order_id, e.items) for e in confirmations] == [
                (order.order_id, [{"book_title": "Dune", "quantity": 3}])
            ]
            category = f"{ch13.Inventory.meta_.stream_category}:command"
            reservations = [
                message.to_domain_object()
                for message in domain.event_store.read(category)
            ]
            assert [(c.order_id, c.book_title, c.quantity) for c in reservations] == [
                (order.order_id, "Dune", 3)
            ]

    def test_page_tests_pass(self):
        ch13.test_confirm_order_with_stock()
        ch13.test_confirm_order_out_of_stock()

    def test_repeated_confirm_order_raises_one_order_confirmed(self):
        domain = ch13.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch13.Inventory)
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv_repo.add(inv)
            order = ch13.Order(
                customer_name="Alice",
                items=[
                    ch13.OrderItem(
                        book_title="Dune",
                        quantity=3,
                        unit_price=ch13.Money(amount=15.99),
                    )
                ],
            )
            domain.repository_for(ch13.Order).add(order)

            for _ in range(2):
                domain.process(ch13.ConfirmOrder(order_id=order.order_id))

            confirmations = [
                event
                for event in (
                    message.to_domain_object()
                    for message in domain.event_store.read("$all")
                )
                if isinstance(event, ch13.OrderConfirmed)
                and event.order_id == order.order_id
            ]
            assert len(confirmations) == 1
            assert inv_repo.get(inv.inventory_id).quantity == 7

    def test_confirm_order_handler_persists_only_the_order(self, monkeypatch):
        sdk_trace = pytest.importorskip("opentelemetry.sdk.trace")
        export = pytest.importorskip("opentelemetry.sdk.trace.export")
        in_memory = pytest.importorskip(
            "opentelemetry.sdk.trace.export.in_memory_span_exporter"
        )
        domain = ch13.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch13.Inventory)
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv_repo.add(inv)
            order_repo = domain.repository_for(ch13.Order)
            order = ch13.Order(
                customer_name="Alice",
                items=[
                    ch13.OrderItem(
                        book_title="Dune",
                        quantity=3,
                        unit_price=ch13.Money(amount=15.99),
                    )
                ],
            )
            order_repo.add(order)

            # With async event processing the OrderConfirmed reaction does not
            # run here, so only what the command handler wrote is visible.
            monkeypatch.setitem(domain.config, "event_processing", "async")
            exporter = in_memory.InMemorySpanExporter()
            provider = sdk_trace.TracerProvider()
            provider.add_span_processor(export.SimpleSpanProcessor(exporter))
            monkeypatch.setattr(
                domain, "_otel_tracer_provider", provider, raising=False
            )
            monkeypatch.setattr(domain, "_otel_init_attempted", True)
            domain.process(ch13.ConfirmOrder(order_id=order.order_id))

            assert order_repo.get(order.order_id).status == "CONFIRMED"
            assert inv_repo.get(inv.inventory_id).quantity == 10
            # A save of an unchanged Inventory writes nothing, so count the
            # repository.add calls to catch a handler that saves one anyway.
            saved = [
                span.attributes["protean.aggregate.type"]
                for span in exporter.get_finished_spans()
                if span.name == "protean.repository.add"
            ]
            assert saved == ["Order"]

    def test_redelivered_reservation_is_skipped(self):
        domain = ch13.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch13.Inventory)
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv_repo.add(inv)

            command = ch13.ReserveInventory(
                order_id="order-1", book_title="Dune", quantity=3
            )
            domain.process(command)
            domain.process(command)

            updated = inv_repo.get(inv.inventory_id)
            assert updated.quantity == 7
            assert updated.reserved_order_ids == ["order-1"]

    def _order_with_two_dune_lines(self):
        return ch13.Order(
            customer_name="Alice",
            items=[
                ch13.OrderItem(
                    book_title="Dune", quantity=2, unit_price=ch13.Money(amount=15.99)
                ),
                ch13.OrderItem(
                    book_title="Dune", quantity=3, unit_price=ch13.Money(amount=15.99)
                ),
            ],
        )

    def test_two_lines_for_the_same_book_both_reserve(self):
        domain = ch13.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch13.Inventory)
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv_repo.add(inv)
            order_repo = domain.repository_for(ch13.Order)
            order = self._order_with_two_dune_lines()
            order_repo.add(order)

            domain.process(ch13.ConfirmOrder(order_id=order.order_id))

            updated = inv_repo.get(inv.inventory_id)
            assert updated.quantity == 5  # 10 - 2 - 3
            assert updated.reserved_order_ids == [order.order_id]
            category = f"{ch13.Inventory.meta_.stream_category}:command"
            reservations = [
                message.to_domain_object()
                for message in domain.event_store.read(category)
            ]
            assert [(c.order_id, c.book_title, c.quantity) for c in reservations] == [
                (order.order_id, "Dune", 5)
            ]

    def test_service_checks_lines_for_the_same_book_together(self):
        domain = ch13.domain
        with domain.domain_context():
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=4)
            order = self._order_with_two_dune_lines()

            service = ch13.OrderFulfillmentService(order, [inv])
            with pytest.raises(ValidationError) as exc_info:
                service.confirm_order()
            assert exc_info.value.messages == {
                "_entity": ["Insufficient stock for 'Dune': 4 available, 5 requested"]
            }
            assert order.status == "PENDING"

    def test_reservation_after_the_check_can_still_fail(self, monkeypatch):
        domain = ch13.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch13.Inventory)
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv_repo.add(inv)
            order_repo = domain.repository_for(ch13.Order)
            orders = []
            for quantity in (8, 5):
                order = ch13.Order(
                    customer_name="Alice",
                    items=[
                        ch13.OrderItem(
                            book_title="Dune",
                            quantity=quantity,
                            unit_price=ch13.Money(amount=15.99),
                        )
                    ],
                )
                order_repo.add(order)
                orders.append(order)

            # Hold back the reservations so both orders see 10 in stock.
            monkeypatch.setitem(domain.config, "event_processing", "async")
            for order in orders:
                domain.process(ch13.ConfirmOrder(order_id=order.order_id))
            monkeypatch.setitem(domain.config, "event_processing", "sync")

            domain.process(
                ch13.ReserveInventory(
                    order_id=orders[0].order_id, book_title="Dune", quantity=8
                )
            )
            with pytest.raises(ValidationError) as exc_info:
                domain.process(
                    ch13.ReserveInventory(
                        order_id=orders[1].order_id, book_title="Dune", quantity=5
                    )
                )
            assert exc_info.value.messages == {
                "quantity": ["Insufficient stock: 2 available, 5 requested"]
            }

            assert [order_repo.get(o.order_id).status for o in orders] == [
                "CONFIRMED",
                "CONFIRMED",
            ]
            updated = inv_repo.get(inv.inventory_id)
            assert updated.quantity == 2
            assert updated.reserved_order_ids == [orders[0].order_id]

    def test_out_of_stock_command_leaves_both_unchanged(self):
        domain = ch13.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch13.Inventory)
            inv = ch13.Inventory(book_id="book-1", title="Dune", quantity=1)
            inv_repo.add(inv)
            order_repo = domain.repository_for(ch13.Order)
            order = ch13.Order(
                customer_name="Alice",
                items=[
                    ch13.OrderItem(
                        book_title="Dune",
                        quantity=5,
                        unit_price=ch13.Money(amount=15.99),
                    )
                ],
            )
            order_repo.add(order)

            # The pre-invariant rejects the command before anything changes.
            with pytest.raises(ValidationError) as exc_info:
                domain.process(ch13.ConfirmOrder(order_id=order.order_id))
            assert "Insufficient stock" in str(exc_info.value.messages)

            assert order_repo.get(order.order_id).status == "PENDING"
            assert inv_repo.get(inv.inventory_id).quantity == 1


@pytest.mark.no_test_domain
class TestTutorialCh14(_TutorialBase):
    _chapter_mod = ch14

    def test_subscriber_translates_new_book_webhook(self):
        domain = ch14.domain
        with domain.domain_context():
            ch14.BookSupplyWebhookSubscriber()(
                {
                    "event_type": "new_book_available",
                    "title": "War and Peace",
                    "author": "Leo Tolstoy",
                    "isbn": "9780199232765",
                    "price": 18.99,
                }
            )

            books = domain.repository_for(ch14.Book).query.all().items
            assert [(b.title, b.author, b.isbn, b.price) for b in books] == [
                ("War and Peace", "Leo Tolstoy", "9780199232765", 18.99)
            ]

    def test_subscriber_translates_stock_replenished_webhook(self):
        domain = ch14.domain
        with domain.domain_context():
            inv = ch14.Inventory(book_id="book-1", title="War and Peace", quantity=5)
            inv_repo = domain.repository_for(ch14.Inventory)
            inv_repo.add(inv)

            ch14.BookSupplyWebhookSubscriber()(
                {
                    "event_type": "stock_replenished",
                    "book_id": inv.book_id,
                    "quantity": 20,
                }
            )

            assert inv_repo.get(inv.inventory_id).quantity == 25

    def test_page_test_passes(self):
        with ch14.domain.domain_context():
            ch14.test_new_book_available_webhook()


@pytest.mark.no_test_domain
class TestTutorialCh15(_TutorialBase):
    _chapter_mod = ch15

    def test_fact_events_and_report_projection(self):
        domain = ch15.domain
        with domain.domain_context():
            book_repo = domain.repository_for(ch15.Book)

            # Adding the book produces two events: the BookAdded delta event and a
            # fact event.
            gatsby = ch15.Book(
                title="The Great Gatsby",
                author="F. Scott Fitzgerald",
                isbn="9780743273565",
                price=ch15.Money(amount=12.99),
            )
            gatsby.add_to_catalog()
            book_repo.add(gatsby)

            # The price change raises another fact event with the complete state.
            gatsby.update_price(15.99)
            book_repo.add(gatsby)

            fact_stream = f"{ch15.Book.meta_.stream_category}-fact-{gatsby.book_id}"
            fact_messages = domain.event_store.read(fact_stream)
            assert len(fact_messages) == 2  # One per state change

            last_fact = fact_messages[-1].to_domain_object()
            assert last_fact.price.amount == 15.99
            assert last_fact.title == "The Great Gatsby"

    def test_report_stores_an_empty_isbn_for_a_book_without_one(self):
        domain = ch15.domain
        with domain.domain_context():
            book = ch15.Book(
                title="Dune", author="Frank Herbert", price=ch15.Money(amount=9.99)
            )
            domain.repository_for(ch15.Book).add(book)

            report = domain.repository_for(ch15.BookReport).get(book.book_id)
            assert report.title == "Dune"
            assert report.price == 9.99
            assert report.isbn == ""

    def test_report_handler_lets_a_load_failure_propagate(self, monkeypatch):
        domain = ch15.domain
        with domain.domain_context():
            book = ch15.Book(title="Dune", author="Frank Herbert")
            domain.repository_for(ch15.Book).add(book)
            fact = latest_fact_event(domain, ch15.Book, book.book_id)
            fail_repository_loads(monkeypatch, domain.repository_for(ch15.BookReport))

            with pytest.raises(ConnectionError, match="database unavailable"):
                ch15.BookReportHandler().on_book_fact(fact)

    def test_report_has_no_price_for_a_book_without_one(self):
        domain = ch15.domain
        with domain.domain_context():
            book = ch15.Book(title="Dune", author="Frank Herbert")
            domain.repository_for(ch15.Book).add(book)

            report = domain.repository_for(ch15.BookReport).get(book.book_id)
            assert report.price is None

    def test_report_keeps_a_price_of_zero(self):
        domain = ch15.domain
        with domain.domain_context():
            book = ch15.Book(
                title="Dune",
                author="Frank Herbert",
                price=ch15.Money(amount=0),
            )
            domain.repository_for(ch15.Book).add(book)

            report = domain.repository_for(ch15.BookReport).get(book.book_id)
            assert report.price == 0


_BOOK_CLASS = re.compile(
    r"^class Book\(\n.*?(?=^domain\.register\(Book\)$)", re.MULTILINE | re.DOTALL
)


def _snippet(chapter: str, region: str) -> str:
    """Return the text a chapter page shows for one region of its ``domain.py``."""
    source = (Path(_TUTORIAL_DIR) / chapter / "domain.py").read_text(encoding="utf-8")
    _, _, rest = source.partition(f"# --8<-- [start:{region}]\n")
    text, end, _ = rest.partition(f"# --8<-- [end:{region}]")
    assert text and end, f"{chapter} has no region {region}"
    return text


@pytest.fixture
def package_project(tmp_path, monkeypatch):
    """Return a project folder that holds the ``bookshelf`` package and chapter 9's config.

    ``import bookshelf`` in the test loads the copy. The original modules come
    back after the test.
    """
    shutil.copytree(
        Path(_TUTORIAL_DIR) / "bookshelf",
        tmp_path / "bookshelf",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (tmp_path / "domain.toml").write_text(
        _domain_toml("09-project-structure.md"), encoding="utf-8"
    )
    monkeypatch.setenv("PROTEAN_ENV", "test")
    monkeypatch.syspath_prepend(str(tmp_path))
    originals = {
        name: module
        for name, module in sys.modules.items()
        if name.partition(".")[0] == "bookshelf"
    }
    for name in originals:
        del sys.modules[name]

    yield tmp_path

    copies = [name for name in sys.modules if name.partition(".")[0] == "bookshelf"]
    for name in copies:
        del sys.modules[name]
    sys.modules.update(originals)


@pytest.mark.no_test_domain
class TestTutorialCh15InThePackage:
    """The chapter's snippets, added to the ``bookshelf`` package as the page says."""

    @staticmethod
    def _add_chapter_15(project: Path, handler_chapter: str) -> None:
        package = project / "bookshelf"
        models = (package / "models.py").read_text(encoding="utf-8")
        models, replaced = _BOOK_CLASS.subn(
            lambda _: _snippet("ch15", "aggregate"), models
        )
        assert replaced == 1
        (package / "models.py").write_text(models, encoding="utf-8")

        with (package / "projections.py").open("a", encoding="utf-8") as file:
            file.write(_snippet("ch15", "projection"))

        page = (DOCS / "tutorials/bookshelf/15-fact-events.md").read_text(
            encoding="utf-8"
        )
        [import_line] = re.findall(
            r"^from bookshelf\.projections import .+\n", page, re.MULTILINE
        )
        handlers = (package / "handlers.py").read_text(encoding="utf-8")
        (package / "handlers.py").write_text(
            import_line + handlers + _snippet(handler_chapter, "handler"),
            encoding="utf-8",
        )

    @pytest.mark.parametrize("handler_chapter", ["ch15", "ch17"])
    def test_report_follows_the_package_book(self, package_project, handler_chapter):
        """The report handler reads the ``Money`` price of the package's ``Book`` (#2963)."""
        self._add_chapter_15(package_project, handler_chapter)
        package = importlib.import_module("bookshelf")
        assert Path(package.__file__).is_relative_to(package_project)
        domain = package.domain
        domain.init()
        try:
            commands = importlib.import_module("bookshelf.commands")
            models = importlib.import_module("bookshelf.models")
            projections = importlib.import_module("bookshelf.projections")
            with domain.domain_context():
                book_id = domain.process(
                    commands.AddBook(title="Dune", author="Herbert", price_amount=9.99)
                )
                reports = domain.repository_for(projections.BookReport)
                assert reports.get(book_id).price == 9.99

                repo = domain.repository_for(models.Book)
                book = repo.get(book_id)
                book.update_price(12.5)
                repo.add(book)
                report = reports.get(book_id)
                assert (report.title, report.price) == ("Dune", 12.5)
        finally:
            domain.close()


@pytest.mark.no_test_domain
class TestTutorialPackageInitialisesOnce:
    """The domain runs ``init()`` once under ``protean server`` and under an ASGI server."""

    def test_protean_server_registers_each_element_once(self, package_project):
        """``protean server`` imports ``api.py``, which must not call ``init()`` (#2963)."""
        # A second ``init()`` replaces the outbox elements, which exist only with
        # stream subscriptions.
        (package_project / "domain.toml").write_text(
            '[server]\ndefault_subscription_type = "stream"\n', encoding="utf-8"
        )
        protean = shutil.which("protean", path=str(Path(sys.executable).parent))
        assert protean is not None
        # The test environment logs warnings only, and the server logs its start
        # at info level.
        env = {k: v for k, v in os.environ.items() if k != "PROTEAN_ENV"}

        result = subprocess.run(
            [protean, "server", "--domain", "bookshelf", "--test-mode"],
            capture_output=True,
            text=True,
            check=False,
            cwd=package_project,
            env=env,
            timeout=EXAMPLE_TESTS_TIMEOUT,
        )

        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        assert "engine.subscription_started" in output
        assert "Replacing Element" not in output

    def test_starting_the_api_initialises_the_domain_and_serves_routes(
        self, package_project
    ):
        api = importlib.import_module("bookshelf.api")
        assert Path(api.__file__).is_relative_to(package_project)
        with patch.object(api.domain, "init", wraps=api.domain.init) as init:
            with TestClient(api.app) as client:
                assert init.call_count == 1
                book_id = client.post("/books", json=_DUNE).json()["book_id"]
                assert client.get(f"/catalog/{book_id}").json()["title"] == "Dune"


@pytest.mark.no_test_domain
class TestTutorialCh16(_TutorialBase):
    _chapter_mod = bookshelf

    def test_trace_prints_the_command_and_its_event(self, capsys):
        with bookshelf.domain.domain_context():
            trace_id = ch16.add_traced_book()
            tree = ch16.print_trace(trace_id)

        assert tree is not None
        assert capsys.readouterr().out.splitlines() == [
            "Bookshelf.AddBook.v1 (COMMAND)",
            "  Bookshelf.BookAdded.v1 (EVENT)",
        ]

    def test_unknown_correlation_id_prints_nothing(self, capsys):
        with bookshelf.domain.domain_context():
            assert ch16.print_trace("no-such-trace") is None
        assert capsys.readouterr().out == ""


@pytest.mark.no_test_domain
class TestTutorialCh19(_TutorialBase):
    _chapter_mod = ch19

    def test_priority_lanes_context_manager(self):
        from protean.utils.processing import Priority, processing_priority

        domain = ch19.domain
        with domain.domain_context():
            book = ch19.Book(
                title="Normal Book",
                author="Author",
                price=9.99,
            )
            repo = domain.repository_for(ch19.Book)
            repo.add(book)

            saved = repo.get(book.book_id)
            assert saved.title == "Normal Book"

            # The test checks only that a save inside the block works, and asserts no priority.
            with processing_priority(Priority.BULK):
                bulk_book = ch19.Book(
                    title="Bulk Imported Book",
                    author="Bulk Author",
                    price=5.99,
                )
                repo.add(bulk_book)

            saved_bulk = repo.get(bulk_book.book_id)
            assert saved_bulk.title == "Bulk Imported Book"

    @staticmethod
    def _outbox_priorities(run, tmp_path) -> dict[str, int]:
        """Run ``run`` on a fresh copy of the chapter with the outbox on.

        Maps the title of each ``BookAdded`` event to the priority its outbox
        row carries. A fresh copy keeps the outbox off the shared chapter
        domain. Commands are handled in-process, as the server would handle
        them, so the handler's events reach the outbox.
        """
        # The copy sits in its own folder, because the shared chapter domain
        # has already initialised the chapter's folder.
        copy = tmp_path / "ch19" / "domain.py"
        copy.parent.mkdir()
        shutil.copy(DOCS_SRC / "guides/getting-started/tutorial/ch19/domain.py", copy)
        chapter = load_example("ch19/domain.py", root=tmp_path)
        domain = chapter.domain
        domain.config["enable_outbox"] = True
        domain.config["command_processing"] = "sync"
        domain._initialize()
        with domain.domain_context():
            run(chapter)
            rows = domain._get_outbox_repo("default")._dao.query.all().items
        return {row.data["title"]: row.priority for row in rows}

    def test_import_runs_at_bulk_priority(self, tmp_path, capsys):
        csv_path = tmp_path / "vintage_press.csv"
        csv_path.write_text(
            "title,author,isbn,price\n"
            "Homage to Catalonia,George Orwell,9780141183053,22.50\n"
            "Down and Out in Paris and London,George Orwell,,11.00\n"
        )

        priorities = self._outbox_priorities(
            lambda chapter: chapter.import_catalog(str(csv_path)), tmp_path
        )

        assert priorities == {
            "Homage to Catalonia": Priority.BULK.value,
            "Down and Out in Paris and London": Priority.BULK.value,
        }
        assert capsys.readouterr().out.splitlines() == [
            "Import complete: 2 books imported with BULK priority."
        ]

    def test_per_command_priority(self, tmp_path):
        def run(chapter):
            chapter.add_bulk_book()
            chapter.domain.process(
                chapter.AddBook(title="Walden", author="Thoreau", price_amount=8.0)
            )

        priorities = self._outbox_priorities(run, tmp_path)

        assert priorities == {"...": Priority.BULK.value, "Walden": 0}

    def test_queued_command_keeps_its_priority(self):
        domain = ch19.domain
        domain.config["command_processing"] = "async"
        try:
            with domain.domain_context():
                ch19.add_bulk_book()
                category = f"{ch19.Book.meta_.stream_category}:command"
                stored = domain.event_store.read(category)
        finally:
            domain.config["command_processing"] = "sync"

        assert [m.metadata.headers.type for m in stored] == [ch19.AddBook.__type__]
        assert stored[0].metadata.domain.priority == Priority.BULK.value


@pytest.mark.no_test_domain
class TestTutorialCh20(_TutorialBase):
    _chapter_mod = ch20

    def test_aggregates_and_events(self):
        domain = ch20.domain
        with domain.domain_context():
            # OrderConfirmed keeps the shape it has in chapter 13.
            order = ch20.Order(
                customer_name="Alice",
                shipping_address="123 Main St",
                items=[
                    ch20.OrderItem(
                        book_title="Dune",
                        quantity=2,
                        unit_price=ch20.Money(amount=15.99),
                    )
                ],
            )
            order.confirm()
            assert order.status == "CONFIRMED"
            assert len(order._events) == 1
            assert order._events[0].__class__.__name__ == "OrderConfirmed"
            assert order._events[0].customer_name == "Alice"
            assert order._events[0].items == [{"book_title": "Dune", "quantity": 2}]

            inv = ch20.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv.reserve("order-1", 3)
            assert inv.quantity == 7
            assert len(inv._events) == 1
            assert inv._events[0].__class__.__name__ == "InventoryReserved"
            assert inv._events[0].order_id == "order-1"
            assert inv._events[0].book_title == "Dune"

            shipment = ch20.Shipment(order_id=order.order_id)
            shipment.create_shipment("123 Main St")
            assert shipment.status == "CREATED"
            assert shipment.tracking_number is not None
            assert len(shipment._events) == 1
            assert shipment._events[0].__class__.__name__ == "ShipmentCreated"

    def test_shipment_failure(self):
        domain = ch20.domain
        with domain.domain_context():
            shipment = ch20.Shipment(order_id="order-1")
            shipment.create_shipment("")  # An empty address fails.
            assert shipment.status == "FAILED"
            assert len(shipment._events) == 1
            assert shipment._events[0].__class__.__name__ == "ShipmentFailed"

    def test_chapter_happy_path(self):
        ch20.test_fulfillment_happy_path()

    def test_chapter_compensation(self):
        ch20.test_fulfillment_compensation()

    def _confirm(self, address):
        order_repo = ch20.domain.repository_for(ch20.Order)
        order = ch20.Order(
            customer_name="Alice",
            shipping_address=address,
            items=[
                ch20.OrderItem(
                    book_title=title, quantity=quantity, unit_price=ch20.Money(amount=1)
                )
                for title, quantity in (("Dune", 2), ("Dune", 3), ("Emma", 1))
            ],
        )
        order_repo.add(order)
        order.confirm()
        order_repo.add(order)
        return order_repo.get(order.order_id)

    def test_process_manager_reserves_every_title_before_shipping(self):
        domain = ch20.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch20.Inventory)
            dune = ch20.Inventory(book_id="book-1", title="Dune", quantity=10)
            emma = ch20.Inventory(book_id="book-2", title="Emma", quantity=10)
            inv_repo.add(dune)
            inv_repo.add(emma)

            order = self._confirm("123 Main St")

            assert order.status == "COMPLETED"
            assert inv_repo.get(dune.inventory_id).quantity == 5
            assert inv_repo.get(emma.inventory_id).quantity == 9
            shipments = (
                domain.repository_for(ch20.Shipment)
                .query.filter(order_id=order.order_id)
                .all()
                .items
            )
            assert [s.status for s in shipments] == ["CREATED"]

    def test_failed_shipment_releases_every_title(self):
        domain = ch20.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch20.Inventory)
            dune = ch20.Inventory(book_id="book-1", title="Dune", quantity=10)
            emma = ch20.Inventory(book_id="book-2", title="Emma", quantity=10)
            inv_repo.add(dune)
            inv_repo.add(emma)

            order = self._confirm("")

            assert order.status == "CANCELLED"
            assert inv_repo.get(dune.inventory_id).quantity == 10
            assert inv_repo.get(emma.inventory_id).quantity == 10
            assert inv_repo.get(dune.inventory_id).reserved_quantities == {}

    def test_second_release_changes_nothing(self):
        domain = ch20.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch20.Inventory)
            inv = ch20.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv_repo.add(inv)
            domain.process(
                ch20.ReserveInventory(order_id="order-1", book_title="Dune", quantity=3)
            )

            release = ch20.ReleaseInventory(order_id="order-1", book_title="Dune")
            domain.process(release)
            domain.process(release)

            assert inv_repo.get(inv.inventory_id).quantity == 10

    def test_reservation_after_release_changes_nothing(self):
        domain = ch20.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch20.Inventory)
            inv = ch20.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv_repo.add(inv)
            reserve = ch20.ReserveInventory(
                order_id="order-1", book_title="Dune", quantity=3
            )

            domain.process(reserve)
            domain.process(ch20.ReleaseInventory(order_id="order-1", book_title="Dune"))
            domain.process(reserve)

            # A release that arrives before its reservation blocks it too.
            domain.process(ch20.ReleaseInventory(order_id="order-2", book_title="Dune"))
            domain.process(
                ch20.ReserveInventory(order_id="order-2", book_title="Dune", quantity=4)
            )

            assert inv_repo.get(inv.inventory_id).quantity == 10
            assert inv_repo.get(inv.inventory_id).reserved_quantities == {}

    def test_release_returns_the_quantity_reserved(self):
        domain = ch20.domain
        with domain.domain_context():
            inv_repo = domain.repository_for(ch20.Inventory)
            inv = ch20.Inventory(book_id="book-1", title="Dune", quantity=10)
            inv_repo.add(inv)
            domain.process(
                ch20.ReserveInventory(order_id="order-1", book_title="Dune", quantity=1)
            )
            domain.process(
                ch20.ReserveInventory(order_id="order-2", book_title="Dune", quantity=2)
            )

            domain.process(ch20.ReleaseInventory(order_id="order-1", book_title="Dune"))

            assert inv_repo.get(inv.inventory_id).quantity == 8
            assert inv_repo.get(inv.inventory_id).reserved_quantities == {"order-2": 2}

    def test_repeated_reservation_event_creates_no_second_shipment(self):
        domain = ch20.domain
        with domain.domain_context():
            order = ch20.Order(customer_name="Alice", shipping_address="1 Main St")
            domain.repository_for(ch20.Order).add(order)

            # Every title is already counted and the CreateShipment is in flight,
            # so a repeat of the last InventoryReserved must not send another.
            manager = ch20.OrderFulfillmentPM(
                order_id=order.order_id,
                items=[{"book_title": "Dune", "quantity": 2}],
                awaiting_titles=[],
            )
            manager.on_inventory_reserved(
                ch20.InventoryReserved(
                    order_id=order.order_id, book_title="Dune", quantity=2
                )
            )

            shipments = (
                domain.repository_for(ch20.Shipment)
                .query.filter(order_id=order.order_id)
                .all()
                .items
            )
            assert shipments == []

    def test_repeated_create_shipment_creates_one(self):
        domain = ch20.domain
        with domain.domain_context():
            command = ch20.CreateShipment(order_id="order-1", address="1 Main St")
            domain.process(command)
            domain.process(command)

            shipments = (
                domain.repository_for(ch20.Shipment)
                .query.filter(order_id="order-1")
                .all()
                .items
            )
            assert [s.status for s in shipments] == ["CREATED"]


@pytest.mark.no_test_domain
class TestTutorialCh21(_TutorialBase):
    _chapter_mod = ch21

    def test_cross_aggregate_projection(self):
        domain = ch21.domain
        with domain.domain_context():
            # The projector creates the StorefrontView entry from the BookAdded event.
            book = ch21.Book(
                title="The Great Gatsby",
                author="F. Scott Fitzgerald",
                isbn="9780743273565",
                price=12.99,
            )
            book.raise_(
                ch21.BookAdded(
                    book_id=book.book_id,
                    title=book.title,
                    author=book.author,
                    price=book.price,
                )
            )
            domain.repository_for(ch21.Book).add(book)

            storefront_repo = domain.repository_for(ch21.StorefrontView)
            entry = storefront_repo.get(book.book_id)
            assert entry.title == "The Great Gatsby"
            assert entry.price == 12.99
            assert entry.in_stock is False
            assert entry.quantity == 0

            # The projector updates the entry from the InventoryStocked event.
            inv = ch21.Inventory(
                book_id=book.book_id,
                title="The Great Gatsby",
                quantity=25,
            )
            inv.raise_(
                ch21.InventoryStocked(
                    book_id=book.book_id,
                    title="The Great Gatsby",
                    quantity=25,
                )
            )
            domain.repository_for(ch21.Inventory).add(inv)

            updated = storefront_repo.get(book.book_id)
            assert updated.quantity == 25
            assert updated.in_stock is True

    def test_projector_lets_a_load_failure_propagate(self, monkeypatch):
        domain = ch21.domain
        with domain.domain_context():
            storefront = domain.repository_for(ch21.StorefrontView)
            storefront.add(
                ch21.StorefrontView(
                    book_id="b1", title="The Great Gatsby", author="F. Scott Fitzgerald"
                )
            )
            stocked = ch21.InventoryStocked(
                book_id="b1", title="The Great Gatsby", quantity=25
            )
            fail_repository_loads(
                monkeypatch, domain.repository_for(ch21.StorefrontView)
            )

            with pytest.raises(ConnectionError, match="database unavailable"):
                ch21.StorefrontProjector().on_inventory_stocked(stocked)

    def test_projector_skips_stock_for_a_book_not_in_the_storefront(self):
        domain = ch21.domain
        with domain.domain_context():
            stocked = ch21.InventoryStocked(
                book_id="b1", title="The Great Gatsby", quantity=25
            )

            ch21.StorefrontProjector().on_inventory_stocked(stocked)

            assert domain.repository_for(ch21.StorefrontView).get_or_none("b1") is None

    def test_view_for_storefront(self):
        domain = ch21.domain
        with domain.domain_context():
            for title, author, price in [
                ("Book A", "Author A", 10.0),
                ("Book B", "Author B", 20.0),
            ]:
                book = ch21.Book(title=title, author=author, price=price)
                book.raise_(
                    ch21.BookAdded(
                        book_id=book.book_id,
                        title=title,
                        author=author,
                        price=price,
                    )
                )
                domain.repository_for(ch21.Book).add(book)

            results = domain.view_for(ch21.StorefrontView).query.all()
            assert results.total == 2

    def _add_books(self, books):
        for title, author, price in books:
            book = ch21.Book(title=title, author=author, price=price)
            book.raise_(
                ch21.BookAdded(
                    book_id=book.book_id, title=title, author=author, price=price
                )
            )
            ch21.domain.repository_for(ch21.Book).add(book)

    def test_query_patterns(self, capsys):
        domain = ch21.domain
        with domain.domain_context():
            self._add_books(
                [
                    ("1984", "George Orwell", 14.99),
                    ("Animal Farm", "George Orwell", 9.99),
                    ("Homage to Catalonia", "George Orwell", 22.50),
                    ("Dune", "Frank Herbert", 9.99),
                    ("Lost Pages", "Unknown", 5.00),
                ]
            )
            for n in range(7):
                self._add_books([(f"Filler {n}", "Frank Herbert", 30.0 + n)])

            by_orwell, cheap_orwell = ch21.filter_books()
            assert by_orwell.total == 3
            assert sorted(b.title for b in cheap_orwell.items) == [
                "1984",
                "Animal Farm",
            ]

            catalog = domain.view_for(ch21.StorefrontView)
            known = ch21.exclude_unknown(catalog)
            assert known.total == 11
            assert "Lost Pages" not in [b.title for b in known.items]

            cheapest, dearest, by_author = ch21.order_books(catalog)
            assert cheapest.first.title == "Lost Pages"
            assert dearest.first.title == "Filler 6"
            assert [b.author for b in by_author.items][:2] == [
                "Frank Herbert",
                "Frank Herbert",
            ]
            assert by_author.first.title == "Filler 6"

            page1, page2 = ch21.paginate(catalog)
            assert len(page1.items) == 10
            assert len(page2.items) == 2
            assert capsys.readouterr().out.splitlines() == [
                "1",
                "10",
                "2",
                "True",
                "2",
                "True",
            ]

            chained = ch21.cheapest_orwell_books(catalog)
            assert [b.title for b in chained.items] == ["1984", "Animal Farm"]

    def test_chaining_stops_at_the_limit(self):
        domain = ch21.domain
        with domain.domain_context():
            self._add_books(
                [(f"Essay {n:02d}", "George Orwell", 5.0 + n) for n in range(12)]
            )
            self._add_books([("Homage to Catalonia", "George Orwell", 22.50)])

            chained = ch21.cheapest_orwell_books(domain.view_for(ch21.StorefrontView))

            # The chained query returns at most ten books, most expensive first.
            assert [b.title for b in chained.items] == [
                f"Essay {n:02d}" for n in range(11, 1, -1)
            ]

    def test_query_set_blocks_writes(self):
        domain = ch21.domain
        with domain.domain_context():
            self._add_books([("Dune", "Frank Herbert", 9.99)])
            catalog = domain.view_for(ch21.StorefrontView)
            assert ch21.try_to_write(catalog) == ["update", "delete"]
            assert catalog.query.all().first.price == 9.99
            with pytest.raises(NotSupportedError):
                catalog.query.update(price=0)
            with pytest.raises(NotSupportedError):
                catalog.query.delete()

    def test_storefront_endpoint(self):
        domain = ch21.domain
        with domain.domain_context():
            self._add_books(
                [
                    ("Animal Farm", "George Orwell", 9.99),
                    ("1984", "George Orwell", 14.99),
                    ("Dune", "Frank Herbert", 8.99),
                ]
            )
            storefront = domain.repository_for(ch21.StorefrontView)
            dune = storefront.query.filter(title="Dune").all().first
            inventory = ch21.Inventory(book_id=dune.book_id, title="Dune", quantity=4)
            inventory.raise_(
                ch21.InventoryStocked(book_id=dune.book_id, title="Dune", quantity=4)
            )
            domain.repository_for(ch21.Inventory).add(inventory)

            orwell = ch21.browse_storefront(author="George Orwell")
            assert [e["title"] for e in orwell["entries"]] == ["1984", "Animal Farm"]
            assert orwell["total"] == 2

            in_stock = ch21.browse_storefront(in_stock=True)
            assert [(e["title"], e["quantity"]) for e in in_stock["entries"]] == [
                ("Dune", 4)
            ]

            second_page = ch21.browse_storefront(sort="-price", limit=2, offset=2)
            assert [e["title"] for e in second_page["entries"]] == ["Dune"]
            assert (second_page["total"], second_page["page"]) == (3, 2)
            assert (second_page["page_size"], second_page["total_pages"]) == (2, 2)
