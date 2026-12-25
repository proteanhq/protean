"""The rewrite of identifiers, surrogate keys and time roles, and its findings."""

import json
import os
import subprocess
import sys

import pytest

from tests.support.upgrade_roles import (
    FUNCTION,
    INTEGER,
    ROLES,
    STRING,
    UUID,
    project,
    run,
    upgrade,
)

SCRIPTS = ROLES.parent / "scripts"
NO_LONGER = "FIELD_NO_LONGER_GENERATED"
HOLDS_UUID = "FIELD_HOLDS_UUID"
HOLDS_INT = "FIELD_HOLDS_INT"
CHANGED = "FIELD_GENERATOR_CHANGED"
MAY_HOLD = "FIELD_MAY_HOLD_IDENTITY"
FROM_EVENTS = "FIELD_TIME_FROM_EVENTS"
NOW_FILLED = "FIELD_TIME_NOW_FILLED"


def assert_rewrites(result, expected: dict[str, tuple[str, set[str]]]) -> None:
    """Assert the statement and the exact behaviour codes of each field."""
    assert expected
    assert {name: (result.line(name), result.codes(name)) for name in expected} == (
        expected
    )
    assert all("OLD_FIELD_FUNCTION" in result.findings[name] for name in expected)


def script(name: str, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / name), *(str(arg) for arg in args)],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )


def snapshot(root) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(root.iterdir())}


class TestIdentifiersByKind:
    def test_string_domain(self, tmp_path):
        result = run(tmp_path, "identifiers.py", config=STRING)
        assert_rewrites(
            result,
            {
                "Order.order_id": ("order_id: str = auto(identifier=True)", set()),
                "Line.line_id": ("line_id: str = auto(identifier=True)", set()),
                "PlaceOrder.order_id": (
                    "order_id: str = field(identifier=True)",
                    {NO_LONGER},
                ),
                "OrderPlaced.order_id": (
                    "order_id: str = field(identifier=True)",
                    {NO_LONGER},
                ),
                "Fulfilment.ticket_id": (
                    "ticket_id: str = auto(identifier=True)",
                    set(),
                ),
                "OrderSummary.order_id": (
                    "order_id: str = auto(identifier=True)",
                    set(),
                ),
                "FindOrder.order_id": (
                    "order_id: str = field(identifier=True)",
                    {NO_LONGER},
                ),
                "Order.ref": ("ref: str = auto()", set()),
                "Order.customer_id": ("customer_id: str | None = None", set()),
            },
        )
        for name in ("PlaceOrder.order_id", "OrderPlaced.order_id"):
            assert "no longer generates a value" in result.fix(name, NO_LONGER)
        assert "import uuid" not in result.text

    def test_uuid_domain(self, tmp_path):
        result = run(tmp_path, "identifiers.py", config=UUID)
        assert_rewrites(
            result,
            {
                "Order.order_id": (
                    "order_id: uuid.UUID = auto(identifier=True)",
                    {HOLDS_UUID},
                ),
                "PlaceOrder.order_id": (
                    "order_id: uuid.UUID = field(identifier=True)",
                    {NO_LONGER, HOLDS_UUID},
                ),
                "OrderPlaced.order_id": (
                    "order_id: uuid.UUID = field(identifier=True)",
                    {NO_LONGER, HOLDS_UUID},
                ),
                "Order.ref": ("ref: uuid.UUID = auto()", {HOLDS_UUID}),
                "Order.customer_id": ("customer_id: str | None = None", {MAY_HOLD}),
            },
        )
        assert result.text.startswith("import uuid\n")
        assert "changes from text to `uuid.UUID`" in result.fix(
            "Order.order_id", HOLDS_UUID
        )
        assert "`uuid.UUID`" in result.fix("Order.customer_id", MAY_HOLD)

    def test_integer_domain(self, tmp_path):
        result = run(tmp_path, "identifiers.py", config=INTEGER)
        assert_rewrites(
            result,
            {
                "Order.order_id": (
                    "order_id: int = auto(identifier=True)",
                    {HOLDS_INT},
                ),
                "PlaceOrder.order_id": (
                    "order_id: int = field(identifier=True)",
                    {NO_LONGER, HOLDS_INT},
                ),
                "Order.ref": ("ref: int = auto()", {CHANGED, HOLDS_INT}),
                "Order.customer_id": ("customer_id: str | None = None", {MAY_HOLD}),
            },
        )
        assert "In Protean 0.18, the field held a UUID" in result.fix(
            "Order.ref", CHANGED
        )
        assert "from text to `int`" in result.fix("Order.order_id", HOLDS_INT)
        assert "`int`" in result.fix("Order.customer_id", MAY_HOLD)

    def test_value_object_identifiers_are_left(self, tmp_path):
        result = run(tmp_path, "identifiers.py")
        assert result.left("Money.ref")
        assert "field(default_factory=...)" in result.fix("Money.ref")
        assert result.left("Money.money_id")
        assert "a value object has no identity" in result.fix("Money.money_id")
        assert result.exit_code == 1

    @pytest.mark.parametrize(
        "cls, function, codes",
        [
            ("DecoratedCommand", "field", {NO_LONGER}),
            ("DecoratedEvent", "field", {NO_LONGER}),
            ("DecoratedAggregate", "auto", set()),
            ("OldBaseCommand", "field", {NO_LONGER}),
            ("OldBaseEvent", "field", {NO_LONGER}),
            ("ModuleBase", "field", {NO_LONGER}),
            ("CalledCommand", "field", {NO_LONGER}),
            ("Registered", "auto", set()),
        ],
    )
    def test_each_source_of_the_element_kind(self, tmp_path, cls, function, codes):
        result = run(tmp_path, "kinds.py")
        assert_rewrites(
            result,
            {f"{cls}.key": (f"key: str = {function}(identifier=True)", codes)},
        )

    def test_unknown_kind_leaves_only_identifier_forms(self, tmp_path):
        result = run(tmp_path, "kinds.py")
        for name in ("Unread.key", "UnreadAttribute.key", "UnreadExpression.key"):
            assert result.left(name), name
            assert "does not state the element kind" in result.fix(name)
        assert result.left("Unread.code")
        assert "max_length" in result.fix("Unread.code")
        assert_rewrites(
            result,
            {
                "Unread.ref": ("ref: str = auto()", set()),
                "Unread.seen_at": (
                    'seen_at: datetime.datetime = timestamp(on="create")',
                    set(),
                ),
                "Unread.sku": (
                    "sku: str = field(identifier=True, max_length=20)",
                    set(),
                ),
            },
        )


class TestOwnFunction:
    @pytest.mark.parametrize(
        "config, annotation, code",
        [(INTEGER, "int", HOLDS_INT), (UUID, "uuid.UUID", HOLDS_UUID)],
    )
    def test_function_strategy(self, tmp_path, config, annotation, code):
        result = run(tmp_path, "functions.py", config=FUNCTION + config)
        value = "field(identifier=True, default_factory=next_id)"
        assert_rewrites(
            result,
            {
                "Order.order_id": (f"order_id: {annotation} = {value}", {code}),
                "Invoice.invoice_id": (f"invoice_id: {annotation} = {value}", {code}),
                "Customer.customer_id": (
                    f"customer_id: {annotation} = {value}",
                    {code},
                ),
                "Shipment.shipment_id": (
                    f'shipment_id: {annotation} = field(identifier=True, description="Key", default_factory=next_id)',
                    {code},
                ),
                "PlaceOrder.order_id": (f"order_id: {annotation} = {value}", {code}),
            },
        )
        assert ("import uuid\n" in result.text) is (annotation == "uuid.UUID")

    def test_function_strategy_with_text_leaves_stored_identifiers(self, tmp_path):
        result = run(tmp_path, "functions.py", config=FUNCTION)
        for name in (
            "Order.order_id",
            "Invoice.invoice_id",
            "Customer.customer_id",
            "Shipment.shipment_id",
        ):
            assert result.left(name), name
            assert "max_length" not in result.fix(name)
        value = "field(identifier=True, default_factory=next_id)"
        assert_rewrites(
            result,
            {
                "PlaceOrder.order_id": (f"order_id: str = {value}", set()),
                "Fulfilment.ticket_id": (f"ticket_id: str = {value}", set()),
            },
        )

    def test_a_name_in_text_is_left(self, tmp_path):
        result = run(tmp_path, "functions.py", config=FUNCTION + INTEGER)
        assert result.left("Unnamed.unnamed_id")
        assert "`identity_function` is not a function" in result.fix(
            "Unnamed.unnamed_id"
        )

    @pytest.mark.parametrize("config", [FUNCTION, FUNCTION + INTEGER])
    def test_surrogate_key_with_its_own_function_is_left(self, tmp_path, config):
        result = run(tmp_path, "functions.py", config=config)
        assert result.left("Receipt.number")
        assert "`field(default_factory=...)`" in result.fix("Receipt.number")
        assert "`identity_function`" in result.fix("Receipt.number")

    def test_uuid_strategy_drops_the_function_of_a_surrogate_key(self, tmp_path):
        result = run(tmp_path, "functions.py", config=STRING)
        assert_rewrites(result, {"Receipt.number": ("number: str = auto()", set())})

    def test_uuid_strategy_ignores_the_function(self, tmp_path):
        result = run(tmp_path, "functions.py", config=STRING)
        assert_rewrites(
            result,
            {"Invoice.invoice_id": ("invoice_id: str = auto(identifier=True)", set())},
        )
        assert not any(
            "next_id" in fix for fix in result.findings["Invoice.invoice_id"].values()
        )
        assert result.left("Order.order_id")
        assert "identity_strategy" in result.fix("Order.order_id")
        assert result.left("Customer.customer_id")

    def test_domain_function_with_text(self, tmp_path):
        result = run(tmp_path, "identifiers.py", config=FUNCTION)
        for name in ("Order.order_id", "Line.line_id", "OrderSummary.order_id"):
            assert result.left(name), name
        assert_rewrites(
            result,
            {
                "Fulfilment.ticket_id": (
                    "ticket_id: str = auto(identifier=True)",
                    set(),
                ),
                "PlaceOrder.order_id": (
                    "order_id: str = field(identifier=True)",
                    {NO_LONGER},
                ),
                "Order.ref": ("ref: str = auto()", {CHANGED}),
            },
        )


class TestArguments:
    def test_matching_identity_settings_are_dropped(self, tmp_path):
        result = run(tmp_path, "arguments.py", config=STRING)
        assert_rewrites(
            result,
            {
                "SameType.order_id": ("order_id: str = auto(identifier=True)", set()),
                "NoneType.order_id": ("order_id: str = auto(identifier=True)", set()),
            },
        )

    @pytest.mark.parametrize(
        "name, text",
        [
            ("Order.seq", "field(default_factory=..., unique=True)"),
            ("Order.position", "field(default_factory=..., unique=True)"),
            ("Order.unsure", "cannot settle `identifier`"),
            ("Order.defaulted", "`auto()` takes no default"),
            ("Order.keys", "item type"),
            ("Order.timed", "holds no time"),
            ("Order.listed", "`List` cannot be an identifier"),
            ("OtherType.order_id", "no `identity_type`"),
            ("OtherStrategy.order_id", "no `identity_strategy`"),
            ("UnreadType.order_id", "no `identity_type`"),
            ("Constant.order_id", "no constant default"),
            ("NoDefault.order_id", "no constant default"),
            ("Unsorted.order_id", "no constant default"),
            ("EnumKey.order_id", "cannot resolve this Enum"),
            ("LocalEnumKey.order_id", "takes no Enum `choices`"),
            ("Plain.unique_code", "max_length"),
        ],
    )
    def test_left_unchanged(self, tmp_path, name, text):
        result = run(tmp_path, "arguments.py", config=STRING)
        assert result.left(name)
        assert text in result.fix(name)

    def test_options_the_new_form_keeps(self, tmp_path):
        result = run(tmp_path, "arguments.py", config=STRING)
        assert_rewrites(
            result,
            {
                "Order.plain": ("plain: str = auto()", set()),
                "Order.limited": ("limited: str = auto(max_length=40)", set()),
                "Limited.order_id": (
                    "order_id: str = auto(identifier=True, max_length=20)",
                    set(),
                ),
                "Messages.order_id": (
                    'order_id: str = field(identifier=True, error_messages={"required": "Give an id"})',
                    {NO_LONGER},
                ),
            },
        )

    @pytest.mark.parametrize(
        "name, option",
        [
            ("Limited.order_id", "max_length"),
            ("Order.limited", "max_length"),
        ],
    )
    def test_text_options_on_an_integer_domain(self, tmp_path, name, option):
        result = run(tmp_path, "arguments.py", config=INTEGER)
        assert result.left(name)
        assert f"takes no `{option}`" in result.fix(name)

    def test_choices_on_an_integer_domain(self, tmp_path):
        result = run(tmp_path, "arguments.py", config=INTEGER)
        assert result.left("EnumKey.order_id")
        assert "`choices=` as a list of `int` values" in result.fix("EnumKey.order_id")

    @pytest.mark.parametrize("config, codes", [(STRING, set()), (INTEGER, {MAY_HOLD})])
    def test_plain_identifier_reads_like_a_string(self, tmp_path, config, codes):
        result = run(tmp_path, "arguments.py", config=config)
        assert_rewrites(
            result,
            {
                "Plain.code": ("code: str | None = None", codes),
                "Plain.name": (
                    "name: str | None = None",
                    {"FIELD_LENGTH_LIMIT_DROPPED"},
                ),
                "Plain.short_code": (
                    'short_code: str = field(max_length=9, description="Code")',
                    codes,
                ),
                "Plain.short_name": (
                    'short_name: str = field(max_length=9, description="Code")',
                    set(),
                ),
            },
        )


class TestScalarIdentifiers:
    def test_rewritten(self, tmp_path):
        result = run(tmp_path, "scalars.py", config=UUID)
        assert_rewrites(
            result,
            {
                "Product.sku": (
                    "sku: str = field(identifier=True, max_length=20)",
                    set(),
                ),
                "Page.slug": (
                    "slug: str = field(identifier=True, max_length=40)",
                    set(),
                ),
                "Counter.number": (
                    'number: int = field(identifier=True, description="Number")',
                    set(),
                ),
                "Coupon.code": (
                    "code: str = field(identifier=True, max_length=20, default_factory=make_code)",
                    set(),
                ),
                "FindProduct.sku": ("sku: str = field(identifier=True)", set()),
            },
        )
        assert '"required": "Give a code"' in result.line("Named.code")

    @pytest.mark.parametrize(
        "name, text",
        [
            ("Unbounded.code", "field(identifier=True, max_length=...)"),
            ("Constant.code", "no constant default"),
            ("Unsorted.code", "cannot sort this default"),
        ],
    )
    def test_left_unchanged(self, tmp_path, name, text):
        result = run(tmp_path, "scalars.py")
        assert result.left(name)
        assert text in result.fix(name)


class TestTimeRoles:
    @pytest.mark.parametrize(
        "name, annotation, on, codes",
        [
            ("Order.placed_on", "datetime.date", "create", set()),
            ("Order.placed_at", "datetime.datetime", "create", set()),
            ("Order.updated_at", "datetime.datetime", "save", set()),
            ("Order.defaulted_at", "datetime.datetime", "create", {NOW_FILLED}),
            ("PlaceOrder.sent_at", "datetime.datetime", "create", {NOW_FILLED}),
            ("OrderPlaced.sent_at", "datetime.datetime", "create", {NOW_FILLED}),
            ("OrderPlaced.saved_at", "datetime.datetime", "save", set()),
            ("FindOrder.sent_at", "datetime.datetime", "create", {NOW_FILLED}),
            ("Note.noted_at", "datetime.datetime", "create", {NOW_FILLED}),
            ("Fulfilment.opened_at", "datetime.datetime", "create", {NOW_FILLED}),
            ("Fulfilment.touched_at", "datetime.datetime", "save", {NOW_FILLED}),
            ("CachedView.seen_at", "datetime.datetime", "create", {NOW_FILLED}),
            ("CachedView.changed_at", "datetime.datetime", "save", {NOW_FILLED}),
            ("StoredView.seen_at", "datetime.datetime", "create", set()),
            ("StoredView.changed_at", "datetime.datetime", "save", set()),
            ("UncachedView.seen_at", "datetime.datetime", "create", set()),
        ],
    )
    def test_rewritten_by_option(self, tmp_path, name, annotation, on, codes):
        result = run(tmp_path, "times.py")
        target = name.split(".")[1]
        assert_rewrites(
            result,
            {name: (f'{target}: {annotation} = timestamp(on="{on}")', codes)},
        )

    def test_dropped_default_is_named(self, tmp_path):
        result = run(tmp_path, "times.py")
        assert "drops the default `utc_now`" in result.fix(
            "Order.defaulted_at", NOW_FILLED
        )

    def test_false_options_leave_a_plain_field(self, tmp_path):
        result = run(tmp_path, "times.py")
        assert_rewrites(
            result,
            {"Order.kept_at": ("kept_at: datetime.datetime | None = None", set())},
        )

    @pytest.mark.parametrize(
        "name, text",
        [
            ("Order.both_at", "both `auto_now` and `auto_now_add`"),
            ("Order.unsure_at", "cannot settle `auto_now`"),
            ("Order.named_at", "`required` error message"),
        ],
    )
    def test_left_unchanged(self, tmp_path, name, text):
        result = run(tmp_path, "times.py")
        assert result.left(name)
        assert text in result.fix(name)

    @pytest.mark.parametrize(
        "name, codes",
        [
            ("Account.placed_at", {FROM_EVENTS}),
            ("Order.placed_at", {FROM_EVENTS}),
            ("Ledger.placed_at", set()),
            ("Transfer.updated_at", {FROM_EVENTS}),
            ("Line.updated_at", {FROM_EVENTS}),
            ("Discount.updated_at", {FROM_EVENTS}),
            ("Entry.updated_at", set()),
            ("Loop.updated_at", set()),
            ("Lost.updated_at", set()),
        ],
    )
    def test_event_sourced_in_one_module(self, tmp_path, name, codes):
        result = run(tmp_path, "sourced.py")
        assert result.codes(name) == codes
        assert "datetime.datetime = timestamp(on=" in result.line(name)

    @pytest.mark.parametrize(
        "name, codes",
        [
            ("ByClass", {FROM_EVENTS}),
            ("ByAttribute", {FROM_EVENTS}),
            ("ByPath", {FROM_EVENTS}),
            ("ByPlain", set()),
            ("ByOtherName", set()),
            ("ByMissing", set()),
        ],
    )
    def test_event_sourced_parent_in_another_module(self, tmp_path, name, codes):
        result = run(tmp_path, "sourced_children.py", "sourced.py")
        assert_rewrites(
            result,
            {
                f"{name}.updated_at": (
                    'updated_at: datetime.datetime = timestamp(on="save")',
                    codes,
                )
            },
        )


class TestNames:
    def test_aliased_function_and_imported_uuid(self, tmp_path):
        result = run(tmp_path, "names.py", config=UUID)
        assert_rewrites(
            result,
            {
                "Order.order_id": (
                    "order_id: UUID = auto(identifier=True)",
                    {HOLDS_UUID},
                )
            },
        )
        assert "import uuid" not in result.text
        assert "Auto" not in result.text

    @pytest.mark.parametrize(
        "module, name, function",
        [
            ("names.py", "Taken.auto", "auto"),
            ("names.py", "TakenTime.timestamp", "timestamp"),
            ("module_names.py", "Order.order_id", "auto"),
            ("module_names.py", "Order.placed_at", "timestamp"),
        ],
    )
    def test_bound_name_leaves_the_call(self, tmp_path, module, name, function):
        result = run(tmp_path, module)
        assert result.left(name)
        assert f"already binds `{function}`" in result.fix(name)

    def test_module_that_binds_uuid(self, tmp_path):
        result = run(tmp_path, "module_uuid.py", config=UUID)
        assert result.line("Order.order_id") == (
            "order_id: UUID = auto(identifier=True)"
        )
        assert "from uuid import UUID\n" in result.text


class TestRewrittenCode:
    @pytest.mark.parametrize(
        "config, key", [(STRING, "str"), (INTEGER, "int"), (UUID, "UUID")]
    )
    def test_builds_an_instance(self, tmp_path, config, key):
        root = project(tmp_path, "order.py", "order_domain.py", config=config)
        assert upgrade(root).exit_code == 0
        assert "auto(identifier=True)" in (root / "order.py").read_text()
        built = script("build_order.py", root)
        assert built.returncode == 0, built.stderr
        assert json.loads(built.stdout) == {
            "order_id": key,
            "ref": key,
            "customer_id": "NoneType",
            "placed_at": "datetime",
            "updated_at": "datetime",
        }

    def test_date_role_raises_on_import(self, tmp_path):
        result = run(tmp_path, "date_role.py")
        assert_rewrites(
            result,
            {
                "Order.placed_on": (
                    'placed_on: datetime.date = timestamp(on="create")',
                    set(),
                )
            },
        )
        loaded = script("load_tree.py", result.path.parent, "date_role:Order")
        assert loaded.returncode != 0
        assert "field(default_factory=...)" in loaded.stderr

    def test_save_role_on_an_event_raises_on_import(self, tmp_path):
        result = run(tmp_path, "event_save_role.py")
        assert_rewrites(
            result,
            {
                "OrderPlaced.sent_at": (
                    'sent_at: datetime.datetime = timestamp(on="save")',
                    set(),
                )
            },
        )
        loaded = script(
            "load_tree.py", result.path.parent, "event_save_role:OrderPlaced"
        )
        assert loaded.returncode != 0
        assert 'on="create"' in loaded.stderr

    @pytest.mark.parametrize("config", [STRING, UUID, FUNCTION])
    def test_second_run_changes_nothing(self, tmp_path, config):
        root = project(
            tmp_path,
            *("identifiers.py", "functions.py", "arguments.py", "scalars.py"),
            *("times.py", "sourced.py", "sourced_children.py", "kinds.py", "names.py"),
            config=config,
        )
        before = snapshot(root)
        first = upgrade(root)
        after = snapshot(root)
        assert after != before
        assert "timestamp(on=" in after["times.py"].decode()
        assert "field(identifier=True)" in after["identifiers.py"].decode()
        second = upgrade(root)
        assert snapshot(root) == after
        assert first.exit_code == second.exit_code == 1

        text = upgrade("--check", root)
        entries = json.loads(upgrade("--check", root, "--format", "json").stdout)
        assert "OLD_FIELD_FUNCTION" in {entry["code"] for entry in entries}
        for entry in entries:
            assert entry["remediation"].startswith("Left unchanged: ")
            line = f"{entry['element']}: {entry['code']} {entry['remediation']}"
            assert line in text.stdout.splitlines()
            assert line in second.stdout.splitlines()
        assert snapshot(root) == after
