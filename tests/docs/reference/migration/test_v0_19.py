import ast
import contextlib
import functools
import importlib
import json
import pathlib
import pickle
import re
import shlex
import shutil
import sqlite3
import textwrap
import types
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import Column, create_engine, inspect, text
from sqlalchemy.dialects.postgresql import JSONB
from typer.testing import CliRunner

import protean
from hooks.migration_guide import assemble
from protean import (
    Aggregate,
    ApplicationService,
    Command,
    CommandHandler,
    DatabaseModel,
    DomainService,
    Entity,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Query,
    QueryHandler,
    Repository,
    Subscriber,
    Upcaster,
    ValueObject,
    on,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.adapters.database.sqlalchemy import render_index_ddl
from protean.cli import app
from protean.core.entity import invariant
from protean.domain import Domain
from protean.exceptions import (
    ConfigurationError,
    DeserializationError,
    IncorrectUsageError,
    NotSupportedError,
    TransactionError,
    ValidationError,
)
from protean.fields import FieldSpec, auto, field
from protean.infra import EventStore
from protean.port.event_store import EventStorePort
from protean.server import Engine
from protean.utils.class_form import public_options
from protean.utils.eventing import DomainMeta, Message, MessageHeaders, Metadata
from protean.utils.mixins import handle
from protean.utils.outbox import _CLAIM_ORDER, OUTBOX_INDEXES, Outbox, OutboxStatus
from protean.utils.reflection import fields
from tests.docs.support import DOCS_SRC, load_example
from tests.field.test_removed_names import REMOVED
from tests.shared import MSSQL_URI, POSTGRES_URI, provider_adapter
from tests.support.anchors import anchors, declared_ids, headings, slug, unfenced_lines
from tests.support.migrations import (
    execute,
    fresh_database,
    make_project,
    unique_constraints,
)

pytestmark = pytest.mark.no_test_domain

PAGE = pathlib.Path(__file__).parents[4] / "docs" / "guides" / "migration" / "v0-19.md"
MIGRATION_MODELS = pathlib.Path(__file__).parents[3] / "support" / "migration_models"
UPGRADE_TREES = pathlib.Path(__file__).parents[3] / "support" / "upgrade_trees"
OLD_ANCHORS = pathlib.Path(__file__).with_name("v0_19_anchors.txt")


@functools.cache
def _page() -> str:
    return assemble(PAGE)


def _active_index():
    return next(ix for ix in OUTBOX_INDEXES if ix.name == "ix_outbox_active")


def _hold_back_index():
    return next(ix for ix in OUTBOX_INDEXES if ix.name == "ix_outbox_hold_back")


def _section(heading: str) -> str:
    """Return the text under ``heading``, up to the next heading or rule."""
    text = _page()
    start = text.index(f"\n{heading}\n") + len(heading) + 2
    end = re.compile(r"^(#|---)", flags=re.MULTILINE).search(text, start)
    return text[start : end.start() if end else len(text)]


REBUILD = "### Rebuild `ix_outbox_active`"
ADD_COLUMN = "### Add the `stream_category` column"
BACKFILL = "### Rows already in the outbox"


def _tab_statements(heading: str = REBUILD) -> dict[str, list[str]]:
    """Map each tab of a section to the ``CREATE INDEX`` statements under it."""
    tabs = re.split(r'^=== "([^"]+)"$', _section(heading), flags=re.MULTILINE)
    return {
        label: [
            " ".join(statement.split())
            for statement in re.findall(r"(CREATE INDEX[^;]*);", body)
        ]
        for label, body in zip(tabs[1::2], tabs[2::2], strict=True)
    }


@pytest.fixture(scope="module")
def outbox_entity():
    domain = Domain(name="MigrationDocs")
    domain.config["outbox"]["enabled"] = True
    domain.config["server"]["default_subscription_type"] = "stream"
    domain.init(traverse=False)
    with domain.domain_context():
        yield domain._get_outbox_repo("default").meta_.part_of
    domain.close()


TABS = {
    "PostgreSQL": ["postgresql"],
    "SQLite": ["sqlite"],
    "SQL Server (full index)": ["mssql"],
    "MySQL / MariaDB (full index)": ["mysql", "mariadb"],
}


class TestOutboxClaimOrder:
    def test_every_tab_matches_the_ddl_protean_renders(self, outbox_entity):
        statements = _tab_statements()
        assert set(statements) == set(TABS)

        for label, dialects in TABS.items():
            for dialect in dialects:
                rendered = [
                    ddl
                    for ddl in render_index_ddl(outbox_entity, dialect)
                    if "ix_outbox_active" in ddl
                ]
                assert len(rendered) == 1
                assert statements[label] == rendered, (label, dialect)

    def test_the_rebuild_sql_matches_the_declared_index(self):
        index = _active_index()
        expected = ", ".join(
            f"{field} DESC" if field in index.desc else field for field in index.fields
        )

        columns = re.findall(r"ON outbox \(([^)]*)\)", _section(REBUILD))

        assert len(columns) == 4
        assert set(columns) == {expected}

    def test_the_partial_filter_matches_the_declared_index(self):
        statuses = _active_index().where.children[0][1]
        expected = "WHERE status IN ({})".format(
            ", ".join(f"'{status}'" for status in statuses)
        )

        assert _section(REBUILD).count(expected) == 2

    def test_the_listed_claim_order_matches_the_code(self):
        assert _CLAIM_ORDER == ["-priority", "created_at", "sequence_number", "id"]
        text = _page()
        assert "1. `priority`, highest first." in text
        assert "2. `created_at`, oldest first." in text
        assert "3. `sequence_number`, lowest first." in text
        assert "4. `id`, lowest first." in text


HOLD_BACK_TABS = {
    "PostgreSQL": ["postgresql"],
    "SQLite": ["sqlite"],
    "SQL Server": ["mssql"],
    "MySQL / MariaDB": ["mysql", "mariadb"],
}


class TestOutboxHoldBack:
    def test_every_tab_creates_the_index_protean_renders(self, outbox_entity):
        statements = _tab_statements(ADD_COLUMN)
        assert set(statements) == set(HOLD_BACK_TABS)

        for label, dialects in HOLD_BACK_TABS.items():
            for dialect in dialects:
                rendered = [
                    ddl
                    for ddl in render_index_ddl(outbox_entity, dialect)
                    if "ix_outbox_hold_back" in ddl
                ]
                assert len(rendered) == 1
                assert statements[label] == rendered, (label, dialect)

    def test_every_tab_adds_the_declared_column(self, outbox_entity):
        max_length = fields(outbox_entity)["stream_category"].max_length
        tabs = re.split(r'^=== "([^"]+)"$', _section(ADD_COLUMN), flags=re.MULTILINE)
        bodies = dict(zip(tabs[1::2], tabs[2::2], strict=True))
        assert set(bodies) == set(HOLD_BACK_TABS)

        for label, body in bodies.items():
            assert re.search(
                rf"ALTER TABLE outbox ADD (COLUMN )?stream_category "
                rf"VARCHAR\({max_length}\);",
                body,
            ), label

    def test_the_index_columns_match_the_declared_index(self):
        expected = ", ".join(_hold_back_index().fields)

        columns = re.findall(r"ON outbox \(([^)]*)\)", _section(ADD_COLUMN))

        assert len(columns) == 4
        assert set(columns) == {expected}


def _outbox_row(minute, label, partition_key, category, status=OutboxStatus.PENDING):
    metadata = Metadata(
        headers=MessageHeaders(id=label, type="Shop.Placed.v1", stream="shop::order"),
        domain=DomainMeta(stream_category=category) if category else None,
    )
    row = Outbox.create_message(
        message_id=label,
        stream_name="shop::order-1",
        message_type="Shop.Placed.v1",
        data={},
        metadata=metadata,
        partition_key=partition_key,
    )
    row.created_at = datetime(2026, 1, 1, 0, minute, tzinfo=UTC)
    row.status = status.value
    return row


class TestFillStreamCategory:
    def test_fills_unpublished_partitioned_rows_from_their_metadata(self):
        example = load_example("reference/migration/v0-19/001/domain.py")

        with example.domain.domain_context():
            repo = example.domain._get_outbox_repo("default")
            # "a-no-domain" sorts first, so the later pages must step past it.
            for row in [
                _outbox_row(0, "a-no-domain", "acme", None),
                _outbox_row(1, "b-pending", "acme", "shop::order"),
                _outbox_row(
                    2, "c-abandoned", "acme", "shop::order", OutboxStatus.ABANDONED
                ),
                _outbox_row(
                    3, "d-published", "acme", "shop::order", OutboxStatus.PUBLISHED
                ),
                _outbox_row(4, "e-unpartitioned", None, "shop::order"),
            ]:
                repo.add(row)

        assert example.fill_stream_category(page_size=1) == 2

        with example.domain.domain_context():
            rows = example.domain._get_outbox_repo("default").query.all().items
            categories = {row.message_id: row.stream_category for row in rows}

        assert categories == {
            "a-no-domain": None,
            "b-pending": "shop::order",
            "c-abandoned": "shop::order",
            "d-published": None,
            "e-unpartitioned": None,
        }

    def test_the_page_shows_the_fill_snippet(self):
        assert '--8<-- "reference/migration/v0-19/001/domain.py:fill"' in _section(
            BACKFILL
        )


class TestElementDecoratorsAreRemoved:
    HEADING = "## The element decorators are removed"

    def test_the_example_places_an_order(self):
        example = load_example("reference/migration/v0-19/007/domain.py")

        with example.domain.domain_context():
            order_id = example.domain.process(
                example.PlaceOrder(customer_name="Jane"), asynchronous=False
            )
            order = example.domain.repository_for(example.Order).get(order_id)

        assert order.customer_name == "Jane"
        assert example.Order.meta_.stream_category == "shop::orders"

    def test_each_old_form_raises_the_error_in_the_table(self):
        class Order(Aggregate):
            customer_name: str | None = None

        def import_the_old_name():
            from protean.core.aggregate import BaseAggregate  # noqa: F401

        domain = Domain(name="Shop")
        old_forms = {
            "`@domain.aggregate`": lambda: domain.aggregate,
            "`domain.register_database_model(...)`": lambda: (
                domain.register_database_model
            ),
            "`domain.register(Order, event_sourced=True)`": lambda: domain.register(
                Order, event_sourced=True
            ),
            "`BaseAggregate`": import_the_old_name,
        }
        rows = [
            line
            for line in _section(self.HEADING).splitlines()
            if line.startswith("|") and "Error`" in line
        ]

        assert len(rows) == len(old_forms)
        for row, (old_form, use) in zip(rows, old_forms.items(), strict=True):
            assert old_form in row
            with pytest.raises(Exception) as exc:
                use()
            assert row.endswith(f"| `{type(exc.value).__name__}` |")
        domain.close()

    def test_register_raises_for_each_class_whose_call_the_steps_delete(self):
        domain = Domain(name="Shop")

        class BaseOrder(Aggregate, abstract=True):
            customer_name: str | None = None

        class Order(BaseOrder, domain=domain):
            pass

        class GiftOrder(Order):
            pass

        class OrderCommandHandler(CommandHandler, part_of=Order):
            pass

        for element in (BaseOrder, Order, GiftOrder, OrderCommandHandler):
            with pytest.raises(IncorrectUsageError):
                domain.register(element)
        domain.close()

    def test_a_class_statement_refuses_each_option_in_the_table(self):
        kinds = {
            "Aggregate": Aggregate,
            "Application service": ApplicationService,
            "Command": Command,
            "Command handler": CommandHandler,
            "Database model": DatabaseModel,
            "Domain service": DomainService,
            "Entity": Entity,
            "Event": Event,
            "Event handler": EventHandler,
            "Process manager": ProcessManager,
            "Projection": Projection,
            "Projector": Projector,
            "Query": Query,
            "Query handler": QueryHandler,
            "Repository": Repository,
            "Subscriber": Subscriber,
            "Upcaster": Upcaster,
            "Value object": ValueObject,
        }
        table = _page().split("| Old option | Element kind | Change |")[1]
        rows = [
            [cell.strip() for cell in line.strip("|").split("|")]
            for line in table.split("\n\n")[0].splitlines()[2:]
        ]

        assert len(rows) == 10
        for options, kind_names, change in rows:
            names = [name.strip().capitalize() for name in kind_names.split(",")]
            bases = (
                list(kinds.values())
                if names == ["Every kind"]
                else [kinds[name] for name in names]
            )
            new_name = re.match(r"Rename to `(\w+)`$", change)
            for base in bases:
                for option in re.findall(r"`(\w+)`", options):
                    with pytest.raises(ConfigurationError, match=f"`{option}`"):
                        types.new_class("Shop", (base,), {option: "x"})
                if new_name:
                    assert new_name[1] in public_options(base)

    def test_protean_upgrade_copies_each_refused_option_the_guide_names(self, tmp_path):
        module = tmp_path / "domain.py"
        shutil.copy(UPGRADE_TREES / "refused_options.py", module)

        result = CliRunner().invoke(app, ["upgrade", str(tmp_path)])

        assert result.exit_code == 0, result.output
        assert "0 form(s) left unchanged" in result.output
        rewritten = module.read_text(encoding="utf-8")
        copied = set()
        for node in ast.parse(rewritten).body:
            if isinstance(node, ast.ClassDef):
                kind = node.bases[-1].id
                allowed = public_options(getattr(protean, kind))
                copied |= {
                    (kind, keyword.arg)
                    for keyword in node.keywords
                    if keyword.arg not in {*allowed, "domain"}
                }

        section = _page().split(f"\n{self.HEADING}\n")[1]
        sentence = section.split("does not report\nthem:")[1].split(". On the")[0]
        named = set(re.findall(r"`(\w+)`", sentence))
        table = section.split("| Old option | Element kind | Change |")[1]
        listed = set()
        for line in table.split("\n\n")[0].splitlines()[2:]:
            options, kinds, _ = [cell.strip() for cell in line.strip("|").split("|")]
            listed |= {
                (kind.strip().title().replace(" ", ""), option)
                for kind in kinds.split(",")
                for option in re.findall(r"`(\w+)`", options)
                if option in named
            }
        assert copied == listed
        with pytest.raises(ConfigurationError):
            exec(compile(rewritten, str(module), "exec"), {"__name__": "shop"})

    def test_register_refuses_a_class_that_names_no_element_base(self):
        class LabelMixin:
            label: str

        class Book(LabelMixin):
            name: str

        domain = _domain()
        with pytest.raises(NotSupportedError):
            domain.register(Book)

    def test_a_moved_command_handler_stream_category_raises(self, tmp_path):
        module = tmp_path / "domain.py"
        shutil.copy(UPGRADE_TREES / "command_handler_stream_category.py", module)

        result = CliRunner().invoke(app, ["upgrade", str(tmp_path)])

        assert result.exit_code == 0, result.output
        rewritten = module.read_text(encoding="utf-8")
        keyword = ', stream_category="orders"'
        assert keyword in rewritten
        with pytest.raises(ConfigurationError, match="`stream_category`"):
            exec(compile(rewritten, str(module), "exec"), {"__name__": "shop"})
        namespace = {"__name__": "shop"}
        exec(
            compile(rewritten.replace(keyword, ""), str(module), "exec"),
            namespace,
        )
        assert namespace["OrderCommandHandler"].meta_.part_of is namespace["Order"]

    def test_a_class_statement_keeps_the_fields_and_methods_of_a_mixin(self):
        class LabelMixin:
            label: str

            def shout(self) -> str:
                return self.label.upper()

        domain = _domain()

        class Book(LabelMixin, Aggregate, domain=domain):
            name: str

        domain.init(traverse=False)
        with domain.domain_context():
            assert Book(name="Emma", label="classic").shout() == "CLASSIC"
            with pytest.raises(ValidationError) as error:
                Book(name="Emma")
        assert "label" in error.value.messages

    def test_qualname_keeps_the_position_stream_of_a_nested_handler(self):
        domain = _domain()
        domain.config["event_processing"] = "async"

        class Order(Aggregate, domain=domain, stream_category="orders"):
            name: str

        class Placed(Event, part_of=Order):
            name: str

        class Outer:
            class Kept(EventHandler, part_of=Order):
                __qualname__ = "Kept"

                @handle(Placed)
                def on_placed(self, event: Placed) -> None: ...

            class Renamed(EventHandler, part_of=Order):
                @handle(Placed)
                def on_placed(self, event: Placed) -> None: ...

        domain.init(traverse=False)
        with domain.domain_context():
            streams = {
                subscription.handler.__name__: subscription.subscriber_stream_name
                for subscription in Engine(
                    domain, test_mode=True
                )._subscriptions.values()
            }

        category = Order.meta_.stream_category
        assert streams == {
            "Kept": f"position-{__name__}.Kept-{category}",
            "Renamed": f"position-{__name__}.{Outer.__qualname__}.Renamed-{category}",
        }

    def test_protean_upgrade_rewrites_the_before_block(self, tmp_path):
        before = (UPGRADE_TREES / "removed_decorators.py").read_text(encoding="utf-8")
        section = _page().split(f"\n{self.HEADING}\n")[1]
        block = section.split("```python\n# fragment\n")[1].split("```")[0]
        assert before.endswith(block)
        module = tmp_path / "domain.py"
        module.write_text(before, encoding="utf-8")

        result = CliRunner().invoke(app, ["upgrade", str(tmp_path)])

        assert result.exit_code == 0, result.output
        after = (DOCS_SRC / "reference/migration/v0-19/007/domain.py").read_text(
            encoding="utf-8"
        )
        headers = re.compile(r"^class .*:$", flags=re.MULTILINE)
        rewritten = module.read_text(encoding="utf-8")
        assert headers.findall(rewritten) == headers.findall(after)
        assert "@domain" not in rewritten
        assert "domain.register" not in rewritten


class TestValueObjectAnnotations:
    DIFFERENCES = "### Differences between the field and the annotation"

    @pytest.fixture
    def example(self):
        example = load_example("reference/migration/v0-19/004/domain.py")
        with example.domain.domain_context():
            yield example

    def test_the_annotated_fields_store_and_load(self, example):
        address = example.Address(street="1 Main St", city="Pune")
        order = example.Order(
            billing_address=address, stops=[address], address_book={"home": address}
        )
        example.domain.repository_for(example.Order).add(order)

        stored = example.domain.repository_for(example.Order).get(order.id)

        assert stored.billing_address == address
        assert stored.stops == [address]
        assert stored.address_book == {"home": address}
        assert stored.to_dict()["shipping_address"] is None

    def test_the_page_states_the_error_text(self, example):
        section = _section(self.DIFFERENCES)
        address = example.Address(street="1 Main St", city="Pune")
        for values in ({"billing_address": None}, {"billing_address": 3}):
            with pytest.raises(ValidationError) as exc:
                example.Order(**values)
            [message] = exc.value.messages["billing_address"]
            assert message == "Input should be an instance of Address"
            assert message in section
        with pytest.raises(ValidationError) as exc:
            example.Order(shipping_address=address)
        assert exc.value.messages == {"billing_address": ["is required"]}

    def test_the_error_holds_the_first_failing_validators_message(self):
        def refuse(message):
            def check(value):
                raise ValidationError({"address": [message]})

            return check

        class Place(ValueObject):
            city: str | None = None

        class Shop(Aggregate):
            place: Place | None = field(
                default=None, validators=[refuse("one"), refuse("two")]
            )

        domain = Domain(name="Validators")
        domain.register(Shop)
        domain.init(traverse=False)
        with domain.domain_context(), pytest.raises(ValidationError) as exc:
            Shop(place=Place())

        assert "one" in str(exc.value.messages)
        assert "two" not in str(exc.value.messages)

    def test_a_fact_event_with_a_null_value_object_reads_back(self):
        example = load_example("reference/migration/v0-19/006/domain.py")
        with example.domain.domain_context():
            shop = example.Shop(name="Main", address=example.Address())
            repo = example.domain.repository_for(example.Shop)
            repo.add(shop)
            stored = repo.get(shop.id)
            stored.name = "Side"
            repo.add(stored)

            stream = f"{example.Shop.meta_.stream_category}-fact-{shop.id}"
            messages = example.domain.event_store.read(stream)
            events = [message.to_domain_object() for message in messages]

            assert messages[1].data["address"] is None
            assert [event.name for event in events] == ["Main", "Side"]
            assert events[1].address is None
            with pytest.raises(ValidationError) as exc:
                example.Shop(name="Main")
            assert exc.value.messages == {"address": ["is required"]}

    def test_a_null_value_object_needs_a_field_that_accepts_none(self):
        class Place(ValueObject):
            city: str | None = None

        class Shop(Aggregate, fact_events=True):
            place: Place

        domain = Domain(name="Null")
        domain.register(Shop)
        domain.init(traverse=False)

        for cls in (Shop, Shop._fact_event_cls):
            with domain.domain_context(), pytest.raises(ValidationError) as exc:
                cls.from_dict({"id": "1", "place": None}, rebuild=True)
            assert list(exc.value.messages) == ["place"]

    def test_convert_rewrites_the_pickled_and_the_unset_values(self):
        convert = load_example("reference/migration/v0-19/005/convert.py")
        stops = [{"street": "1 Main St", "city": "Pune"}]
        with contextlib.closing(sqlite3.connect(":memory:")) as connection:
            connection.execute('CREATE TABLE "order" (id TEXT, depots BLOB)')
            connection.executemany(
                'INSERT INTO "order" VALUES (?, ?)',
                [("1", pickle.dumps(stops)), ("2", None), ("3", "[]")],
            )

            convert.convert_depots(connection)

            rows = dict(connection.execute('SELECT id, depots FROM "order"'))
        assert rows == {"1": json.dumps(stops), "2": "[]", "3": "[]"}

    @pytest.mark.sqlite
    def test_an_unset_list_loads_with_the_optional_annotation(self, tmp_path):
        path = tmp_path / "shop.db"
        domain = Domain(name="Unset")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{path}",
        }

        class Depot(ValueObject):
            city: str

        class Shop(Aggregate):
            depots: list[Depot] | None = None
            stops: list[Depot] = field(default_factory=list)

        domain.register(Shop)
        domain.init(traverse=False)
        with domain.domain_context():
            domain.setup_database()
            repo = domain.repository_for(Shop)
            repo.add(Shop(id="1"))
            with contextlib.closing(sqlite3.connect(path)) as connection:
                connection.execute("UPDATE shop SET depots = NULL")
                connection.commit()
                assert repo.get("1").depots is None

                connection.execute("UPDATE shop SET stops = NULL")
                connection.commit()
            with pytest.raises(ValidationError) as exc:
                repo.get("1")
        domain.close()
        assert exc.value.messages == {"stops": ["Input should be a valid list"]}


class TestGeneratedChildMethodsAreRemoved:
    @pytest.fixture
    def example(self):
        example = load_example("reference/migration/v0-19/003/domain.py")
        with example.domain.domain_context():
            yield example

    def test_the_handler_builds_items_from_the_payload(self, example):
        payload = [example.OrderItemData(sku="pen", quantity=2)]

        order_id = example.domain.process(
            example.PlaceOrder(items=payload), asynchronous=False
        )

        stored = example.domain.repository_for(example.Order).get(order_id)
        assert [(item.sku, item.quantity) for item in stored.items] == [("pen", 2)]

    def test_replace_and_large_items_use_the_list(self, example):
        order = example.Order(items=[example.OrderItem(sku="pen", quantity=2)])

        order.replace("pen", 10)

        assert [(item.sku, item.quantity) for item in order.items] == [("pen", 10)]
        assert order.large_items() == order.items

    def test_the_page_states_the_errors_of_the_list_calls(self, example):
        pen = example.OrderItem(sku="pen")
        order = example.Order(items=[pen])

        with pytest.raises(AttributeError, match="add_items"):
            order.add_items(pen)
        with pytest.raises(IncorrectUsageError):
            order.items.append(pen)
        with pytest.raises(IncorrectUsageError):
            order.items.append(example.OrderItem(id=pen.id, sku="ink"))
        with pytest.raises(ValueError, match="is not in"):
            order.items.remove(example.OrderItem(sku="ink"))
        assert order.items == [pen]


class TestCarryTheFieldOnTheCreationEvent:
    def test_the_example_rebuilds_the_order_it_raised(self):
        example = load_example("reference/migration/v0-19/002/domain.py")

        with example.domain.domain_context():
            order = example.Order.place("Jane", date(2030, 1, 2))
            repo = example.domain.repository_for(example.Order)
            repo.add(order)
            loaded = repo.get(order.id)

        assert (loaded.id, loaded.customer_name) == (order.id, "Jane")
        assert (loaded.placed_on, loaded.retries) == (date(2030, 1, 2), 3)

    def test_the_page_shows_the_message_of_an_unset_field(self, monkeypatch):
        example = load_example("reference/migration/v0-19/002/domain.py")

        def placed_without_a_date(order, event):
            order.id = event.order_id
            order.customer_name = event.customer_name

        [event_name] = example.Order._projections
        monkeypatch.setitem(
            example.Order._projections, event_name, {placed_without_a_date}
        )
        event = example.OrderPlaced(
            order_id="o-1", customer_name="Jane", placed_on=date(2030, 1, 2)
        )

        with pytest.raises(ValidationError) as exc:
            example.Order.from_events([event])

        assert str(exc.value.messages) in _section(
            "## An event-sourced rebuild checks the state after the last event"
        )


_CHANGE_TABLE_HEADER = "| What changed | Error or symptom | Fix |"


def _rows() -> list[str]:
    """Return the body lines of every change table."""
    rows: list[str] = []
    in_table = False
    for line in unfenced_lines(_page()):
        if line == _CHANGE_TABLE_HEADER:
            in_table = True
        elif in_table and line.startswith("|"):
            if not line.startswith("| ---"):
                rows.append(line)
        else:
            in_table = False
    return rows


def _cells(row: str) -> list[str]:
    # A `|` inside a cell is written `&#124;`, so every `|` here ends a cell.
    return [cell.strip() for cell in row.strip().strip("|").split("|")]


def _row(anchor: str) -> str:
    """Return the change-table row that declares ``anchor``."""
    rows = [line for line in _rows() if anchor in declared_ids(line)]
    assert len(rows) == 1, f"{len(rows)} rows declare #{anchor}"
    return rows[0]


class TestEventStoreHealthMembers:
    ANCHOR = "a-custom-event-store-must-define-ping-health-and-get_connection"

    def test_the_named_members_are_abstract_on_the_event_store_port(self):
        for member in ("ping", "health", "get_connection"):
            assert member in EventStorePort.__abstractmethods__

    def test_the_row_names_every_member_it_says_is_required(self):
        row = _row(self.ANCHOR)

        for member in ("ping()", "health()", "get_connection()"):
            assert f"`{member}`" in row
        assert "`ConfigurationError`" in row


class TestPublishedSchemaIds:
    ANCHOR = "the-cli-envelope-and-scaffold-schemas-name-their-published-url"

    @pytest.mark.parametrize(
        "schema",
        [
            "src/protean/cli/schema/v0.1.0/envelope.schema.json",
            "src/protean/scaffold/schema/v0.1.0/schema.json",
        ],
    )
    def test_the_row_names_the_shipped_id(self, schema):
        shipped = json.loads((PAGE.parents[3] / schema).read_text())["$id"]

        assert f"`{shipped}`" in _row(self.ANCHOR)


def _cancelled(module: str, field: str, part_of: type, name: str = "Cancelled") -> type:
    return types.new_class(
        name,
        (Event,),
        {"part_of": part_of},
        lambda ns: ns.update({"__module__": module, "__annotations__": {field: str}}),
    )


class TestEventsAndCommandsWithOneClassName:
    @staticmethod
    def _section() -> str:
        # The section's code holds ``#`` comment lines, so ``_section()`` would
        # stop at the first one.
        text = _page()
        heading = (
            "## Two events or commands with one class name raise at `domain.init()`"
        )
        start = text.index(f"\n{heading}\n")
        return text[start : text.index("\n---\n", start)]

    def test_the_page_prints_the_message_init_raises(self):
        domain = Domain(name="Shop", root_path=".")

        class Order(Aggregate):
            name: str | None = None

        domain.register(Order)

        class Shipment(Aggregate):
            name: str | None = None

        domain.register(Shipment)

        domain.register(_cancelled("orders.events", "order_id", Order))
        domain.register(_cancelled("shipments.events", "shipment_id", Shipment))

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        domain.close()

        comment = re.search(
            r"^# (ConfigurationError: .*?)\n```",
            self._section(),
            flags=re.MULTILINE | re.DOTALL,
        )
        assert comment is not None
        printed = " ".join(
            line.removeprefix("# ") for line in comment.group(1).splitlines()
        )
        assert printed == f"ConfigurationError: {exc.value}"

    @pytest.mark.parametrize(
        ("rename_both", "expected"),
        [
            (True, "Message type Shop.Cancelled.v1 is not registered with the domain."),
            (False, "'shipment_id': ['is required']"),
        ],
    )
    def test_a_stored_message_of_a_renamed_class(self, rename_both, expected):
        before = Domain(name="Shop", root_path=".")

        class Order(Aggregate):
            name: str | None = None

        before.register(Order)

        orders_cancelled = _cancelled("orders.events", "order_id", Order)
        before.register(orders_cancelled)
        before.init(traverse=False)
        with before.domain_context():
            order = Order(name="Desk")
            order.raise_(orders_cancelled(order_id=order.id))
            stored = Message.from_domain_object(order._events[-1]).to_dict()
        before.close()

        after = Domain(name="Shop", root_path=".")
        after.register(_cancelled("orders.events", "order_id", Order, "OrderCancelled"))
        if not rename_both:

            class Shipment(Aggregate):
                name: str | None = None

            after.register(Shipment)

            after.register(_cancelled("shipments.events", "shipment_id", Shipment))
        after.init(traverse=False)

        with after.domain_context(), pytest.raises(DeserializationError) as exc:
            Message.deserialize(stored).to_domain_object()
        after.close()

        message_id = stored["metadata"]["headers"]["id"]
        assert str(exc.value).startswith(
            f"Failed to deserialize message {message_id}: "
        )
        assert expected in str(exc.value)
        assert stored["metadata"]["domain"]["fqn"] == "orders.events.Cancelled"
        if rename_both:
            text = str(exc.value).replace(message_id, "<message id>")
            assert f"```text\n{text}\n```" in self._section()


class TestSetupOutboxRemoved:
    ANCHOR = "protean-db-setup-outbox-and-domainsetup_outbox-are-removed"

    def test_the_row_names_every_replacement(self):
        row = _row(self.ANCHOR)

        for replacement in (
            "protean db setup",
            "domain.setup_database()",
            "protean db migrate",
            "protean db upgrade",
        ):
            assert f"`{replacement}`" in row


def _domain() -> Domain:
    return Domain(name="MigrationDocs", root_path=".")


def _invariant_on_a_command() -> None:
    class Order(Aggregate):
        name: str | None = None

    class PlaceOrder(Command, part_of=Order):
        order_id: str = field(identifier=True)

        @invariant.post
        def quantity_is_positive(self):
            pass


def _model_for_a_cache_projection() -> None:
    domain = _domain()

    class OrderCard(Projection, cache="default"):
        order_id: str = auto(identifier=True)
        status: str | None = None

    domain.register(OrderCard)
    try:

        class OrderCardModel(DatabaseModel, part_of=OrderCard):
            status: str | None = None

        domain.register(OrderCardModel)
    finally:
        domain.close()


def _unique_field_on_an_event_sourced_aggregate() -> None:
    domain = _domain()

    class Customer(Aggregate, event_sourced=True):
        email: str | None = field(max_length=255, unique=True, default=None)

    try:
        domain.register(Customer)
    finally:
        domain.close()


def _infinite_bound() -> None:
    class Product(Aggregate):
        price: float = field(max_value=float("inf"))


def _unused_identity_function() -> None:
    domain = Domain(name="Shop", identity_function=lambda: 1000)

    class Thing(Aggregate):
        name: str | None = None

    domain.register(Thing)
    try:
        domain.init(traverse=False)
    finally:
        domain.close()


def _positional_construction() -> None:
    class Order(Aggregate):
        customer_id: str | None = None

    Order({"customer_id": "c-1"})


def _is_event_sourced_option() -> None:
    class Account(Aggregate, is_event_sourced=True):
        balance: float | None = None


def _caching_a_projection_with_no_identifier() -> None:
    class CartSummary(Projection, cache="default"):
        cart_id = FieldSpec(str, identifier=True, default=None)

    domain = _domain()
    domain.register(CartSummary)
    domain.init(traverse=False)
    try:
        with domain.domain_context():
            domain.cache_for(CartSummary).add(CartSummary())
    finally:
        domain.close()


def _list_default() -> None:
    class Order(Aggregate):
        tags: list[str] = []


def _factory_with_a_required_parameter() -> None:
    class Order(Aggregate):
        tags: list[str] = field(default_factory=lambda prefix: [prefix])


def _plain_method_over_an_invariant() -> None:
    class Order(Aggregate):
        total: float | None = None

        @invariant.post
        def total_within_limit(self):
            pass

    class WholesaleOrder(Order):
        def total_within_limit(self):
            return True

    domain = _domain()
    try:
        domain.register(WholesaleOrder)
    finally:
        domain.close()


def _two_any_methods() -> None:
    domain = _domain()

    class Order(Aggregate):
        name: str | None = None

    class AuditHandler(EventHandler, part_of=Order):
        @handle("$any")
        def audit(self, event):
            pass

        @handle("$any")
        def count(self, event):
            pass

    domain.register(Order)
    domain.register(AuditHandler)
    try:
        domain.init(traverse=False)
    finally:
        domain.close()


class TestRowsNameTheErrorProteanRaises:
    """Each row names the exception class the code it describes raises."""

    @pytest.mark.parametrize(
        "anchor,error,trigger",
        [
            (
                "commands-events-queries-and-projections-reject-invariant-methods",
                IncorrectUsageError,
                _invariant_on_a_command,
            ),
            (
                "a-cache-backed-projection-rejects-a-database-model",
                IncorrectUsageError,
                _model_for_a_cache_projection,
            ),
            (
                "a-cache-refuses-a-projection-whose-identifier-is-none",
                IncorrectUsageError,
                _caching_a_projection_with_no_identifier,
            ),
            (
                "an-event-sourced-aggregate-cannot-declare-a-unique-field",
                IncorrectUsageError,
                _unique_field_on_an_event_sourced_aggregate,
            ),
            ("numeric-bounds-must-be-finite-numbers", ValidationError, _infinite_bound),
            (
                "an-unused-identity_function-raises-at-domaininit",
                ConfigurationError,
                _unused_identity_function,
            ),
            (
                "construction-takes-keyword-arguments-only",
                TypeError,
                _positional_construction,
            ),
            (
                "apis-deprecated-for-removal-in-0190-are-removed",
                ConfigurationError,
                _is_event_sourced_option,
            ),
            (
                "field-defaults-are-checked-when-the-class-is-created",
                IncorrectUsageError,
                _list_default,
            ),
            (
                "field-defaults-are-checked-when-the-class-is-created",
                IncorrectUsageError,
                _factory_with_a_required_parameter,
            ),
            (
                "a-subclass-replaces-an-inherited-invariant-only-with-an-invariant-method",
                IncorrectUsageError,
                _plain_method_over_an_invariant,
            ),
            (
                "two-any-methods-on-one-event-handler-raise-at-domaininit",
                IncorrectUsageError,
                _two_any_methods,
            ),
        ],
        ids=lambda value: getattr(value, "__name__", None),
    )
    def test_the_row_names_the_error(self, anchor, error, trigger):
        with pytest.raises(error):
            trigger()

        assert f"`{error.__name__}`" in _cells(_row(anchor))[1]

    @staticmethod
    def _built(element: type, **values):
        domain = _domain()
        domain.register(element)
        domain.init(traverse=False)
        try:
            with domain.domain_context():
                return element(**values)
        finally:
            domain.close()

    def test_the_merge_fix_overrides_the_template(self):
        class Order(Aggregate):
            customer_id: str | None = None
            status: str | None = None

        template = {"customer_id": "c-1", "status": "DRAFT"}
        order = self._built(Order, **(template | {"status": "PLACED"}))

        assert (order.customer_id, order.status) == ("c-1", "PLACED")
        assert 'Order(**(template &#124; {"status": "PLACED"}))' in _row(
            "construction-takes-keyword-arguments-only"
        )

    def test_a_defaults_method_never_runs(self):
        class Invoice(Aggregate):
            subtotal: float | None = None
            total: float | None = None

            def defaults(self):
                self.total = self.subtotal * 1.1

        assert self._built(Invoice, subtotal=100.0).total is None
        assert "usually `None`" in _row("defaults-removed")


@pytest.mark.filterwarnings(
    f"error::{RemovedInProtean021Warning.__module__}.{RemovedInProtean021Warning.__name__}"
)
class TestPydanticHookReplacements:
    MODEL_VALIDATOR = "a-model_validator-on-a-domain-class-raises"
    WEAKER_SETTING = "a-model_config-that-weakens-proteans-checks-raises"
    DEPRECATED = (
        "pydantic-field-validators-and-other-model_config-settings-are-deprecated"
    )

    @pytest.fixture
    def domain(self):
        domain = _domain()
        with domain.domain_context():
            yield domain
        domain.close()

    @staticmethod
    def _fix(anchor: str) -> str:
        return _cells(_row(anchor))[2]

    def test_a_field_validator_checks_one_value(self, domain):
        def refuse_blank(value):
            if not value.strip():
                raise ValueError("is blank")

        class Customer(Aggregate, domain=domain):
            name: str = field(validators=[refuse_blank])

        domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer(name=" ")
        assert exc.value.messages == {"name": ["is blank"]}
        assert "`field(validators=[...])`" in self._fix(self.DEPRECATED)

    @pytest.mark.parametrize("kind", [Aggregate, ValueObject])
    def test_an_invariant_states_a_rule_across_fields(self, domain, kind):
        class Period(kind, domain=domain):
            first: int
            last: int

            @invariant.post
            def first_is_not_after_last(self):
                if self.first > self.last:
                    raise ValidationError({"last": ["is before first"]})

        domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Period(first=2, last=1)
        assert exc.value.messages == {"last": ["is before first"]}
        for anchor in (self.MODEL_VALIDATOR, self.DEPRECATED):
            assert "`@invariant`" in self._fix(anchor)

    def test_a_factory_method_reshapes_and_normalizes_input(self, domain):
        class Customer(Aggregate, domain=domain):
            email: str

            @classmethod
            def register(cls, data):
                return cls(email=data["mail"].lower())

        domain.init(traverse=False)

        assert Customer.register({"mail": "ANN@X.ORG"}).email == "ann@x.org"
        for anchor in (self.MODEL_VALIDATOR, self.DEPRECATED):
            assert "factory method" in self._fix(anchor)

    def test_a_dict_field_holds_free_form_data(self, domain):
        class Customer(Aggregate, domain=domain):
            details: dict[str, Any] = field(default_factory=dict)

        domain.init(traverse=False)

        assert Customer(details={"tier": "gold"}).details == {"tier": "gold"}
        assert "`dict[str, Any]` field" in self._fix(self.WEAKER_SETTING)

    def test_a_class_without_the_weaker_setting_checks_the_value(self, domain):
        class Customer(Aggregate, domain=domain):
            age: int = field(default_factory=lambda: "unknown")

        domain.init(traverse=False)

        with pytest.raises(ValidationError):
            Customer()
        customer = Customer(age=1)
        with pytest.raises(ValidationError):
            customer.age = "unknown"
        fix = self._fix(self.WEAKER_SETTING)
        assert "correct each `default_factory`" in fix
        assert "correct each assignment" in fix


def _table_column(heading: str, column: int) -> list[str]:
    """Return the backticked names in one column of the table under ``heading``."""
    rows = [line for line in _section(heading).splitlines() if line.startswith("| `")]
    return [
        name
        for row in rows
        for name in re.findall(r"`([^`]+)`", row.split("|")[column + 1])
    ]


class TestTheLookupTablesNameCodeThatExists:
    def test_each_event_store_call_names_a_method_that_exists(self):
        calls = _table_column("### Event store calls before and after", 1)

        assert calls
        for call in calls:
            service = re.fullmatch(r"domain\.event_store\.(\w+)\(.*\)", call)
            if service:
                assert callable(getattr(EventStore, service.group(1), None)), call
            else:
                adapter = re.fullmatch(r"(\w+)\(.*\)", call)
                assert adapter, call
                assert callable(getattr(EventStorePort, adapter.group(1), None)), call

    @pytest.mark.parametrize(
        "module,name",
        [
            ("protean.port.database", "DatabasePort"),
            ("protean.port.database", "RawQueryDatabasePort"),
            ("protean.port.database", "DatabaseHealth"),
            ("protean.adapters.database.memory", "MemoryDatabase"),
            ("protean.adapters.database.sqlalchemy", "SADatabase"),
            ("protean.adapters.database.sqlalchemy", "PostgresqlDatabase"),
            ("protean.adapters.database.sqlalchemy", "SqliteDatabase"),
            ("protean.adapters.database.sqlalchemy", "MssqlDatabase"),
            ("protean.adapters.database.sqlalchemy", "MysqlDatabase"),
            ("protean.adapters.database.elasticsearch", "ESDatabase"),
            ("protean.infra", "Databases"),
            ("protean.infra", "databases"),
        ],
    )
    def test_each_database_name_imports(self, module, name):
        section = _section("### Database names before and after")

        assert re.search(rf"`(?:[\w.]+\.)?{name}`", section)
        assert hasattr(importlib.import_module(module), name)


class TestEveryOldAnchorResolves:
    """Each heading anchor and row id in the snapshot still resolves.

    Changelog fragments, other docs pages and outside links may point at these
    anchors.
    """

    @staticmethod
    def _old_anchors() -> list[str]:
        return [
            line
            for line in OLD_ANCHORS.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        ]

    def test_the_list_holds_each_anchor_once(self):
        old = self._old_anchors()

        assert old
        assert len(set(old)) == len(old)

    def test_each_old_anchor_is_a_heading_or_a_row_id(self):
        published = anchors(_page())

        missing = [anchor for anchor in self._old_anchors() if anchor not in published]
        assert not missing

    def test_no_row_id_repeats_or_takes_a_heading_s_anchor(self):
        """A heading whose slug matches a row id publishes ``_1``.

        A link to the base anchor then reaches the row.
        """
        row_ids = declared_ids(_page())
        heading_slugs = {
            slug(line.lstrip("#").strip()) for line, _ in headings(_page())
        }
        repeat = re.compile(r"(.+)_\d+")

        assert len(row_ids) == len(set(row_ids))
        assert not set(row_ids) & heading_slugs
        # A row id `who-is-affected_1` takes the anchor of the second
        # "Who is affected" heading and shifts every later repeat.
        assert [
            row_id
            for row_id in row_ids
            if (match := repeat.fullmatch(row_id)) and match.group(1) in heading_slugs
        ] == []


class TestTextIdentityOnTheFrameworkTables:
    """The SQLite statements rebuild tables that an `integer` domain created."""

    SECTION = "### Convert the `id` columns"

    def _sqlite_scripts(self) -> list[str]:
        tab = _section(self.SECTION).split('=== "SQLite"')[1]
        return [
            textwrap.dedent(body)
            for body in re.findall(
                r"^ *```sql\n(.*?)^ *```$", tab, re.DOTALL | re.MULTILINE
            )
        ]

    @staticmethod
    def _domain(path: pathlib.Path, *, idempotent: bool = True) -> Domain:
        class Account(Aggregate):
            name: str = field(max_length=20)

        class Opened(Event, part_of=Account):
            name: str = field(max_length=20)

        class AccountView(Projection):
            name: str = field(identifier=True, max_length=20)

        class AccountProjector(
            Projector,
            projector_for=AccountView,
            aggregates=[Account],
            idempotent=idempotent,
        ):
            @on(Opened)
            def on_opened(self, event: Opened) -> None: ...

        domain = Domain(name="Rebuilt")
        domain.config["databases"]["default"] = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{path}",
        }
        domain.config["outbox"]["enabled"] = True
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.register(Account)
        domain.register(Opened)
        domain.register(AccountView)
        domain.register(AccountProjector)
        domain.init(traverse=False)
        return domain

    @staticmethod
    def _outbox_row() -> Outbox:
        return Outbox.create_message(
            message_id=f"m-{uuid4()}",
            stream_name="account",
            message_type="Opened",
            data={"name": "a"},
            metadata=Metadata(headers=MessageHeaders(id="m", type="Opened")),
        )

    @staticmethod
    def _give_integer_ids(connection: sqlite3.Connection, table: str) -> None:
        """Recreate *table* with the `INTEGER` id column of 0.18, keeping its rows."""
        (ddl,) = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
        assert "id VARCHAR(36)" in ddl
        columns = [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
        rows = connection.execute(f"SELECT * FROM {table}").fetchall()
        indexes = [
            sql
            for (sql,) in connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'index' "
                "AND tbl_name = ? AND sql IS NOT NULL",
                (table,),
            )
        ]
        connection.execute(f"DROP TABLE {table}")
        connection.execute(ddl.replace("id VARCHAR(36)", "id INTEGER"))
        for sql in indexes:
            connection.execute(sql)
        id_at = columns.index("id")
        marks = ", ".join("?" * len(columns))
        for number, row in enumerate(rows, start=1):
            values = [*row[:id_at], number, *row[id_at + 1 :]]
            connection.execute(f"INSERT INTO {table} VALUES ({marks})", values)

    @staticmethod
    def _records(connection: sqlite3.Connection, table: str) -> list[dict]:
        cursor = connection.execute(f"SELECT * FROM {table}")
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor]

    @staticmethod
    def _tab_sql(heading: str, label: str) -> str:
        tab = _section(heading).split(f'=== "{label}"')[1].split("\n=== ")[0]
        body = re.search(r"^ *```sql\n(.*?)^ *```$", tab, re.DOTALL | re.MULTILINE)
        assert body is not None
        return textwrap.dedent(body[1])

    @staticmethod
    def _brokers(connection: sqlite3.Connection) -> list[tuple]:
        return connection.execute(
            "SELECT id, message_id, target_broker, status FROM outbox ORDER BY id"
        ).fetchall()

    def test_the_repair_leaves_one_row_of_each_pair(self):
        """A server started too early wrote a second row for each NULL one."""
        fill, repair = (
            textwrap.dedent(body)
            for body in re.findall(
                r"^```sql\n(.*?)^```$",
                _section("### Fill `target_broker`"),
                re.DOTALL | re.MULTILINE,
            )
        )
        with contextlib.closing(sqlite3.connect(":memory:")) as connection:
            connection.executescript(
                "CREATE TABLE outbox (id, message_id, target_broker, status);"
                "CREATE UNIQUE INDEX uq ON outbox (message_id, target_broker);"
                "INSERT INTO outbox VALUES"
                " ('1', 'both-out', NULL, 'published'),"
                " ('2', 'both-out', 'default', 'published'),"
                " ('3', 'old-out', NULL, 'published'),"
                " ('4', 'old-out', 'default', 'pending'),"
                " ('5', 'new-out', NULL, 'pending'),"
                " ('6', 'new-out', 'default', 'published'),"
                " ('7', 'alone', NULL, 'pending'),"
                " ('8', 'fine', 'default', 'pending'),"
                " ('9', 'both-out', 'partner', 'published');"
            )
            with pytest.raises(sqlite3.IntegrityError):
                connection.executescript(fill)

            connection.executescript(repair)
            connection.executescript(fill)

            assert self._brokers(connection) == [
                ("2", "both-out", "default", "published"),
                ("3", "old-out", "default", "published"),
                ("6", "new-out", "default", "published"),
                ("7", "alone", "default", "pending"),
                ("8", "fine", "default", "pending"),
                ("9", "both-out", "partner", "published"),
            ]

    def test_the_sqlite_statements_replace_only_long_ids(self):
        script = self._tab_sql(
            "### Replace an `id` longer than 36 characters", "SQLite"
        )
        long_id, short_id = "x" * 37, "y" * 36
        with contextlib.closing(sqlite3.connect(":memory:")) as connection:
            for table in ("outbox", "processed_message"):
                connection.execute(f"CREATE TABLE {table} (id)")
                connection.executemany(
                    f"INSERT INTO {table} VALUES (?)", [(long_id,), (short_id,)]
                )

            connection.executescript(script)

            for table in ("outbox", "processed_message"):
                replaced, kept = (
                    row[0] for row in connection.execute(f"SELECT id FROM {table}")
                )
                assert kept == short_id
                assert re.fullmatch(r"[0-9a-f]{32}", replaced)

    @pytest.mark.postgresql
    @pytest.mark.parametrize(
        ("id_type", "old_id"),
        [("INTEGER", "7"), ("UUID", "5f3b1c2e-8a4d-4c6b-9e2f-1a2b3c4d5e6f")],
    )
    def test_the_postgresql_statements_convert_the_ids(self, id_type, old_id):
        with fresh_database(POSTGRES_URI) as uri:
            engine = create_engine(uri)
            try:
                with engine.begin() as connection:
                    for table in ("outbox", "processed_message"):
                        connection.execute(
                            text(f"CREATE TABLE {table} (id {id_type} PRIMARY KEY)")
                        )
                        connection.execute(
                            text(f"INSERT INTO {table} VALUES ('{old_id}')")
                        )
                    connection.execute(text(self._tab_sql(self.SECTION, "PostgreSQL")))
                    for table in ("outbox", "processed_message"):
                        assert connection.scalar(text(f"SELECT id FROM {table}")) == (
                            old_id
                        )
                    lengths = connection.scalars(
                        text(
                            "SELECT character_maximum_length "
                            "FROM information_schema.columns WHERE column_name = 'id' "
                            "AND table_name IN ('outbox', 'processed_message')"
                        )
                    ).all()
                assert lengths == [36, 36]
            finally:
                engine.dispose()

    @pytest.mark.mssql
    @pytest.mark.parametrize(
        ("id_type", "old_ids", "new_ids"),
        [
            ("INTEGER IDENTITY", None, ["1", "2"]),
            (
                "UNIQUEIDENTIFIER",
                ["5F3B1C2E-8A4D-4C6B-9E2F-1A2B3C4D5E6F"],
                ["5f3b1c2e-8a4d-4c6b-9e2f-1a2b3c4d5e6f"],
            ),
            ("VARCHAR(255)", ["MarkerA", "markera"], ["MarkerA", "markera"]),
        ],
    )
    def test_the_sql_server_statements_convert_the_ids(self, id_type, old_ids, new_ids):
        """Ids that differ only in case stay distinct on a case-sensitive database."""
        script = self._tab_sql(self.SECTION, "SQL Server")
        with fresh_database(MSSQL_URI) as uri:
            engine = create_engine(uri, isolation_level="AUTOCOMMIT")
            try:
                with engine.connect() as connection:
                    connection.execute(
                        text(
                            "ALTER DATABASE CURRENT COLLATE SQL_Latin1_General_CP1_CS_AS"
                        )
                    )
                    for table in ("outbox", "processed_message"):
                        connection.execute(
                            text(
                                f"CREATE TABLE {table} (id {id_type} NOT NULL, note INT,"
                                f" CONSTRAINT pk_{table} PRIMARY KEY (id),"
                                f" CONSTRAINT uq_{table} UNIQUE (id))"
                            )
                        )
                        for old_id in old_ids or [None] * len(new_ids):
                            columns, value = (
                                ("note", "0")
                                if old_id is None
                                else ("id", f"'{old_id}'")
                            )
                            connection.execute(
                                text(
                                    f"INSERT INTO {table} ({columns}) VALUES ({value})"
                                )
                            )
                        statements = (
                            script.replace("outbox", table)
                            .replace("<primary_key_name>", f"pk_{table}")
                            .replace("<unique_name>", f"uq_{table}")
                        )
                        for batch in re.split(r"^GO$", statements, flags=re.MULTILINE):
                            connection.execute(text(batch))
                        stored = connection.scalars(text(f"SELECT id FROM {table}"))
                        assert sorted(stored) == sorted(new_ids)
            finally:
                engine.dispose()

    def test_the_sqlite_statements_keep_the_rows(self, tmp_path):
        path = tmp_path / "old.db"
        domain = self._domain(path)
        with domain.domain_context():
            domain.setup_database()
            domain._get_outbox_repo("default").add(self._outbox_row())
        with contextlib.closing(sqlite3.connect(path)) as connection, connection:
            connection.execute(
                "INSERT INTO processed_message (id, message_id, handler) "
                "VALUES ('x', 'm-1', 'h')"
            )
            for table in ("outbox", "processed_message"):
                self._give_integer_ids(connection, table)

            old = {
                table: self._records(connection, table)
                for table in ("outbox", "processed_message")
            }

        before, after = self._sqlite_scripts()
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.executescript(before)
        domain = self._domain(path)
        with domain.domain_context():
            domain.setup_database()
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.executescript(after)
            new = {table: self._records(connection, table) for table in old}
            tables = {
                name
                for (name,) in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }

        for table, records in old.items():
            assert len(records) == 1
            assert new[table] == [{**record, "id": "1"} for record in records]
        assert not {"outbox_old", "processed_message_old"} & tables
        with domain.domain_context():
            repo = domain._get_outbox_repo("default")
            repo.add(self._outbox_row())
            ids = [row.id for row in repo._dao.query.all().items]
        assert len(ids) == 2
        assert "1" in ids

    def test_the_sqlite_statements_run_without_a_processed_message_table(
        self, tmp_path
    ):
        """The page says to leave out the statements for a table that is absent."""
        path = tmp_path / "old.db"
        domain = self._domain(path, idempotent=False)
        with domain.domain_context():
            domain.setup_database()
            domain._get_outbox_repo("default").add(self._outbox_row())
        with contextlib.closing(sqlite3.connect(path)) as connection, connection:
            self._give_integer_ids(connection, "outbox")

        before, after = (
            ";".join(
                statement
                for statement in script.split(";")
                if "processed_message" not in statement
            )
            for script in self._sqlite_scripts()
        )
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.executescript(before)
        domain = self._domain(path, idempotent=False)
        with domain.domain_context():
            domain.setup_database()
        with contextlib.closing(sqlite3.connect(path)) as connection:
            connection.executescript(after)
            tables = {
                name
                for (name,) in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            (record,) = self._records(connection, "outbox")

        assert record["id"] == "1"
        assert not {"outbox_old", "processed_message"} & tables

    def test_the_fill_statement_sets_the_default_broker(self):
        fill = _section("### Fill `target_broker`")

        assert (
            "UPDATE outbox SET target_broker = 'default' WHERE target_broker IS NULL;"
            in fill
        )


class TestExactDecimalsOnSqlite:
    HEADING = "### Convert the column"

    def _commands(self) -> list[list[str]]:
        """Return the arguments of each ``protean db`` command in the steps."""
        text = _page()
        section = text[text.index("\n## SQLite stores a `Decimal` as exact text\n") :]
        steps = section[section.index(self.HEADING) : section.index("\n---\n")]
        lines = re.findall(
            r"^ +protean db (.+) --domain=my_domain$", steps, re.MULTILINE
        )
        return [shlex.split(line) for line in lines]

    @pytest.mark.sqlite
    def test_the_steps_convert_a_numeric_column(self, tmp_path, monkeypatch):
        url = f"sqlite:///{tmp_path / 'shop.db'}"
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": "sqlite", "database_uri": url}},
        )
        project.copy_model(MIGRATION_MODELS / "priced_invoice.py")
        execute(
            url,
            "CREATE TABLE invoice (note VARCHAR(50) NOT NULL, total NUMERIC NOT NULL, "
            "number NUMERIC NOT NULL UNIQUE, fee NUMERIC(19, 4), "
            "id VARCHAR(36) NOT NULL PRIMARY KEY, _version INTEGER)",
            "INSERT INTO invoice VALUES "
            "('old', 123456789012345.125, 1, 4134311520.8435, '1', 0)",
        )
        project.run_ok("init")
        commands = self._commands()

        assert [command[0] for command in commands] == ["migrate", "upgrade"]
        for command in commands:
            project.run_ok(*command)

        long_value = Decimal("123456789012345.1234")
        with project.domain() as domain:
            invoice_cls = domain.registry.aggregates["domain.Invoice"].cls
            repository = domain.repository_for(invoice_cls)
            repository.add(invoice_cls(id="2", total=long_value, number=Decimal(2)))
            new = repository.get("2").total
            old = repository.get("1")
            by_fee = repository.query.filter(fee=Decimal("4134311520.8435")).all().items
        project.forget_modules()

        assert new == long_value
        assert old.total == Decimal("123456789012345.12")
        assert old.fee == Decimal("4134311520.8435")
        assert [invoice.id for invoice in by_fee] == ["1"]


class TestChangeADecimalIdentifierToStr:
    """The code that writes the new link into each child document."""

    @pytest.fixture
    def write_links(self, monkeypatch):
        """Return a function that runs the guide's code on in-memory indexes."""
        (code,) = (
            block
            for block in re.findall(
                r"^    ```python\n(.*?)^    ```$",
                _section("### Change a `Decimal` identifier to `str`"),
                re.MULTILINE | re.DOTALL,
            )
            if 'index="rate_tier"' in block
        )

        def run(indexes: dict[str, dict[str, dict[str, Any]]]) -> None:
            def scan(client, index):
                for document_id, source in list(indexes[index].items()):
                    yield {"_id": document_id, "_source": dict(source)}

            def update(index, id, doc, refresh):
                indexes[index][id].update(doc)

            client = types.SimpleNamespace(update=update)
            provider = types.SimpleNamespace(get_connection=lambda: client)
            monkeypatch.setattr("elasticsearch.helpers.scan", scan)
            monkeypatch.setattr(
                "protean.current_domain",
                types.SimpleNamespace(databases={"default": provider}),
            )
            exec(textwrap.dedent(code), {})

        return run

    def test_each_child_gets_the_text_of_its_parent(self, write_links):
        indexes = {
            "exchange_rate": {"1.10": {"value": 1.1}, "2": {"value": 2.0}},
            "rate_tier": {
                "a": {"exchange_rate_value": 1.1},
                "b": {"exchange_rate_value": 2.0},
                "orphan": {"exchange_rate_value": 9.5},
            },
        }

        write_links(indexes)

        assert indexes["rate_tier"] == {
            "a": {"exchange_rate_value": "1.10"},
            "b": {"exchange_rate_value": "2"},
            "orphan": {"exchange_rate_value": 9.5},
        }

    def test_an_ambiguous_link_stops_the_code_before_any_write(self, write_links):
        tiers = {
            "a": {"exchange_rate_value": 2.0},
            "b": {"exchange_rate_value": 1.1},
        }
        indexes = {
            "exchange_rate": {
                "1.10": {"value": 1.1},
                "1.1": {"value": 1.1},
                "2": {"value": 2.0},
            },
            "rate_tier": tiers,
        }

        with pytest.raises(ValueError, match=r"\{'b': \['1\.10', '1\.1'\]\}"):
            write_links(indexes)

        assert tiers == {
            "a": {"exchange_rate_value": 2.0},
            "b": {"exchange_rate_value": 1.1},
        }

        tiers["b"]["exchange_rate_value"] = "1.10"
        write_links(indexes)

        assert tiers == {
            "a": {"exchange_rate_value": "2"},
            "b": {"exchange_rate_value": "1.10"},
        }


class TestConvertASharedTypeColumn:
    """The table and rows are the ones released 0.18.2 wrote for these fields on SQLite."""

    OLD_TABLE = (
        "CREATE TABLE shipment (starts_at VARCHAR, due_on VARCHAR, quantity VARCHAR, "
        "weight VARCHAR, express VARCHAR, id VARCHAR(255) NOT NULL PRIMARY KEY, "
        "_version INTEGER)"
    )
    OLD_ROWS = (
        "INSERT INTO shipment VALUES "
        "('2026-01-01 09:00:00+00:00', '2026-01-02', '7', '1.5', '0', 'utc', 0), "
        "('2026-01-01 09:00:59.999999+05:30', NULL, '10', NULL, '1', 'offset', 0), "
        "('2026-01-01 09:00:00', NULL, NULL, NULL, NULL, 'naive', 0), "
        "(NULL, NULL, NULL, NULL, NULL, 'empty', 0)"
    )
    ODD_OFFSET = (
        "INSERT INTO shipment VALUES "
        "('2026-01-01 09:00:00+05:53:28', NULL, NULL, NULL, NULL, 'odd', 0)"
    )

    @pytest.fixture
    def project(self, tmp_path, monkeypatch):
        url = f"sqlite:///{tmp_path / 'shop.db'}"
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": "sqlite", "database_uri": url}},
        )
        project.copy_model(MIGRATION_MODELS / "shipment_with_shared_types.py")
        execute(url, self.OLD_TABLE, self.OLD_ROWS)
        return project

    @staticmethod
    def _part(anchor: str) -> str:
        """Return the text from the heading with ``anchor`` to the next heading."""
        return re.search(
            rf"^#+ .*\{{ #{anchor} \}}\n(.*?)(?=^#+ |^---$)",
            _page(),
            re.MULTILINE | re.DOTALL,
        )[1]

    def _blocks(self, anchor: str, language: str) -> list[str]:
        return [
            textwrap.dedent(block)
            for block in re.findall(
                rf"^ *```{language}\n(.*?)^ *```",
                self._part(anchor),
                re.MULTILINE | re.DOTALL,
            )
        ]

    @staticmethod
    def _assert_converted(domain):
        shipment_cls = domain.registry.aggregates["domain.Shipment"].cls
        repository = domain.repository_for(shipment_cls)
        nine = datetime(2026, 1, 1, 9, tzinfo=UTC)

        def ids(**filters):
            found = repository.query.filter(**filters).all().items
            return sorted(shipment.id for shipment in found)

        utc = repository.get("utc")
        assert (utc.starts_at, utc.due_on) == (nine, date(2026, 1, 2))
        assert (utc.quantity, utc.weight, utc.express) == (7, 1.5, False)
        offset = repository.get("offset")
        assert offset.starts_at == datetime(2026, 1, 1, 3, 30, 59, 999999, tzinfo=UTC)
        assert offset.express is True
        assert repository.get("naive").starts_at == nine
        assert repository.get("empty").starts_at is None
        assert ids(starts_at=nine) == ["naive", "utc"]
        assert ids(starts_at__lt=nine) == ["offset"]
        assert ids(due_on=date(2026, 1, 2)) == ["utc"]
        assert ids(quantity__gt=8) == ["offset"]

        repository.add(shipment_cls(id="new", starts_at=nine))
        assert ids(starts_at=nine) == ["naive", "new", "utc"]

    @pytest.mark.sqlite
    def test_the_rebuild_steps_keep_each_value(self, project):
        rename, copy, unread, drop = self._blocks(
            "convert-shared-types-on-sqlite", "sql"
        )
        with project.domain() as domain:
            database = provider_adapter(domain, "default")
            with database._engine.begin() as connection:
                connection.execute(text(self.ODD_OFFSET))
                connection.execute(text(rename))
            domain.setup_database()
            with database._engine.begin() as connection:
                connection.execute(text(copy))
                rows = connection.execute(text(unread)).all()
                connection.execute(text(drop))

            assert rows == [("odd", "2026-01-01 09:00:00+05:53:28")]
            self._assert_converted(domain)
        project.forget_modules()

    def _write_edited_migration(self, project):
        before, after = [
            block.removeprefix("# fragment\n")
            for block in self._blocks("migrate-shared-type-columns", "python")
        ]
        project.run_ok("init")
        project.run_ok("migrate", "-m", "typed columns")
        [migration] = project.root.glob("migrations/**/versions/*.py")
        source = migration.read_text(encoding="utf-8")
        head, body, tail = re.split(
            r"(?<=def upgrade\(\) -> None:\n)|(?=\n\ndef downgrade)", source
        )
        assert "alter_column" in body
        indent = functools.partial(textwrap.indent, prefix="    ")
        migration.write_text(
            head + indent(before) + body + "\n" + indent(after) + tail,
            encoding="utf-8",
        )

    @pytest.mark.sqlite
    def test_the_edited_migration_keeps_each_value(self, project):
        self._write_edited_migration(project)
        project.run_ok("upgrade")

        with project.domain() as domain:
            self._assert_converted(domain)
        project.forget_modules()

    @pytest.mark.sqlite
    def test_the_edited_migration_stops_at_a_datetime_it_cannot_read(self, project):
        url = f"sqlite:///{project.root / 'shop.db'}"
        execute(url, self.ODD_OFFSET)
        self._write_edited_migration(project)

        result = project.run("upgrade")

        assert result.exit_code != 0
        assert "2026-01-01 09:00:00+05:53:28" in f"{result.output}{result.exception}"
        with sqlite3.connect(project.root / "shop.db") as connection:
            columns = [
                row[1] for row in connection.execute("PRAGMA table_info(shipment)")
            ]
            stored = connection.execute(
                "SELECT starts_at FROM shipment WHERE id = 'odd'"
            ).fetchone()
        assert "starts_at_text" not in columns
        assert stored == ("2026-01-01 09:00:00+05:53:28",)

        [corrected] = re.findall(
            r"`([^`]+)` for `2026-01-01 09:00:00\+05:53:28`", _page()
        )
        execute(url, f"UPDATE shipment SET starts_at = '{corrected}' WHERE id = 'odd'")
        project.run_ok("upgrade")
        with project.domain() as domain:
            shipment_cls = domain.registry.aggregates["domain.Shipment"].cls
            odd = domain.repository_for(shipment_cls).get("odd")
            assert odd.starts_at == datetime(2026, 1, 1, 3, 6, 32, tzinfo=UTC)
        project.forget_modules()

    @pytest.mark.sqlite
    def test_the_unedited_migration_keeps_only_the_year(self, project):
        project.run_ok("init")
        project.run_ok("migrate", "-m", "typed columns")
        project.run_ok("upgrade")

        with sqlite3.connect(project.root / "shop.db") as connection:
            stored = connection.execute(
                "SELECT starts_at, due_on FROM shipment WHERE id = 'utc'"
            ).fetchone()
        assert stored == (2026, 2026)

    @pytest.mark.postgresql
    def test_the_postgresql_statements_keep_each_instant(self):
        [statements] = self._blocks("convert-shared-types-on-postgresql", "sql")
        with fresh_database(POSTGRES_URI) as url:
            execute(
                url,
                self.OLD_TABLE,
                self.OLD_ROWS,
                "SET TIME ZONE 'America/Vancouver';" + statements,
            )
            engine = create_engine(url)
            with engine.connect() as connection:
                rows = dict(
                    connection.execute(text("SELECT id, starts_at FROM shipment")).all()
                )
                express = connection.execute(
                    text("SELECT express, quantity FROM shipment WHERE id = 'utc'")
                ).one()
            engine.dispose()

        assert rows == {
            "utc": datetime(2026, 1, 1, 9),
            "offset": datetime(2026, 1, 1, 3, 30, 59, 999999),
            "naive": datetime(2026, 1, 1, 9),
            "empty": None,
        }
        assert tuple(express) == (False, 7)

    def test_the_row_links_the_steps_and_the_steps_name_each_type(self):
        row = _row("a-field-typed-by-a-type-statement-gets-a-typed-column")
        section = "convert-the-column-of-a-field-typed-by-a-type-statement"

        assert f"](#{section})" in row
        assert "IncorrectUsageError" in row
        named = set(re.findall(r"`([\w.]+)[`\[]", self._types_table()))
        assert named >= {
            "datetime", "date", "int", "float", "bool", "Decimal", "list", "dict",
            "time", "timedelta", "set", "uuid.UUID", "bytes",
        }  # fmt: skip

    @staticmethod
    def _types_table() -> str:
        text = _page()
        start = text.index("| Value of the `type` statement |")
        return text[start : text.index("\n\n", start)]


class ReplaceSection:
    """The steps of a section that replaces a unique field in an existing table."""

    HEADING: str

    def _section(self) -> str:
        section = _page().split(self.HEADING)[1]
        return section[: section.index("\n---\n")]

    def _blocks(self) -> list[str]:
        """Return the Python blocks of the steps, in page order."""
        return [
            textwrap.dedent(block)
            for block in re.findall(
                r"^    ```python\n(.*?)^    ```$",
                self._section(),
                re.DOTALL | re.MULTILINE,
            )
        ]

    def _upgrade_function(self, *, required: bool) -> str:
        """Return the ``upgrade()`` of the steps for a required or optional value object."""
        (code,) = [block for block in self._blocks() if "def upgrade()" in block]
        if required:
            return code
        code, count = re.subn(
            r"^ +batch_op\.alter_column\(\n.*\n +\)\n", "", code, flags=re.MULTILINE
        )
        assert count == 2
        return code

    def _migrate_command(self, message: str) -> list[str]:
        command = f'protean db migrate -m "{message}"'
        assert command in self._section()
        return shlex.split(command)[2:]

    def _write_upgrade(self, project, *, required: bool) -> None:
        """Replace ``upgrade()`` in the generated revision with that of the steps."""
        (revision,) = project.versions()
        head, rest = revision.read_text().split("def upgrade() -> None:\n")
        downgrade = rest[rest.index("def downgrade()") :]
        revision.write_text(
            f"{head}{self._upgrade_function(required=required)}\n\n{downgrade}"
        )


class TestReplaceAUniqueDict(ReplaceSection):
    HEADING = "\n## Replace a unique dict field in an existing table\n"

    def _project(self, tmp_path, monkeypatch, model: str, *, not_null: bool = False):
        url = f"sqlite:///{tmp_path / 'shop.db'}"
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": "sqlite", "database_uri": url}},
        )
        project.copy_model(MIGRATION_MODELS / model)
        rows = ["('1', '{\"mon\": 9, \"tue\": 10}', 0)"]
        if not not_null:
            rows.append("('2', NULL, 0)")
        execute(
            url,
            "CREATE TABLE shop (id VARCHAR(36) NOT NULL PRIMARY KEY, "
            f"opens JSON{' NOT NULL' if not_null else ''} UNIQUE, _version INTEGER)",
            f"INSERT INTO shop VALUES {', '.join(rows)}",
        )
        project.run_ok("init")
        return project

    @staticmethod
    def _stored(project) -> dict[str, Any]:
        with project.domain() as domain:
            shop_cls = domain.registry.aggregates["domain.Shop"].cls
            shops = domain.repository_for(shop_cls).query.all().items
            stored = {
                shop.id: shop.to_dict()["opens"] if shop.opens is not None else None
                for shop in shops
            }
        project.forget_modules()
        return stored

    @pytest.mark.sqlite
    @pytest.mark.parametrize("required", [True, False])
    def test_the_steps_keep_the_stored_values(self, tmp_path, monkeypatch, required):
        model = (
            "shop_with_unique_hours.py"
            if required
            else "shop_with_optional_unique_hours.py"
        )
        project = self._project(tmp_path, monkeypatch, model, not_null=required)
        project.run_ok(*self._migrate_command("replace the unique dict"))
        self._write_upgrade(project, required=required)
        project.run_ok("upgrade")

        # `check` exits with an error when a column or its nullability differs.
        project.run_ok("check")
        assert unique_constraints(f"sqlite:///{tmp_path / 'shop.db'}", "shop") == {
            "shop_opens_mon_opens_tue_key": ["opens_mon", "opens_tue"]
        }
        expected = {"1": {"mon": 9, "tue": 10}}
        if not required:
            expected["2"] = None
        assert self._stored(project) == expected

    @pytest.mark.sqlite
    def test_removing_unique_keeps_the_dict_values(self, tmp_path, monkeypatch):
        project = self._project(tmp_path, monkeypatch, "shop_with_dict_hours.py")
        project.run_ok(*self._migrate_command("drop the unique constraint"))
        project.run_ok("upgrade")

        project.run_ok("check")
        assert self._stored(project) == {"1": {"mon": 9, "tue": 10}, "2": None}

    @pytest.mark.postgresql
    def test_a_custom_jsonb_column_keeps_its_constraint(self):
        class Shop(Aggregate):
            opens: dict[str, int] | None = None

        class ShopModel(DatabaseModel, part_of=Shop):
            opens = Column(JSONB, unique=True)

        with fresh_database(POSTGRES_URI) as url:
            domain = Domain(
                name="Shops",
                config={
                    "databases": {
                        "default": {"provider": "postgresql", "database_uri": url}
                    }
                },
            )
            domain.register(Shop)
            domain.register(ShopModel)
            domain.init(traverse=False)
            with domain.domain_context():
                domain.setup_database()
                repository = domain.repository_for(Shop)
                repository.add(Shop(opens={"mon": 9, "tue": 10}))
                with pytest.raises(TransactionError, match="shop_opens_key"):
                    repository.add(Shop(opens={"tue": 10, "mon": 9}))
            domain.close()


class TestReplaceAUniqueListOrSet(ReplaceSection):
    HEADING = "\n## Replace a unique list or set field in an existing table\n"

    def _project(self, tmp_path, monkeypatch, model: str, *, not_null: bool = False):
        url = f"sqlite:///{tmp_path / 'rota.db'}"
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": "sqlite", "database_uri": url}},
        )
        project.copy_model(MIGRATION_MODELS / model)
        rows = ["('1', '[9, 12]', 0)"]
        if not not_null:
            rows.append("('2', NULL, 0)")
        execute(
            url,
            "CREATE TABLE shift (id VARCHAR(36) NOT NULL PRIMARY KEY, "
            f"hours JSON{' NOT NULL' if not_null else ''} UNIQUE, _version INTEGER)",
            f"INSERT INTO shift VALUES {', '.join(rows)}",
        )
        project.run_ok("init")
        return project

    @staticmethod
    def _stored(project) -> dict[str, Any]:
        with project.domain() as domain:
            shift_cls = domain.registry.aggregates["domain.Shift"].cls
            shifts = domain.repository_for(shift_cls).query.all().items
            stored = {shift.id: shift.to_dict()["hours"] for shift in shifts}
        project.forget_modules()
        return stored

    @pytest.mark.sqlite
    @pytest.mark.parametrize("required", [True, False])
    def test_the_steps_keep_the_stored_values(self, tmp_path, monkeypatch, required):
        model = (
            "shift_with_unique_span.py"
            if required
            else "shift_with_optional_unique_span.py"
        )
        project = self._project(tmp_path, monkeypatch, model, not_null=required)
        project.run_ok(*self._migrate_command("replace the unique list"))
        self._write_upgrade(project, required=required)
        project.run_ok("upgrade")

        # `check` exits with an error when a column or its nullability differs.
        project.run_ok("check")
        assert unique_constraints(f"sqlite:///{tmp_path / 'rota.db'}", "shift") == {
            "shift_hours_low_hours_high_key": ["hours_low", "hours_high"]
        }
        expected = {"1": {"low": 9, "high": 12}}
        if not required:
            expected["2"] = None
        assert self._stored(project) == expected

    @pytest.mark.sqlite
    def test_removing_unique_keeps_the_list_values(self, tmp_path, monkeypatch):
        project = self._project(tmp_path, monkeypatch, "shift_with_hours_list.py")
        project.run_ok(*self._migrate_command("drop the unique constraint"))
        project.run_ok("upgrade")

        project.run_ok("check")
        assert unique_constraints(f"sqlite:///{tmp_path / 'rota.db'}", "shift") == {}
        assert self._stored(project) == {"1": [9, 12], "2": None}

    def _array_column(self, column: str) -> str:
        """Return the column that the page writes for ``column`` on PostgreSQL."""
        (array,) = re.findall(
            rf'`(sa\.column\("{column}", sa\.ARRAY\(.+?\)\))`', self._section()
        )
        return array

    @pytest.mark.sqlite
    def test_the_steps_keep_the_other_operations_of_the_revision(
        self, tmp_path, monkeypatch
    ):
        url = f"sqlite:///{tmp_path / 'rota.db'}"
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": "sqlite", "database_uri": url}},
        )
        project.copy_model(MIGRATION_MODELS / "shift_with_unique_span.py")
        execute(
            url,
            "CREATE TABLE shift (id VARCHAR(255) NOT NULL PRIMARY KEY, "
            "hours JSON NOT NULL UNIQUE, _version INTEGER)",
            "INSERT INTO shift VALUES ('1', '[9, 12]', 0)",
        )
        project.run_ok("init")
        project.run_ok(*self._migrate_command("replace the unique list"))
        (revision,) = project.versions()
        generated = revision.read_text(encoding="utf-8")
        upgrade = generated[: generated.index("def downgrade()")]
        (id_change,) = re.findall(
            r"^ +batch_op\.alter_column\(['\"]id['\"],\n.*?\)$",
            upgrade,
            re.DOTALL | re.MULTILINE,
        )
        self._write_upgrade(project, required=True)
        head, downgrade = revision.read_text(encoding="utf-8").split("def downgrade()")
        revision.write_text(
            f"{head.rstrip()}\n\n"
            "    with op.batch_alter_table('shift', naming_convention=naming) as batch_op:\n"
            f"{id_change}\n\n\ndef downgrade(){downgrade}",
            encoding="utf-8",
        )
        project.run_ok("upgrade")

        project.run_ok("check")
        assert self._stored(project) == {"1": {"low": 9, "high": 12}}

    @pytest.mark.postgresql
    def test_the_steps_copy_a_postgresql_array(self, tmp_path, monkeypatch):
        with fresh_database(POSTGRES_URI) as url:
            project = make_project(
                tmp_path,
                monkeypatch,
                {"default": {"provider": "postgresql", "database_uri": url}},
            )
            project.copy_model(MIGRATION_MODELS / "shift_with_unique_span.py")
            execute(
                url,
                "CREATE TABLE shift (id VARCHAR(36) NOT NULL PRIMARY KEY, "
                "hours INTEGER[] NOT NULL UNIQUE, _version INTEGER)",
                "INSERT INTO shift VALUES ('1', '{9,12}', 0)",
            )
            project.run_ok("init")
            project.run_ok(*self._migrate_command("replace the unique list"))
            self._write_upgrade(project, required=True)
            (revision,) = project.versions()
            self._replace_once(
                revision, 'sa.column("hours", sa.JSON)', self._array_column("hours")
            )
            project.run_ok("upgrade")

            project.run_ok("check")
            assert unique_constraints(url, "shift") == {
                "shift_hours_low_hours_high_key": ["hours_low", "hours_high"]
            }
            assert self._stored(project) == {"1": {"low": 9, "high": 12}}

    @staticmethod
    def _replace_once(revision: pathlib.Path, old: str, new: str) -> None:
        code = revision.read_text(encoding="utf-8")
        assert code.count(old) == 1
        revision.write_text(code.replace(old, new), encoding="utf-8")

    def _copy_members(self, project) -> None:
        """Insert the page's copy before the revision first changes the ``team`` table."""
        (copy,) = [block for block in self._blocks() if "membership" in block]
        (revision,) = project.versions()
        code = revision.read_text(encoding="utf-8")
        before = re.search(
            r"^    (?:with )?op\.\w+\(.*['\"]team['\"]", code, re.MULTILINE
        )
        assert before is not None
        created = re.search(r"create_table\(\s*['\"]membership['\"]", code)
        assert created is not None
        assert created.start() < before.start()
        revision.write_text(
            f"{code[: before.start()]}{textwrap.indent(copy, '    ')}\n"
            f"{code[before.start() :]}",
            encoding="utf-8",
        )

    @staticmethod
    def _memberships(project) -> list[tuple[str, str, int]]:
        with project.domain() as domain:
            membership_cls = domain.registry.aggregates["domain.Membership"].cls
            repo = domain.repository_for(membership_cls)
            records = repo.query.all().items
            assert len({record.id for record in records}) == len(records)
            assert [repo.get(record.id) for record in records] == records
            stored = sorted(
                (record.team_id, record.user_id, record._version) for record in records
            )
        project.forget_modules()
        return stored

    @pytest.mark.sqlite
    def test_the_steps_copy_each_distinct_member(self, tmp_path, monkeypatch):
        url = f"sqlite:///{tmp_path / 'clubs.db'}"
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": "sqlite", "database_uri": url}},
        )
        project.copy_model(MIGRATION_MODELS / "team_with_memberships.py")
        execute(
            url,
            "CREATE TABLE team (id VARCHAR(36) NOT NULL PRIMARY KEY, "
            "name VARCHAR(50) NOT NULL, members JSON UNIQUE, _version INTEGER)",
            "INSERT INTO team VALUES "
            """('1', 'Red', '["ana", "ben", "ana"]', 0), """
            """('2', 'Blue', '["ana"]', 0), ('3', 'Green', NULL, 0)""",
        )
        project.run_ok("init")
        project.run_ok(*self._migrate_command("one record per member"))
        self._copy_members(project)
        project.run_ok("upgrade")

        project.run_ok("check")
        assert self._memberships(project) == [
            ("1", "ana", 0),
            ("1", "ben", 0),
            ("2", "ana", 0),
        ]

    @pytest.mark.sqlite
    def test_the_steps_copy_each_member_on_a_uuid_domain(self, tmp_path, monkeypatch):
        url = f"sqlite:///{tmp_path / 'clubs.db'}"
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": "sqlite", "database_uri": url}},
            identity_type="uuid",
        )
        project.copy_model(MIGRATION_MODELS / "team_with_memberships.py")
        team_id = uuid4()
        execute(
            url,
            "CREATE TABLE team (id CHAR(32) NOT NULL PRIMARY KEY, "
            "name VARCHAR(50) NOT NULL, members JSON UNIQUE, _version INTEGER)",
            f"""INSERT INTO team VALUES ('{team_id.hex}', 'Red', '["ana", "ben"]', 0)""",
        )
        project.run_ok("init")
        project.run_ok(*self._migrate_command("one record per member"))
        self._copy_members(project)
        (revision,) = project.versions()
        code = revision.read_text(encoding="utf-8")
        changes = re.findall(
            r"[Ww]rite\s+`([^`]+)`\s+in\s+place\s+of\s+`((?:sa\.column\(\"id\"|id=|team_id=)[^`]*)`",
            self._section(),
        )
        assert len(changes) == 3
        for new, old in changes:
            code, count = re.subn(rf"(?<!\w){re.escape(old)}", new, code)
            assert count == (2 if old.startswith("sa.column") else 1)
        revision.write_text(code, encoding="utf-8")
        project.run_ok("upgrade")

        project.run_ok("check")
        assert self._memberships(project) == [
            (str(team_id), "ana", 0),
            (str(team_id), "ben", 0),
        ]

    @pytest.mark.postgresql
    def test_the_steps_copy_the_members_of_a_postgresql_array(
        self, tmp_path, monkeypatch
    ):
        with fresh_database(POSTGRES_URI) as url:
            project = make_project(
                tmp_path,
                monkeypatch,
                {"default": {"provider": "postgresql", "database_uri": url}},
            )
            project.copy_model(MIGRATION_MODELS / "team_with_memberships.py")
            execute(
                url,
                "CREATE TABLE team (id VARCHAR(36) NOT NULL PRIMARY KEY, "
                "name VARCHAR(50) NOT NULL, members VARCHAR[] UNIQUE, _version INTEGER)",
                "INSERT INTO team VALUES "
                "('1', 'Red', '{ana,ben,ana}', 0), ('2', 'Green', NULL, 0)",
            )
            project.run_ok("init")
            project.run_ok(*self._migrate_command("one record per member"))
            self._copy_members(project)
            (revision,) = project.versions()
            self._replace_once(
                revision, 'sa.column("members", sa.JSON)', self._array_column("members")
            )
            project.run_ok("upgrade")

            project.run_ok("check")
            assert self._memberships(project) == [("1", "ana", 0), ("1", "ben", 0)]


class TestPageShape:
    @staticmethod
    def _sections() -> list[tuple[str, str]]:
        return [
            (line, anchor)
            for line, anchor in headings(_page())
            if line.startswith("## ")
        ]

    def test_the_page_opens_with_the_checklist(self):
        titles = [line for line, _ in self._sections()]

        assert titles[:2] == ["## Upgrade checklist", "## Changes"]
        assert titles[-1] == "## For adapter authors"

    def test_the_checklist_links_every_section(self):
        text = _page()
        checklist = text[text.index("## Upgrade checklist") : text.index("## Changes")]
        sections = [anchor for _, anchor in self._sections()[2:-1]]

        assert sections
        for anchor in sections:
            assert f"](#{anchor})" in checklist, anchor

    def test_each_row_declares_one_id_on_its_label(self):
        rows = _rows()

        assert rows
        assert [
            row
            for row in rows
            if not _cells(row)[0].startswith("**")
            or len(declared_ids(_cells(row)[0])) != 1
            or any(declared_ids(cell) for cell in _cells(row)[1:])
        ] == []

    # Rows whose label changed after the id was published, by id. The id stays, so
    # links keep resolving.
    RENAMED = {
        "basedatabase-is-removed-domaindatabasesname-returns-a-database-service": "`BaseDatabase` is removed, and `domain.databases[name]` returns a `Database` service",
        "basebroker-is-removed-broker-adapters-implement-brokerport": "`BaseBroker` is removed, and broker adapters implement `BrokerPort`",
        "baseeventstore-is-removed-event-store-adapters-implement-eventstoreport": "`BaseEventStore` is removed, and event store adapters implement `EventStorePort`",
        "deleting-an-absent-cache-or-provider-raises-keyerror": "Deleting an absent cache or database raises `KeyError`",
        "a-providers-_raw-is-now-raw-on-rawqueryproviderport": "A provider's `_raw()` is now `raw()` on `RawQueryDatabasePort`",
        "a-loaded-hasone-child-is-unchanged": "A loaded single child is unchanged",
        "adding-or-removing-a-hasmany-child-advances-the-version": "Adding or removing a child of a list field advances the version",
        "a-custom-set-field-refuses-a-list-item-that-json-cannot-hold": "A set field refuses a converted item that JSON cannot hold",
        "a-childs-reference-to-its-parent-must-carry-the-parents-name-and-link": "A child leaves the link to its parent to the parent's field",
        "a-hasmany-field-records-changes-to-its-list": "A child list field records changes to its list",
        "a-child-moved-to-an-occupied-hasone-field-replaces-the-child-there": "A child moved to an occupied single child field replaces the child there",
        "a-new-hasone-object-with-the-stored-identity-replaces-the-stored-child": "A new object with the stored identity replaces the stored child in a single child field",
        "a-new-hasmany-object-with-a-removed-childs-identity-replaces-the-stored-child": "A new object with a removed child's identity replaces the stored child in a child list",
        "an-empty-hasone-field-of-an-event-sourced-aggregate-reads-none": "An empty single child field of an event-sourced aggregate reads `None`",
        "a-status-transition-map-refuses-a-state-outside-its-enum": "A transition map refuses a state outside its Enum",
        "a-validators-valueerror-on-a-valueobject-or-reference-field-is-reported-under-the-field-name": "A validator's `ValueError` on a value object field is reported under the field name",
        "a-reference-field-raises-for-an-object-of-the-wrong-class": "A child's parent field raises for an object of the wrong class",
        "a-unique-field-with-referenced_as-rejects-a-duplicate": "A unique field with a stored name rejects a duplicate",
        "a-dict-passed-as-a-value-object-or-hasone-entity-gets-dotted-error-keys": "A dict passed to `from_dict` for a child entity gets dotted error keys",
        "mypy-with-the-plugin-applies-auto_add_id_fieldfalse-to-a-decorated-class": "mypy with the plugin adds no `id` for `auto_add_id_field=False` or `abstract=True`",
        "a-child-removed-from-one-of-two-fields-stays-in-the-other": "A child links to one field of its parent",
    }

    def test_each_row_id_is_the_slug_of_its_label(self):
        """Two rows that swap ids send each link to the other change."""
        mismatched = {}
        for row in _rows():
            label = _cells(row)[0]
            (row_id,) = declared_ids(label)
            title = re.sub(r"\{#[^}]*\}", "", label)
            if slug(title) != row_id:
                mismatched[row_id] = title.strip().strip("*")

        assert mismatched == self.RENAMED


class TestRemovedFieldNames:
    """Each removed field form has its old form on the page."""

    @staticmethod
    def _section() -> str:
        _, _, rest = _page().partition(
            "\n## The type-named field functions are removed\n"
        )
        return rest.partition("\n## ")[0]

    def _before_cells(self) -> list[str]:
        table = [
            _cells(line)[0]
            for line in self._section().splitlines()
            if line.startswith("| `")
        ]
        assert table
        return table

    @pytest.mark.parametrize("form", [*REMOVED, "auto_now", "auto_now_add", "pickled"])
    def test_the_table_maps_the_removed_form(self, form):
        assert any(re.search(rf"\b{form}\b", cell) for cell in self._before_cells())

    def test_the_section_gives_the_upgrade_command(self):
        assert "\nprotean upgrade src/\n" in self._section()


class TestRewriteOfDatetimeText:
    OLD_TEXT = '["2026-01-01T09:00:00"]'
    NINE = datetime(2026, 1, 1, 9)

    @pytest.fixture
    def meetings(self, tmp_path):
        domain = Domain(
            name="Meetings",
            config={
                "databases": {
                    "default": {
                        "provider": "sqlite",
                        "database_uri": f"sqlite:///{tmp_path / 'meetings.db'}",
                    }
                }
            },
        )

        class Meeting(Aggregate):
            slots: list[datetime] | None = None

        domain.register(Meeting)

        domain.init(traverse=False)
        with domain.domain_context():
            domain.setup_database()
            try:
                yield domain, Meeting
            finally:
                domain.drop_database()

    @staticmethod
    def _add_with_text(domain, meeting_cls, slots, stored) -> str:
        """Save a row, then give it the text that an earlier version stored."""
        meeting = meeting_cls(slots=slots)
        domain.repository_for(meeting_cls).add(meeting)
        with provider_adapter(domain, "default")._engine.begin() as connection:
            connection.execute(
                text("UPDATE meeting SET slots = :stored WHERE id = :id"),
                {"stored": stored, "id": meeting.id},
            )
        return str(meeting.id)

    @staticmethod
    def _run(domain, meeting_cls, marker: str) -> None:
        [script] = [
            textwrap.dedent(block)
            for block in re.findall(
                r"^ *```python\n(.*?)^ *```",
                _page(),
                flags=re.MULTILINE | re.DOTALL,
            )
            if marker in block
        ]
        exec(script, {"domain": domain, "Meeting": meeting_cls})

    def test_the_script_rewrites_old_text_past_a_row_that_holds_null(self, meetings):
        domain, meeting_cls = meetings
        self._add_with_text(domain, meeting_cls, [datetime(2025, 1, 1)], "null")
        old = self._add_with_text(domain, meeting_cls, [self.NINE], self.OLD_TEXT)
        dao = domain.repository_for(meeting_cls)._dao
        assert dao.query.filter(slots=[self.NINE]).all().items == []

        self._run(domain, meeting_cls, "meeting.slots = list")

        [found] = dao.query.filter(slots=[self.NINE]).all().items
        assert found.id == old


class TestAUniqueValueObjectConstraint:
    HEADING = "\n## A unique value object gets a database constraint\n"
    CONSTRAINT = "contact_phone_country_code_phone_number_key"
    COLUMNS = ("phone_country_code", "phone_number")

    def _section(self) -> str:
        section = _page().split(self.HEADING)[1]
        return section[: section.index("\n---\n")]

    def _project(self, tmp_path, monkeypatch, provider, url, phone_columns):
        project = make_project(
            tmp_path,
            monkeypatch,
            {"default": {"provider": provider, "database_uri": url}},
        )
        project.copy_model(MIGRATION_MODELS / "contact_with_unique_phone.py")
        execute(
            url,
            "CREATE TABLE contact (id VARCHAR(36) NOT NULL PRIMARY KEY, "
            f"{phone_columns}, _version INTEGER)",
        )
        project.run_ok("init")
        return project

    def _migrate(self, project):
        assert 'protean db migrate -m "unique phone"' in self._section()
        return project.run_ok("migrate", "-m", "unique phone")

    @pytest.mark.sqlite
    def test_the_revision_creates_the_constraint(self, tmp_path, monkeypatch):
        url = f"sqlite:///{tmp_path / 'contacts.db'}"
        project = self._project(
            tmp_path,
            monkeypatch,
            "sqlite",
            url,
            "phone_country_code VARCHAR(4), phone_number VARCHAR(15)",
        )
        execute(url, "INSERT INTO contact VALUES ('1', '91', '1', 0)")
        self._migrate(project)
        project.run_ok("upgrade")

        project.run_ok("check")
        assert self.CONSTRAINT in self._section()
        assert unique_constraints(url, "contact") == {
            self.CONSTRAINT: list(self.COLUMNS)
        }

    @pytest.mark.sqlite
    def test_the_revision_for_a_pickled_column(self, tmp_path, monkeypatch):
        """The page says that it drops the column and creates the constraint."""
        url = f"sqlite:///{tmp_path / 'contacts.db'}"
        project = self._project(
            tmp_path, monkeypatch, "sqlite", url, "phone BLOB UNIQUE"
        )
        self._migrate(project)
        (revision,) = project.versions()
        text = revision.read_text(encoding="utf-8")
        upgrade = text[text.index("def upgrade()") : text.index("def downgrade()")]

        assert "drop_column('phone')" in upgrade.replace('"', "'")
        assert self.CONSTRAINT in upgrade

    @pytest.mark.mssql
    def test_the_steps_on_sql_server(self, tmp_path, monkeypatch):
        (block,) = re.findall(
            r"^ +```python\n(.*?)^ +```$", self._section(), re.DOTALL | re.MULTILINE
        )
        (command,) = re.findall(r"`alembic (.+?)`", self._section())
        with fresh_database(MSSQL_URI) as url:
            project = self._project(
                tmp_path,
                monkeypatch,
                "mssql",
                url,
                "phone_country_code VARCHAR(4), phone_number VARCHAR(15)",
            )
            execute(url, "INSERT INTO contact VALUES ('1', '91', '1', 0)")
            result = self._migrate(project)
            assert "No changes detected; no migration written." in result.output

            project.alembic(*shlex.split(command))
            (revision,) = project.versions()
            head = revision.read_text(encoding="utf-8").split("def upgrade()")[0]
            revision.write_text(head + textwrap.dedent(block), encoding="utf-8")

            project.run_ok("upgrade")
            assert self._unique_columns(url) == self.COLUMNS
            project.run_ok("downgrade", "-1")
            assert self._unique_columns(url) == ()

    def _unique_columns(self, url) -> tuple[str, ...]:
        """Return the columns of the constraint, which SQL Server lists as an index."""
        engine = create_engine(url)
        try:
            indexes = inspect(engine).get_indexes("contact")
        finally:
            engine.dispose()
        return tuple(
            column
            for index in indexes
            if index["name"] == self.CONSTRAINT
            for column in index["column_names"]
        )
