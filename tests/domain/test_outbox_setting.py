"""``[outbox] enabled`` turns the outbox on, and ``init()`` checks it against the handlers."""

import logging
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Subscriber,
)
from protean._deprecation import RemovedInProtean021Warning
from protean.core.projector import on
from protean.exceptions import ConfigurationError
from protean.fields import auto, field
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

pytestmark = pytest.mark.no_test_domain

CLI_DOMAINS = Path(__file__).parents[1] / "cli" / "domains"
SYNC = {"event_processing": "sync", "command_processing": "sync"}
STREAM = {"default_subscription_type": "stream"}


class Order(Aggregate):
    order_id: str = field(identifier=True, max_length=50)
    total: float = 0.0


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True, max_length=50)


class PlaceOrder(Command, part_of=Order):
    order_id: str = field(identifier=True, max_length=50)


class CancelOrder(Command, part_of=Order):
    order_id: str = field(identifier=True, max_length=50)


class OrderView(Projection):
    order_id: str = auto(identifier=True)


ran: list[str] = []


_open: list[Domain] = []


def close_open_domain() -> None:
    while _open:
        _open.pop().close()


@pytest.fixture(autouse=True)
def forget_runs():
    ran.clear()
    yield
    close_open_domain()


def event_handler(**options) -> type:
    class OrderMailer(EventHandler, part_of=Order, **options):
        @handle(OrderPlaced)
        def on_placed(self, event: OrderPlaced) -> None:
            ran.append(f"event {event.order_id}")

    return OrderMailer


def command_handler(**options) -> type:
    class OrderCommandHandler(CommandHandler, part_of=Order, **options):
        @handle(PlaceOrder)
        def place(self, command: PlaceOrder) -> str:
            ran.append(f"command {command.order_id}")
            return command.order_id

    return OrderCommandHandler


def projector(**options) -> type:
    class OrderViewProjector(
        Projector, projector_for=OrderView, aggregates=[Order], **options
    ):
        @on(OrderPlaced)
        def on_placed(self, event: OrderPlaced) -> None: ...

    return OrderViewProjector


def process_manager(**options) -> type:
    class Fulfilment(ProcessManager, stream_categories=["shop::order"], **options):
        order_id: str | None = None

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event: OrderPlaced) -> None: ...

    return Fulfilment


def build(config: dict, *elements: type) -> Domain:
    """Build a domain with the elements. It closes the last one, which holds their classes."""
    close_open_domain()
    domain = Domain(name="Shop", config=config)
    _open.append(domain)
    for element in (Order, OrderPlaced, PlaceOrder, OrderView, *elements):
        domain.register(element)
    return domain


def outbox(value) -> dict:
    return {"outbox": {"enabled": value}}


def refusal(config: dict, *elements: type) -> str:
    """Return the error that ``init()`` raises."""
    with pytest.raises(ConfigurationError) as error:
        build(config, *elements).init(traverse=False)
    return str(error.value)


HANDLERS = [
    pytest.param(event_handler, "event_processing", id="event-handler"),
    pytest.param(command_handler, "command_processing", id="command-handler"),
    pytest.param(projector, "event_processing", id="projector"),
    pytest.param(process_manager, "event_processing", id="process-manager"),
]


class TestStreamHandler:
    @pytest.mark.parametrize(("make", "key"), HANDLERS)
    @pytest.mark.parametrize("mode", ["sync", "async"])
    def test_an_outbox_that_is_on_is_accepted(self, make, key, mode):
        handler = make(subscription_type="stream")
        domain = build({key: mode} | outbox(True), handler)

        domain.init(traverse=False)

        assert domain.has_outbox is True

    @pytest.mark.parametrize(("make", "key"), HANDLERS)
    def test_an_outbox_that_is_off_is_accepted_under_sync(self, make, key):
        domain = build({key: "sync"} | outbox(False), make(subscription_type="stream"))

        domain.init(traverse=False)

        assert domain.has_outbox is False

    @pytest.mark.parametrize(("make", "key"), HANDLERS)
    def test_an_outbox_that_is_off_is_refused_under_async(self, make, key):
        handler = make(subscription_type="stream")

        message = refusal(SYNC | {key: "async"} | outbox(False), handler)

        assert message.startswith(
            "These handlers use a stream subscription, and `[outbox] enabled` is "
            f"`false`: `{handler.__name__}` (the handler's `subscription_type`)."
        )
        assert f"also needs `{key} = \"sync\"` (now `'async'`)." in message
        assert "It costs outbox tables, one row per event" in message
        assert f'set `subscription_type = "event_store"` on `{handler.__name__}`.' in (
            message
        )

    @pytest.mark.parametrize(("make", "key"), HANDLERS)
    @pytest.mark.parametrize("mode", ["sync", "async"])
    def test_an_unset_outbox_is_refused(self, make, key, mode):
        handler = make(subscription_type="stream")

        message = refusal({key: mode}, handler)

        assert message.startswith(
            "These handlers use a stream subscription, and `[outbox] enabled` is "
            f"not set: `{handler.__name__}` (the handler's `subscription_type`)."
        )

    def test_a_sync_domain_is_offered_both_values(self):
        message = refusal(SYNC, event_handler(subscription_type="stream"))

        assert "Set one of these values. `[outbox] enabled = false` keeps" in message
        assert "`[outbox] enabled = true` turns the outbox on." in message
        assert "a second time for the same event" in message

    def test_a_sync_command_handler_gets_no_warning_of_a_second_run(self):
        message = refusal(SYNC, command_handler(subscription_type="stream"))

        assert "Set one of these values." in message
        assert "second time" not in message

    def test_every_offending_handler_is_named(self):
        config = {"event_processing": "async", "command_processing": "async"}

        message = refusal(
            config,
            event_handler(subscription_type="stream"),
            command_handler(subscription_profile="fast"),
        )

        assert (
            "`OrderMailer` (the handler's `subscription_type`); `OrderCommandHandler` "
            "(the `fast` profile, set by the handler's `subscription_profile`)."
        ) in message
        assert (
            """`command_processing = "sync"` (now `'async'`) and """
            """`event_processing = "sync"` (now `'async'`)."""
        ) in message

    def test_a_handler_of_a_second_command_category_is_checked(self):
        class Invoice(Aggregate):
            invoice_id: str = field(identifier=True, max_length=50)

        class SendInvoice(Command, part_of=Invoice):
            invoice_id: str = field(identifier=True, max_length=50)

        class InvoiceSender(
            CommandHandler, part_of=Invoice, subscription_type="stream"
        ):
            @handle(SendInvoice)
            def send(self, command: SendInvoice) -> None: ...

        message = refusal({}, command_handler(), Invoice, SendInvoice, InvoiceSender)

        assert "`InvoiceSender`" in message
        assert "`OrderCommandHandler`" not in message

    @pytest.mark.parametrize(
        ("options", "place"),
        [
            ({"subscription_type": "stream"}, "on `OrderMailer`"),
            ({"subscription_profile": "fast"}, "on `OrderMailer`"),
            (
                {"subscription_config": {"subscription_type": "stream"}},
                "in the `subscription_config` of `OrderMailer`",
            ),
            (
                {
                    "subscription_profile": "fast",
                    "subscription_config": {"subscription_type": None},
                },
                "in the `subscription_config` of `OrderMailer`",
            ),
        ],
    )
    def test_the_event_store_fix_works_where_the_error_says(self, options, place):
        message = refusal({}, event_handler(**options))
        assert f'set `subscription_type = "event_store"` {place}.' in message

        if "subscription_config" in place:
            fixed = options | {
                "subscription_config": {"subscription_type": "event_store"}
            }
        else:
            fixed = options | {"subscription_type": "event_store"}
        domain = build({}, event_handler(**fixed))
        domain.init(traverse=False)

        assert domain.has_outbox is False

    def test_a_command_mode_that_runs_in_process_counts_as_synchronous(self):
        config = {"command_processing": "SYNC"} | outbox(False)
        domain = build(config, command_handler(subscription_type="stream"))
        domain.init(traverse=False)

        with domain.domain_context():
            assert domain.process(PlaceOrder(order_id="1")) == "1"

    def test_the_error_shows_a_mode_that_is_misspelled(self):
        message = refusal(
            {"event_processing": "SYNC"} | outbox(False),
            event_handler(subscription_type="stream"),
        )

        assert """`event_processing = "sync"` (now `'SYNC'`)""" in message

    def test_only_the_asynchronous_side_of_a_mixed_domain_is_refused(self):
        config = {"event_processing": "sync", "command_processing": "async"}
        elements = [
            event_handler(subscription_type="stream"),
            command_handler(subscription_type="stream"),
        ]

        message = refusal(config | outbox(False), *elements)

        assert "`OrderCommandHandler`" in message
        assert "`OrderMailer`" not in message
        assert 'also needs `command_processing = "sync"` (now' in message
        assert '`event_processing = "sync"` (now' not in message

    def test_the_error_names_the_profile_that_chose_stream(self):
        message = refusal({}, event_handler(subscription_profile="production"))

        assert (
            "`OrderMailer` (the `production` profile, set by the handler's "
            "`subscription_profile`)"
        ) in message

    def test_the_error_names_the_server_section_that_chose_stream(self):
        section = {
            "server": {
                "subscriptions": {"OrderMailer": {"subscription_type": "stream"}}
            }
        }

        assert (
            "`OrderMailer` (`subscription_type` in `[server.subscriptions.OrderMailer]`)"
        ) in refusal(section, event_handler())

    def test_command_handlers_of_one_category_share_the_first_ones_settings(self):
        class Canceller(CommandHandler, part_of=Order, subscription_type="stream"):
            @handle(CancelOrder)
            def cancel(self, command: CancelOrder) -> None: ...

        first = command_handler()
        domain = build({}, CancelOrder, first, Canceller)
        domain.init(traverse=False)
        assert domain.has_outbox is False

        assert "`Canceller`" in refusal({}, CancelOrder, Canceller, command_handler())

    def test_a_partitioned_process_manager_reads_streams_whatever_its_type(self):
        config = {"brokers": {"default": {"provider": "redis", "URI": "redis://x/0"}}}

        message = refusal(config, process_manager(sequential_by=True))

        assert "`Fulfilment` (the handler's `sequential_by`)" in message
        assert "To read the event store instead" not in message

    def test_a_broker_that_cannot_partition_leaves_the_type_to_the_handler(self):
        config = {
            "brokers": {
                "default": {"provider": "redis_pubsub", "URI": "redis://x/0"},
                "streams": {"provider": "redis", "URI": "redis://x/1"},
            },
            "outbox": {"broker": "streams"},
        }
        domain = build(config, process_manager(sequential_by=True))
        domain.init(traverse=False)
        assert domain.has_outbox is False

        config["outbox"]["enabled"] = True
        assert "nothing reads what it publishes" in refusal(
            config, process_manager(sequential_by=True)
        )

    def test_a_partitioned_process_manager_is_a_reader(self):
        config = {"brokers": {"default": {"provider": "redis", "URI": "redis://x/0"}}}
        domain = build(config | outbox(True), process_manager(sequential_by=True))
        assert domain.check(traverse=False)["errors"] == []

        domain.init(traverse=False)

        assert domain.has_outbox is True

    def test_the_inline_broker_ignores_sequential_by(self):
        domain = build({}, process_manager(sequential_by=True))

        domain.init(traverse=False)

        assert domain.has_outbox is False

    def test_an_event_store_handler_needs_no_outbox(self):
        domain = build({}, event_handler(), command_handler(), projector())

        domain.init(traverse=False)

        assert domain.has_outbox is False

    def test_a_subscriber_is_not_checked(self):
        class Partner(Subscriber, broker="default", stream="partner"):
            def __call__(self, payload: dict) -> None: ...

        domain = build({}, Partner)

        domain.init(traverse=False)

        assert domain.has_outbox is False

    def test_an_unknown_profile_is_refused(self):
        message = refusal({}, event_handler(subscription_profile="nope"))

        assert message.startswith("Unknown subscription profile 'nope'")

    def test_an_unknown_profile_of_a_partitioned_process_manager_is_refused(self):
        config = {"brokers": {"default": {"provider": "redis", "URI": "redis://x/0"}}}

        message = refusal(
            config | outbox(True),
            process_manager(sequential_by=True, subscription_profile="nope"),
        )

        assert message.startswith("Unknown subscription profile 'nope'")

    def test_an_unknown_profile_of_a_second_command_handler_is_refused(self):
        class Canceller(CommandHandler, part_of=Order, subscription_profile="nope"):
            @handle(CancelOrder)
            def cancel(self, command: CancelOrder) -> None: ...

        message = refusal({}, CancelOrder, command_handler(), Canceller)

        assert message.startswith("Unknown subscription profile 'nope'")

    def test_a_custom_profile_with_an_unknown_field_is_refused(self):
        profiles = {"mine": {"inherits": "production", "bogus": 1}}

        message = refusal({"server": {"profiles": profiles}}, event_handler())

        assert "'mine' has unknown field(s): bogus" in message

    def test_init_logs_no_event_store_warning_in_production(self, monkeypatch, caplog):
        monkeypatch.setenv("PROTEAN_ENV", "production")
        domain = build({}, event_handler())

        with caplog.at_level(logging.DEBUG):
            domain.init(traverse=False)

        assert "EventStoreSubscription is being used" not in caplog.text


class TestSyncRunsWithoutAnOutbox:
    def test_stream_handlers_run_in_the_calling_process(self):
        domain = build(
            SYNC | outbox(False),
            event_handler(subscription_type="stream"),
            command_handler(subscription_type="stream"),
        )
        domain.init(traverse=False)

        with domain.domain_context():
            assert domain.process(PlaceOrder(order_id="1")) == "1"
            order = Order(order_id="2")
            order.raise_(OrderPlaced(order_id="2"))
            current_domain.repository_for(Order).add(order)

        assert ran == ["command 1", "event 2"]


class TestOutboxWithNoReader:
    def test_it_is_refused(self):
        message = refusal(outbox(True), event_handler())

        assert message.startswith(
            "`[outbox] enabled = true` turns the outbox on, and nothing reads what "
            "it publishes:"
        )
        assert "It costs outbox tables" in message
        assert "With the outbox off, stream handlers run only under" in message

    @pytest.mark.parametrize("names", ["partner", [""], ["missing"], []])
    def test_external_brokers_that_name_no_configured_broker_do_not_read(self, names):
        config = {
            "outbox": {"enabled": True, "external_brokers": names},
            "brokers": {
                "default": {"provider": "inline"},
                "partner": {"provider": "inline"},
            },
        }

        assert "lists no broker configured under `[brokers]`" in refusal(config)

    def test_a_subscriber_is_not_a_reader(self):
        class Partner(Subscriber, broker="default", stream="partner"):
            def __call__(self, payload: dict) -> None: ...

        assert "nothing reads what it publishes" in refusal(outbox(True), Partner)

    def test_the_deprecated_setting_is_named(self):
        assert refusal({"enable_outbox": True}).startswith(
            "`enable_outbox = true` turns the outbox on"
        )

    @pytest.mark.parametrize(
        "config",
        [
            pytest.param(outbox(True) | {"server": STREAM}, id="stream-default"),
            pytest.param(
                {
                    "outbox": {"enabled": True, "external_brokers": ["partner"]},
                    "brokers": {
                        "default": {"provider": "inline"},
                        "partner": {"provider": "inline"},
                    },
                },
                id="external-broker",
            ),
        ],
    )
    def test_a_reader_is_accepted(self, config):
        domain = build(config)

        domain.init(traverse=False)

        assert domain.has_outbox is True


class TestPublishedEventsWithTheOutboxOff:
    @pytest.fixture
    def published(self) -> type:
        class OrderShipped(Event, part_of=Order, published=True):
            order_id: str = field(identifier=True, max_length=50)

        return OrderShipped

    @staticmethod
    def config(setting: dict) -> dict:
        brokers = {
            "default": {"provider": "inline"},
            "partner": {"provider": "inline"},
        }
        return {
            "brokers": brokers,
            "outbox": {"external_brokers": ["partner"]} | setting,
        }

    def test_init_and_check_report_it(self, published):
        domain = build(self.config({"enabled": False}), published)
        domain.init(traverse=False)

        [warning] = [
            item
            for item in domain._validator.warnings
            if item["code"] == "PUBLISHED_NO_EXTERNAL_BROKER"
        ]
        [diagnostic] = [
            item
            for item in domain.check(traverse=False)["diagnostics"]
            if item["code"] == "PUBLISHED_NO_EXTERNAL_BROKER"
        ]

        assert "`[outbox] enabled` is false" in warning["message"]
        assert diagnostic["message"] == warning["message"]

    def test_an_outbox_that_is_on_reports_nothing(self, published):
        domain = build(self.config({"enabled": True}), published)
        domain.init(traverse=False)

        codes = [item["code"] for item in domain._validator.warnings]
        assert "PUBLISHED_NO_EXTERNAL_BROKER" not in codes


class TestPrecedence:
    @pytest.mark.parametrize(
        ("config", "expected"),
        [
            ({}, False),
            ({"enable_outbox": True}, True),
            ({"enable_outbox": "true"}, True),
            ({"enable_outbox": 1}, True),
            ({"enable_outbox": "false"}, False),
            ({"enable_outbox": None}, False),
            ({"server": STREAM}, True),
            ({"enable_outbox": True, "server": STREAM} | outbox(False), False),
            ({"enable_outbox": False} | outbox(True), True),
        ],
    )
    def test_enabled_wins_over_the_deprecated_settings(self, config, expected):
        assert Domain(name="Shop", config=config).has_outbox is expected

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("true", True), ("On", True), ("1", True), ("no", False), ("", False)],
    )
    def test_a_string_spelling_is_read(self, value, expected):
        assert Domain(name="Shop", config=outbox(value)).has_outbox is expected

    @pytest.mark.parametrize("value", ["maybe", 3, ["true"]])
    def test_any_other_value_is_refused(self, value):
        domain = Domain(name="Shop", config=outbox(value))

        with pytest.raises(ConfigurationError, match="outbox.enabled"):
            domain.init(traverse=False)

    def test_an_enable_outbox_that_spells_no_boolean_is_refused(self):
        domain = Domain(name="Shop", config={"enable_outbox": "maybe"})

        with pytest.raises(ConfigurationError, match="enable_outbox must be a boolean"):
            domain.init(traverse=False)

    def test_an_outbox_that_is_not_a_table_is_refused(self):
        domain = Domain(name="Shop")
        domain.config["outbox"] = True

        with pytest.raises(ConfigurationError, match=r"\[outbox\] must be a table"):
            domain.init(traverse=False)


def removal_warnings(config: dict) -> list[warnings.WarningMessage]:
    """Return the removal warnings that ``init()`` emits."""
    domain = build(config, event_handler(subscription_type="stream"))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        domain.init(traverse=False)
    return [
        item for item in caught if issubclass(item.category, RemovedInProtean021Warning)
    ]


def deprecations(config: dict) -> list[str]:
    return [str(item.message) for item in removal_warnings(config)]


class TestDeprecatedSwitches:
    def test_enable_outbox_warns_once(self):
        [message] = deprecations({"enable_outbox": True})

        assert message.startswith("`enable_outbox = true`")
        assert "0.21.0" in message
        assert "`[outbox] enabled = true`" in message

    def test_a_stream_default_warns_once(self):
        [message] = deprecations({"server": STREAM})

        assert '`server.default_subscription_type = "stream"`' in message
        assert "0.21.0" in message
        assert "`[outbox] enabled = true`" in message

    def test_both_settings_give_one_warning_each(self):
        messages = deprecations({"enable_outbox": True, "server": STREAM})

        assert len(messages) == 2
        assert messages[0] != messages[1]

    def test_the_warning_points_at_the_caller_of_init(self):
        [warning] = removal_warnings({"enable_outbox": True})

        assert warning.filename == __file__

    @pytest.mark.parametrize(
        "config",
        [{"enable_outbox": True}, {"server": STREAM}],
        ids=["enable-outbox", "stream-default"],
    )
    def test_an_event_still_gets_its_outbox_row(self, config):
        domain = build(config, event_handler(subscription_type="stream"))
        with pytest.warns(RemovedInProtean021Warning):
            domain.init(traverse=False)

        with domain.domain_context():
            order = Order(order_id="1")
            order.raise_(OrderPlaced(order_id="1"))
            current_domain.repository_for(Order).add(order)
            rows = domain._get_outbox_repo("default").find_unprocessed()

        assert [row.stream_name for row in rows] == ["shop::order-1"]

    @pytest.mark.parametrize("value", [True, False])
    def test_a_stated_setting_silences_both(self, value):
        config = SYNC | {"enable_outbox": True, "server": STREAM} | outbox(value)

        assert deprecations(config) == []


class TestEntryPoints:
    def test_domain_toml(self, tmp_path):
        (tmp_path / "domain.toml").write_text("[outbox]\nenabled = true\n")

        assert Domain(name="Shop", root_path=str(tmp_path)).has_outbox is True

    def test_check_reports_a_stream_handler_without_an_outbox(self):
        domain = build({}, event_handler(subscription_type="stream"))

        errors = [item["message"] for item in domain.check(traverse=False)["errors"]]

        assert [e for e in errors if "`[outbox] enabled` is not set" in e]

    def test_check_passes_when_the_outbox_is_on(self):
        domain = build(outbox(True), event_handler(subscription_type="stream"))

        assert domain.check(traverse=False)["errors"] == []

    @pytest.mark.parametrize(
        ("setting", "exit_code", "text"),
        [
            ("", 1, "`[outbox] enabled` is not set"),
            ("[outbox]\nenabled = true\n", 0, None),
        ],
        ids=["unset", "on"],
    )
    def test_the_server_command(self, tmp_path, setting, exit_code, text):
        shutil.copyfile(CLI_DOMAINS / "stream_handler.py", tmp_path / "desk.py")
        (tmp_path / "domain.toml").write_text(setting)

        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "protean",
                "server",
                "--domain",
                str(tmp_path / "desk.py"),
                "--test-mode",
            ],
            capture_output=True,
            text=True,
            cwd=tmp_path,
            timeout=60,
            check=False,
        )

        output = " ".join((result.stdout + result.stderr).split())
        assert result.returncode == exit_code, output
        assert text is None or text in output
