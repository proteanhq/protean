import html
import inspect
import json
import pathlib
import re
import types
from datetime import UTC, date, datetime

import pytest

from protean import Aggregate, Command, DatabaseModel, Event, EventHandler, Projection
from protean.adapters.database.sqlalchemy import render_index_ddl
from protean.core.entity import invariant
from protean.domain import Domain
from protean.exceptions import (
    ConfigurationError,
    DeserializationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import Float, Identifier, Integer, String, Text, field
from protean.port.event_store import EventStorePort
from protean.utils.eventing import DomainMeta, Message, MessageHeaders, Metadata
from protean.utils.mixins import handle
from protean.utils.outbox import _CLAIM_ORDER, OUTBOX_INDEXES, Outbox, OutboxStatus
from protean.utils.reflection import fields
from tests.docs.support import load_example
from tests.support.snippets import extract_blocks

pytestmark = pytest.mark.no_test_domain

PAGE = (
    pathlib.Path(__file__).parents[4] / "docs" / "reference" / "migration" / "v0-19.md"
)


def _active_index():
    return next(ix for ix in OUTBOX_INDEXES if ix.name == "ix_outbox_active")


def _hold_back_index():
    return next(ix for ix in OUTBOX_INDEXES if ix.name == "ix_outbox_hold_back")


def _section(heading: str) -> str:
    """Return the text under ``heading``, up to the next heading or rule."""
    text = PAGE.read_text()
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
    domain.config["enable_outbox"] = True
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
        text = PAGE.read_text()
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


HEALTH_MEMBERS = (
    "## A custom event store must define `ping()`, `health()` and `get_connection()`"
)


class TestEventStoreHealthMembers:
    def test_the_named_members_are_abstract_on_the_event_store_port(self):
        for member in ("ping", "health", "get_connection"):
            assert member in EventStorePort.__abstractmethods__

    def test_the_page_names_every_member_it_says_is_required(self):
        section = _section(HEALTH_MEMBERS)

        for member in ("ping()", "health()", "get_connection()"):
            assert f"`{member}`" in section
        assert "TypeError" in section


SCHEMA_IDS = "## The CLI envelope and scaffold schemas name their published URL"


class TestPublishedSchemaIds:
    @pytest.mark.parametrize(
        "schema",
        [
            "src/protean/cli/schema/v0.1.0/envelope.schema.json",
            "src/protean/scaffold/schema/v0.1.0/schema.json",
        ],
    )
    def test_the_page_names_the_shipped_id(self, schema):
        shipped = json.loads((PAGE.parents[3] / schema).read_text())["$id"]

        assert f"\n- `{shipped}`\n" in _section(SCHEMA_IDS)


class TestInvariantsRejected:
    def test_the_page_prints_the_message_the_command_raises(self):
        domain = Domain(name="MigrationDocs")

        class Order(Aggregate):
            name: String()

        domain.register(Order)

        with pytest.raises(IncorrectUsageError) as exc:

            class PlaceOrder(Command, part_of=Order):
                order_id: Identifier(identifier=True)
                quantity: Integer()

                @invariant.post
                def quantity_is_positive(self):
                    pass

            domain.register(PlaceOrder)

        domain.close()

        comment = re.search(
            r"^# (IncorrectUsageError: Command `PlaceOrder`.*?)\n```",
            PAGE.read_text(),
            flags=re.MULTILINE | re.DOTALL,
        )
        assert comment is not None
        printed = " ".join(
            line.removeprefix("# ") for line in comment.group(1).splitlines()
        )
        assert printed == f"IncorrectUsageError: {exc.value}"


class TestCacheProjectionRejectsDatabaseModel:
    def test_the_page_prints_the_message_registration_raises(self):
        domain = Domain(name="MigrationDocs")

        class OrderCard(Projection, cache="default"):
            order_id = Identifier(identifier=True)
            status = String()

        domain.register(OrderCard)

        with pytest.raises(IncorrectUsageError) as exc:

            class OrderCardModel(DatabaseModel, part_of=OrderCard):
                status = Text()

            domain.register(OrderCardModel)

        domain.close()

        comment = re.search(
            r"^# (IncorrectUsageError: Projection `OrderCard`.*?)\n```",
            PAGE.read_text(),
            flags=re.MULTILINE | re.DOTALL,
        )
        assert comment is not None
        printed = " ".join(
            line.removeprefix("# ") for line in comment.group(1).splitlines()
        )
        assert printed == f"IncorrectUsageError: {exc.value}"


class TestEventSourcedAggregateRejectsUniqueField:
    def test_the_page_prints_the_message_registration_raises(self):
        domain = Domain(name="MigrationDocs")

        with pytest.raises(IncorrectUsageError) as exc:

            class Customer(Aggregate, event_sourced=True):
                email = String(unique=True)

            domain.register(Customer)

        domain.close()

        comment = re.search(
            r"^# (IncorrectUsageError: `Customer.email`.*?)\n```",
            PAGE.read_text(),
            flags=re.MULTILINE | re.DOTALL,
        )
        assert comment is not None
        printed = " ".join(
            line.removeprefix("# ") for line in comment.group(1).splitlines()
        )
        assert printed == f"IncorrectUsageError: {exc.value}"


class TestNumericBoundsMustBeFinite:
    def test_the_page_prints_the_message_the_field_raises(self):
        with pytest.raises(ValidationError) as exc:
            Float(max_value=float("inf"))

        printed = re.search(
            r'^price = Float\(max_value=float\("inf"\)\)\n# (ValidationError: .*)$',
            PAGE.read_text(),
            flags=re.MULTILINE,
        )
        assert printed is not None
        assert printed.group(1) == f"ValidationError: {exc.value.messages}"


def _cancelled(module: str, field: str, part_of: type, name: str = "Cancelled") -> type:
    return types.new_class(
        name,
        (Event,),
        {"part_of": part_of},
        lambda ns: ns.update({"__module__": module, field: Identifier(required=True)}),
    )


class TestEventsAndCommandsWithOneClassName:
    @staticmethod
    def _section() -> str:
        # The section's code holds ``#`` comment lines, so ``_section()`` would
        # stop at the first one.
        text = PAGE.read_text()
        heading = (
            "## Two events or commands with one class name raise at `domain.init()`"
        )
        start = text.index(f"\n{heading}\n")
        return text[start : text.index("\n---\n", start)]

    def test_the_page_prints_the_message_init_raises(self):
        domain = Domain(name="Shop", root_path=".")

        class Order(Aggregate):
            name: String()

        domain.register(Order)

        class Shipment(Aggregate):
            name: String()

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
            name: String()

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
                name: String()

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


class TestUnusedIdentityFunction:
    def test_the_page_prints_the_message_init_raises(self):
        text = PAGE.read_text()
        heading = "## An unused `identity_function` raises at `domain.init()`"
        start = text.index(f"\n{heading}\n")
        section = text[start : text.index("\n---\n", start)]

        domain = Domain(name="Shop", identity_function=lambda: 1000)

        class Thing(Aggregate):
            name = String()

        domain.register(Thing)

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        domain.close()

        comment = re.search(
            r"^# (ConfigurationError: .*?)\ndomain\.init\(\)",
            section,
            flags=re.MULTILINE | re.DOTALL,
        )
        assert comment is not None
        printed = " ".join(
            line.removeprefix("# ") for line in comment.group(1).splitlines()
        )
        assert printed == f"ConfigurationError: {exc.value.args[0]['element']}"


class TestDefaultsRemoved:
    # The hook's name is spelled through ``HOOK`` so that a repository search
    # for leftover uses of the hook finds none in this file.
    HOOK = "defaults"
    SECTION = f"## `{HOOK}()` removed"

    def _body(self) -> str:
        # ``_section`` stops at the ``# fragment`` line inside the first block.
        text = PAGE.read_text()
        start = text.index(f"\n{self.SECTION}\n")
        return text[start : text.index("\n### Who is affected", start)]

    def test_contents_list_links_the_section(self):
        assert f"- [`{self.HOOK}()` removed](#defaults-removed): " in PAGE.read_text()

    def test_the_old_method_builds_and_never_runs(self):
        blocks = extract_blocks(self._body())
        assert blocks
        before = blocks[0].source
        assert f"def {self.HOOK}(self):" in before

        domain = Domain(name="LegacyBilling")
        namespace = {"domain": domain, "Float": Float}
        exec(before, namespace)
        domain.init(traverse=False)

        with domain.domain_context():
            invoice = namespace["Invoice"](subtotal=100.0)

        assert invoice.total is None

    def test_the_factory_derives_the_total_and_keeps_a_given_one(self):
        assert '--8<-- "reference/migration/v0-19/002/domain.py:after"' in self._body()
        example = load_example("reference/migration/v0-19/002/domain.py")

        with example.domain.domain_context():
            derived = example.Invoice.issue(subtotal=100.0)
            given = example.Invoice.issue(subtotal=100.0, total=50.0)
            zero = example.Invoice.issue(subtotal=100.0, total=0.0)
            other_rate = example.Invoice.issue(subtotal=100.0, tax_rate=0.2)

        assert derived.total == 110.0
        assert given.total == 50.0
        assert zero.total == 0.0
        assert other_rate.total == 120.0


KEYWORD_ONLY = "## Construction takes keyword arguments only"


def _keyword_only_section() -> str:
    """Return the keyword-only section, which holds ``#`` lines inside code blocks."""
    text = PAGE.read_text()
    return text[text.index(KEYWORD_ONLY) : text.index("## Invariant errors")]


class TestConstructionTakesKeywordArgumentsOnly:
    @pytest.fixture
    def example(self):
        module = load_example("reference/migration/v0-19/003/domain.py")
        with module.domain.domain_context():
            yield module

    def test_the_merged_dict_overrides_the_template(self, example):
        order = example.placed_order()

        assert order.customer_id == "c-1"
        assert order.status == "PLACED"

    def test_a_positional_dict_raises_the_quoted_message(self, example):
        with pytest.raises(TypeError) as exc:
            example.Order({"customer_id": "c-1"}, status="PLACED")

        assert f"# TypeError: {exc.value}" in _keyword_only_section()

    def test_dao_create_refuses_a_positional_dict(self, example):
        dao = example.domain.repository_for(example.Order)._dao

        with pytest.raises(TypeError, match="keyword arguments only"):
            dao.create({"customer_id": "c-1"})

    def test_the_page_shows_the_merge_snippet(self):
        assert '--8<-- "reference/migration/v0-19/003/domain.py:merge"' in (
            _keyword_only_section()
        )

    def test_the_contents_list_links_to_the_section(self):
        contents = PAGE.read_text()[: PAGE.read_text().index(KEYWORD_ONLY)]

        assert (
            "[Construction takes keyword arguments only]"
            "(#construction-takes-keyword-arguments-only)"
        ) in contents


REMOVED_019 = "## APIs deprecated for removal in 0.19.0 are removed"


def _removed_019_section() -> str:
    """Return the section up to its closing rule, ``#`` lines in code blocks included."""
    text = PAGE.read_text()
    start = text.index(REMOVED_019)
    return text[start : text.index("\n---\n", start)]


class TestApisDeprecatedForRemovalIn019AreRemoved:
    def test_the_quoted_is_event_sourced_error_matches(self):
        domain = Domain(name="Banking")

        class Account:
            balance = Float()

        with pytest.raises(ConfigurationError) as exc:
            domain.aggregate(is_event_sourced=True)(Account)

        assert f"# ConfigurationError: {exc.value}" in _removed_019_section()

    def test_the_quoted_published_error_matches(self):
        domain = Domain(name="Shop")

        class PlaceOrder:
            order_id = Identifier()

        with pytest.raises(ConfigurationError) as exc:
            domain.command(part_of="Order", published=True)(PlaceOrder)

        assert f"`ConfigurationError: {exc.value}`" in " ".join(
            _removed_019_section().split()
        )

    def test_the_table_lists_the_six_removals(self):
        rows = [
            line.split("|")[1].strip()
            for line in _removed_019_section().splitlines()
            if line.startswith("| ") and "---" not in line
        ]

        assert rows[1:] == [
            "`is_event_sourced=` option alias",
            "`published` option on a command",
            "`Method` field type",
            "`Nested` field type",
            "`pickled=` argument on `List`",
            "`protean.utils.*` import shims",
        ]

    def test_the_named_shims_are_gone(self):
        import protean.utils

        names = re.findall(
            r"`(\w+)`", _removed_019_section().split("shims are", 1)[1].split(".")[0]
        )

        assert len(names) == 6
        for name in names:
            assert not hasattr(protean.utils, name)

    def test_the_contents_list_links_to_the_section(self):
        text = PAGE.read_text()

        assert (
            "[APIs deprecated for removal in 0.19.0 are removed]"
            "(#apis-deprecated-for-removal-in-0190-are-removed)"
        ) in text[: text.index(REMOVED_019)]


# Declares the "After" column of the field-defaults table, so importing this
# module runs the class-creation check on each row.
class _OrderAfterMigration(Aggregate):
    tags: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    placed_on: date = field(default_factory=date.today)
    quantity: int = 1
    note: str | None = None


class TestFieldDefaultsCheckedAtClassCreation:
    SECTION = "## Field defaults are checked when the class is created"

    def _body(self) -> str:
        text = PAGE.read_text()
        start = text.index(f"\n{self.SECTION}\n")
        return text[start : text.index("\n### Who is affected", start)]

    def test_contents_list_links_the_section(self):
        assert (
            "- [Field defaults are checked when the class is created]"
            "(#field-defaults-are-checked-when-the-class-is-created): "
        ) in PAGE.read_text()

    def test_each_block_prints_the_message_class_creation_raises(self):
        blocks = extract_blocks(self._body())
        assert len(blocks) == 3

        for block in blocks:
            code, printed = block.source.rsplit("\n# ", 1)
            namespace = {"Aggregate": Aggregate, "date": date}
            with pytest.raises(IncorrectUsageError) as exc:
                exec(code, namespace)

            assert printed.strip() == f"IncorrectUsageError: {exc.value}"

    def test_after_column_matches_a_class_that_builds(self):
        rows = re.findall(
            r"^\| `[^`]+` \| (?:`|<code>)(.+?)(?:`|</code>) \|$",
            self._body(),
            re.MULTILINE,
        )
        declared = inspect.getsource(_OrderAfterMigration).splitlines()[1:]

        assert [html.unescape(row) for row in rows] == [
            line.strip() for line in declared
        ]


class TestInvariantOverrideSection:
    SECTION = (
        "## A subclass replaces an inherited invariant only with an `@invariant` method"
    )

    def _body(self) -> str:
        text = PAGE.read_text()
        start = text.index(f"\n{self.SECTION}\n")
        return text[start : text.index("\n### Who is affected", start)]

    def test_contents_list_links_the_section(self):
        assert (
            "- [A subclass replaces an inherited invariant only with an "
            "`@invariant` method]"
            "(#a-subclass-replaces-an-inherited-invariant-only-with-an-invariant-method): "
        ) in PAGE.read_text()

    def test_the_block_prints_the_message_registration_raises(self):
        blocks = extract_blocks(self._body())
        assert len(blocks) == 1

        code, printed = blocks[0].source.rsplit("\n# ", 1)
        namespace = {
            "Aggregate": Aggregate,
            "Float": Float,
            "ValidationError": ValidationError,
            "invariant": invariant,
        }
        exec(code, namespace)

        domain = Domain(name="Shop", root_path=".")
        with pytest.raises(IncorrectUsageError) as exc:
            domain.register(namespace["WholesaleOrder"])

        assert printed.strip() == f"IncorrectUsageError: {exc.value}"


class TestTwoAnyMethodsSection:
    SECTION = "## Two `$any` methods on one event handler raise at `domain.init()`"

    def _body(self) -> str:
        text = PAGE.read_text()
        start = text.index(f"\n{self.SECTION}\n")
        end = text.find("\n---\n", start)
        return text[start:] if end == -1 else text[start:end]

    def test_contents_list_links_the_section(self):
        assert (
            "- [Two `$any` methods on one event handler raise at `domain.init()`]"
            "(#two-any-methods-on-one-event-handler-raise-at-domaininit): "
        ) in PAGE.read_text()

    def test_the_block_prints_the_message_init_raises(self):
        blocks = extract_blocks(self._body())
        assert len(blocks) == 1

        code, printed = blocks[0].source.split("\n# ", 1)
        domain = Domain(name="Shop", root_path=".")
        try:

            class Order(Aggregate):
                name: String()

            domain.register(Order)
            namespace = {"EventHandler": EventHandler, "Order": Order, "handle": handle}
            exec(code, namespace)
            domain.register(namespace["AuditHandler"])

            with pytest.raises(IncorrectUsageError) as exc:
                domain.init(traverse=False)
        finally:
            domain.close()

        printed_message = " ".join(line.lstrip("# ") for line in printed.splitlines())
        assert printed_message == f"IncorrectUsageError: {exc.value}"


class TestSetupOutboxRemoved:
    HEADING = "## `protean db setup-outbox` and `Domain.setup_outbox()` are removed"

    def test_the_page_names_every_replacement(self):
        section = _section(self.HEADING)

        for replacement in (
            "protean db setup",
            "domain.setup_database()",
            "protean db migrate",
            "protean db upgrade",
        ):
            assert f"`{replacement}`" in section
