import logging
import socket
import time
import warnings
from unittest import mock

import pytest

from protean import Aggregate
from protean.domain import Domain
from protean.domain.context import _domain_ctx_stack
from protean.fields import field
from protean.integrations.pytest import DomainFixture
from protean.integrations.pytest.testbed import _describe_broker, _display_uri
from tests.shared import REDIS_URI

# Nothing listens on port 1, so a connection there is refused at once.
CLOSED_PORT_URI = "redis://127.0.0.1:1/0"


@pytest.fixture
def domain(tmp_path):
    return Domain(name="testbed_domain", root_path=str(tmp_path))


class TestSetup:
    def test_calls_domain_init(self, domain):
        bed = DomainFixture(domain)

        with mock.patch.object(domain, "init") as mock_init:
            domain.databases = {}
            bed.setup()
            mock_init.assert_called_once()

    def test_creates_database_artifacts(self, domain):
        bed = DomainFixture(domain)
        mock_provider = mock.MagicMock()

        with mock.patch.object(domain, "init"):
            domain.databases = {"default": mock_provider}
            bed.setup()
            mock_provider._create_schema.assert_called_once()


class TestTeardown:
    def test_drops_database_artifacts(self, domain):
        bed = DomainFixture(domain)
        mock_provider = mock.MagicMock()
        domain.databases = {"default": mock_provider}

        bed.teardown()
        mock_provider._drop_schema.assert_called_once()

    def test_releases_the_folder_for_a_new_domain(self, tmp_path):
        first = DomainFixture(Domain(name="First", root_path=str(tmp_path)))
        first.setup()
        first.teardown()
        second = Domain(name="Second", root_path=str(tmp_path))

        try:
            second.init()
        finally:
            second.close()


class TestDomainContext:
    def test_yields_domain(self, domain):
        bed = DomainFixture(domain)

        mock_provider = mock.MagicMock()
        mock_broker = mock.MagicMock()
        mock_event_store = mock.MagicMock()
        domain.databases = {"default": mock_provider}
        domain.brokers = {"default": mock_broker}
        domain.event_store = mock_event_store

        with bed.domain_context() as ctx_domain:
            assert ctx_domain is domain

    def test_resets_providers(self, domain):
        bed = DomainFixture(domain)

        mock_provider = mock.MagicMock()
        mock_broker = mock.MagicMock()
        mock_event_store = mock.MagicMock()
        domain.databases = {"default": mock_provider}
        domain.brokers = {"default": mock_broker}
        domain.event_store = mock_event_store

        with bed.domain_context():
            pass

        mock_provider.clear.assert_called_once()

    def test_resets_brokers(self, domain):
        bed = DomainFixture(domain)

        mock_provider = mock.MagicMock()
        mock_broker = mock.MagicMock()
        mock_event_store = mock.MagicMock()
        domain.databases = {"default": mock_provider}
        domain.brokers = {"default": mock_broker}
        domain.event_store = mock_event_store

        with bed.domain_context():
            pass

        mock_broker.clear.assert_called_once()

    def test_resets_event_store(self, domain):
        bed = DomainFixture(domain)

        mock_provider = mock.MagicMock()
        mock_broker = mock.MagicMock()
        mock_event_store = mock.MagicMock()
        domain.databases = {"default": mock_provider}
        domain.brokers = {"default": mock_broker}
        domain.event_store = mock_event_store

        with bed.domain_context():
            pass

        mock_event_store.clear.assert_called_once()

    def test_cleanup_on_exception(self, domain):
        bed = DomainFixture(domain)

        mock_provider = mock.MagicMock()
        mock_broker = mock.MagicMock()
        mock_event_store = mock.MagicMock()
        domain.databases = {"default": mock_provider}
        domain.brokers = {"default": mock_broker}
        domain.event_store = mock_event_store

        with pytest.raises(RuntimeError), bed.domain_context():
            raise RuntimeError("test failure")

        mock_provider.clear.assert_called_once()
        mock_broker.clear.assert_called_once()
        mock_event_store.clear.assert_called_once()

    def test_activates_domain_context(self, domain):
        bed = DomainFixture(domain)

        mock_provider = mock.MagicMock()
        mock_broker = mock.MagicMock()
        mock_event_store = mock.MagicMock()
        domain.databases = {"default": mock_provider}
        domain.brokers = {"default": mock_broker}
        domain.event_store = mock_event_store

        from protean.utils.globals import current_domain

        with bed.domain_context():
            assert current_domain.name == "testbed_domain"


def _mock_stores(domain):
    domain.databases = {"default": mock.MagicMock()}
    domain.brokers = {"default": mock.MagicMock()}
    domain.event_store = mock.MagicMock()
    return (
        domain.databases["default"],
        domain.brokers["default"],
        domain.event_store,
    )


def _restore_ctx_stack(top):
    while _domain_ctx_stack.top is not None and _domain_ctx_stack.top is not top:
        _domain_ctx_stack.pop()
    assert _domain_ctx_stack.top is top


class _ItemA(Aggregate):
    name: str | None = field(max_length=50, default=None)


class _ItemB(Aggregate):
    name: str | None = field(max_length=50, default=None)


def _memory_domain(name, aggregate_cls):
    domain = Domain(name=name)
    domain.config["databases"]["default"] = {"provider": "memory"}
    domain.register(aggregate_cls)
    domain.init(traverse=False)
    return domain


def _count(domain, aggregate_cls):
    with domain.domain_context():
        return domain.repository_for(aggregate_cls)._dao.query.all().total


class TestDomainContextIsolation:
    def test_leaked_context_resets_only_the_fixture_domain(self):
        domain_a = Domain(name="domain_a")
        domain_b = Domain(name="domain_b")
        provider_a, broker_a, store_a = _mock_stores(domain_a)
        provider_b, broker_b, store_b = _mock_stores(domain_b)
        bed_a = DomainFixture(domain_a)

        top_before = _domain_ctx_stack.top
        try:
            with (
                pytest.raises(AssertionError, match="Popped wrong domain context"),
                bed_a.domain_context(),
            ):
                # Domain B's context stays pushed when the block ends.
                domain_b.domain_context().push()

            # The fixture pops the leaked context and its own context.
            assert _domain_ctx_stack.top is top_before
        finally:
            _restore_ctx_stack(top_before)

        provider_a.clear.assert_called_once()
        broker_a.clear.assert_called_once()
        store_a.clear.assert_called_once()
        provider_b.clear.assert_not_called()
        broker_b.clear.assert_not_called()
        store_b.clear.assert_not_called()

    @pytest.mark.no_test_domain
    def test_leaked_context_keeps_the_other_domain_data(self):
        domain_a = _memory_domain("domain_a", _ItemA)
        domain_b = _memory_domain("domain_b", _ItemB)
        try:
            bed_a = DomainFixture(domain_a)

            with domain_b.domain_context():
                domain_b.repository_for(_ItemB).add(_ItemB(name="b"))

            top_before = _domain_ctx_stack.top
            try:
                with (
                    pytest.raises(AssertionError, match="Popped wrong domain context"),
                    bed_a.domain_context(),
                ):
                    domain_a.repository_for(_ItemA).add(_ItemA(name="a"))
                    assert _count(domain_a, _ItemA) == 1

                    domain_b.domain_context().push()
            finally:
                _restore_ctx_stack(top_before)

            assert _count(domain_a, _ItemA) == 0
            assert _count(domain_b, _ItemB) == 1
        finally:
            domain_a.close()
            domain_b.close()

    def test_leaked_context_leaves_stack_below_untouched(self, domain):
        _mock_stores(domain)
        bed = DomainFixture(domain)
        outer = Domain(name="outer").domain_context()
        outer.push()

        try:
            with pytest.raises(AssertionError, match="Popped wrong domain context"):
                with bed.domain_context():
                    Domain(name="leaked").domain_context().push()
                    Domain(name="leaked_too").domain_context().push()

            assert _domain_ctx_stack.top is outer
        finally:
            outer.pop()

    def test_stack_is_unchanged_when_the_fixture_context_is_already_gone(self, domain):
        _mock_stores(domain)
        bed = DomainFixture(domain)
        top_before = _domain_ctx_stack.top

        try:
            with pytest.raises(AssertionError, match="Popped wrong domain context"):
                with bed.domain_context():
                    _domain_ctx_stack.pop()
                    first = Domain(name="first").domain_context()
                    first.push()
                    Domain(name="second").domain_context().push()

            # The fixture pops only the top context, so ``first`` stays.
            assert _domain_ctx_stack.top is first
        finally:
            _restore_ctx_stack(top_before)

    def test_context_is_popped_when_a_reset_raises(self, domain):
        provider, _broker, _store = _mock_stores(domain)
        provider.clear.side_effect = RuntimeError("reset failed")
        bed = DomainFixture(domain)
        teardown = mock.Mock()
        domain.teardown_domain_context(teardown)

        top_before = _domain_ctx_stack.top
        try:
            with pytest.raises(RuntimeError, match="reset failed"):
                with bed.domain_context():
                    pass

            assert _domain_ctx_stack.top is top_before
            teardown.assert_called_once()
        finally:
            _restore_ctx_stack(top_before)


class TestSetupDelegatesToPublicAPI:
    def test_setup_calls_setup_database(self, domain):
        bed = DomainFixture(domain)

        with mock.patch.object(domain, "init"):
            with mock.patch.object(domain, "setup_database") as mock_setup:
                domain.domain_context = mock.MagicMock()
                domain.domain_context.return_value.__enter__ = mock.MagicMock()
                domain.domain_context.return_value.__exit__ = mock.MagicMock(
                    return_value=False
                )

                bed.setup()
                mock_setup.assert_called_once()

    def test_teardown_calls_drop_database(self, domain):
        bed = DomainFixture(domain)

        with mock.patch.object(domain, "drop_database") as mock_drop:
            domain.domain_context = mock.MagicMock()
            domain.domain_context.return_value.__enter__ = mock.MagicMock()
            domain.domain_context.return_value.__exit__ = mock.MagicMock(
                return_value=False
            )

            bed.teardown()
            mock_drop.assert_called_once()


def _setup_and_record(domain: Domain) -> list[warnings.WarningMessage]:
    bed = DomainFixture(domain)
    with warnings.catch_warnings(record=True) as record:
        warnings.simplefilter("always")
        bed.setup()

    return [w for w in record if issubclass(w.category, UserWarning)]


class TestSetupBrokerReachability:
    def test_unreachable_redis_broker_warns(self, domain):
        pytest.importorskip("redis")
        domain.config["brokers"]["external"] = {
            "provider": "redis",
            "URI": CLOSED_PORT_URI,
        }

        record = _setup_and_record(domain)

        assert len(record) == 1
        message = str(record[0].message)
        assert "Broker 'external'" in message
        assert "redis://127.0.0.1:1/0" in message
        assert "did not answer a ping" in message
        assert record[0].filename == __file__

    def test_unreachable_redis_pubsub_broker_warns(self, domain):
        pytest.importorskip("redis")
        domain.config["brokers"]["notifications"] = {
            "provider": "redis_pubsub",
            "URI": CLOSED_PORT_URI,
        }

        record = _setup_and_record(domain)

        assert len(record) == 1
        message = str(record[0].message)
        assert "Broker 'notifications'" in message
        assert "redis://127.0.0.1:1/0" in message

    def test_password_is_redacted_in_warning(self, domain):
        pytest.importorskip("redis")
        domain.config["brokers"]["external"] = {
            "provider": "redis",
            "URI": "redis://:secret@127.0.0.1:1/0",
        }

        record = _setup_and_record(domain)

        assert len(record) == 1
        message = str(record[0].message)
        assert "secret" not in message
        assert "redis://:***@127.0.0.1:1/0" in message

    def test_each_unreachable_broker_warns(self, domain):
        pytest.importorskip("redis")
        domain.config["brokers"]["first"] = {
            "provider": "redis",
            "URI": CLOSED_PORT_URI,
        }
        domain.config["brokers"]["second"] = {
            "provider": "redis_pubsub",
            "URI": "redis://127.0.0.1:1/1",
        }

        record = _setup_and_record(domain)

        messages = sorted(str(w.message) for w in record)
        assert len(messages) == 2
        assert "Broker 'first'" in messages[0]
        assert "Broker 'second'" in messages[1]

    def test_reachable_inline_broker_does_not_warn(self, domain):
        assert _setup_and_record(domain) == []

    def test_fatal_warning_raises_before_schema_is_created(self, domain):
        pytest.importorskip("redis")
        domain.config["brokers"]["external"] = {
            "provider": "redis",
            "URI": CLOSED_PORT_URI,
        }
        bed = DomainFixture(domain)
        top_before = _domain_ctx_stack.top

        with (
            mock.patch.object(domain, "setup_database") as mock_setup,
            warnings.catch_warnings(),
        ):
            warnings.simplefilter("error", UserWarning)
            with pytest.raises(UserWarning, match="Broker 'external'"):
                bed.setup()

        mock_setup.assert_not_called()
        assert _domain_ctx_stack.top is top_before

    @pytest.mark.redis
    def test_reachable_redis_broker_does_not_warn(self, domain):
        domain.config["brokers"]["external"] = {
            "provider": "redis",
            "URI": f"{REDIS_URI}/0",
        }

        assert _setup_and_record(domain) == []


@pytest.fixture
def silent_redis_uri():
    """Yield a Redis URI for a listener that accepts connections and never replies."""
    # The kernel completes the TCP handshake from the listen backlog, so a
    # client connects and then waits for a reply that never comes.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(8)
        port = listener.getsockname()[1]
        yield f"redis://127.0.0.1:{port}/0"
    finally:
        listener.close()


class TestRedisTimeoutBounds:
    # The ids avoid "redis", a keyword that marks a test as needing the Redis service.
    @pytest.mark.parametrize(
        "provider", ["redis", "redis_pubsub"], ids=["streams", "pubsub"]
    )
    def test_connections_have_finite_default_timeouts(self, domain, provider):
        pytest.importorskip("redis")
        domain.config["brokers"]["external"] = {
            "provider": provider,
            "URI": CLOSED_PORT_URI,
        }
        domain.init()
        try:
            client = domain.brokers["external"].get_connection()
            # make_connection() builds the connection object without opening a socket.
            connection = client.connection_pool.make_connection()

            assert connection.socket_timeout == 5
            assert connection.socket_connect_timeout == 5
        finally:
            domain.close()

    def test_silent_endpoint_does_not_block_setup_or_reset(
        self, domain, silent_redis_uri, caplog
    ):
        pytest.importorskip("redis")
        domain.config["brokers"]["external"] = {
            "provider": "redis",
            "URI": silent_redis_uri,
            "socket_timeout": 0.2,
            "socket_connect_timeout": 0.2,
        }
        bed = DomainFixture(domain)
        # A call that ignores the configured timeouts waits for the 5-second
        # default. A tighter bound fails on a loaded machine.
        default_timeout = 5
        try:
            start = time.monotonic()
            with warnings.catch_warnings(record=True) as record:
                warnings.simplefilter("always")
                bed.setup()
            setup_elapsed = time.monotonic() - start

            messages = [
                str(w.message) for w in record if issubclass(w.category, UserWarning)
            ]
            assert len(messages) == 1
            assert "did not answer a ping" in messages[0]
            assert setup_elapsed < default_timeout

            caplog.set_level(logging.ERROR, logger="protean.adapters.broker.redis")
            start = time.monotonic()
            with bed.domain_context():
                pass
            reset_elapsed = time.monotonic() - start

            assert reset_elapsed < default_timeout
            assert "broker.redis.data_reset_failed" in caplog.messages
        finally:
            bed.teardown()


class TestDescribeBroker:
    def test_names_broker_and_redacted_uri(self, domain):
        pytest.importorskip("redis")
        domain.config["brokers"]["external"] = {
            "provider": "redis",
            "URI": "redis://:secret@127.0.0.1:1/0",
        }
        domain.init()

        assert (
            _describe_broker("external", domain.brokers["external"])
            == "Broker 'external' at redis://:***@127.0.0.1:1/0"
        )

    def test_names_provider_when_broker_has_no_uri(self, domain):
        domain.init()

        assert (
            _describe_broker("default", domain.brokers["default"])
            == "Broker 'default' (inline provider)"
        )

    def test_names_provider_when_uri_does_not_parse(self, domain):
        pytest.importorskip("redis")
        domain.config["brokers"]["external"] = {
            "provider": "redis",
            "URI": CLOSED_PORT_URI,
        }
        domain.init()
        broker = domain.brokers["external"]
        # Redis rejects such a URI when the broker is built, so set it after.
        broker._adapter.config = {
            **broker._adapter.config,
            "URI": "redis://:se#cret@host/0",
        }

        assert (
            _describe_broker("external", broker) == "Broker 'external' (redis provider)"
        )


class TestDisplayUri:
    @pytest.mark.parametrize(
        "uri, expected",
        [
            ("redis://user:secret@host:6379/2", "redis://user:***@host:6379/2"),
            ("redis://:secret@host:6379/2", "redis://:***@host:6379/2"),
            ("redis://user@host:6379/2", "redis://user@host:6379/2"),
            ("redis://host:6379/2", "redis://host:6379/2"),
            ("redis://host/2", "redis://host/2"),
            (
                "redis://host/2?password=secret&db=3",
                "redis://host/2?password=***&db=3",
            ),
            (
                "rediss://host:6379/0?ssl_password=secret&ssl_cert_reqs=none",
                "rediss://host:6379/0?ssl_password=***&ssl_cert_reqs=none",
            ),
            ("redis://host:6379/2#secret", "redis://host:6379/2"),
        ],
    )
    def test_redacts_password(self, uri, expected):
        assert _display_uri(uri) == expected

    @pytest.mark.parametrize(
        "uri",
        [
            "redis://:secret@host:99999999/0",
            "redis://[::1",
            "redis://:se#cret@host/0",
            "redis:///0",
            "redis://u:12/ss@host/0",
            "redis://u:12?ss@host/0",
            "redis://u:12#ss@host/0",
            42,
        ],
    )
    def test_returns_none_for_unparsable_value(self, uri):
        assert _display_uri(uri) is None
