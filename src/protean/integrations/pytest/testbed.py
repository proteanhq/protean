"""Domain lifecycle manager for pytest suites."""

import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from protean.domain import Domain
from protean.domain.context import DomainContext, _domain_ctx_stack
from protean.infra.broker import Broker


class DomainFixture:
    """Set up, activate, reset and tear down a Protean domain for tests.

    Args:
        domain: The domain under test.

    Example, in ``conftest.py``::

        import pytest
        from protean.integrations.pytest import DomainFixture

        @pytest.fixture(scope="session")
        def identity_fixture():
            from identity.domain import identity
            fixture = DomainFixture(identity)
            fixture.setup()
            yield fixture
            fixture.teardown()

        @pytest.fixture(autouse=True)
        def _ctx(identity_fixture):
            with identity_fixture.domain_context():
                yield
    """

    def __init__(self, domain: Domain) -> None:
        self.domain = domain

    def setup(self) -> None:
        """Initialize the domain, check its brokers, and create its database schema.

        ``domain.init()`` registers all domain elements. The method then pings every
        configured broker once and emits a ``UserWarning`` for each one that does
        not answer. The warning names the broker and its URI, with any password
        replaced by ``***``. When the broker has no URI, the warning names the
        broker's provider. The warning also names the provider when the URI cannot
        be shown without risking part of the password. Last, the method creates
        database tables for every configured provider.

        The method still returns normally after a warning, so tests that never
        touch the broker keep running. Run pytest with ``-W error::UserWarning`` to
        make the warning fatal.
        """
        self.domain.init()
        with self.domain.domain_context():
            # Ping before creating the schema: under ``-W error`` the warning
            # raises, and a raise here must leave no tables for teardown().
            for name, broker in self.domain.brokers.items():
                if not broker.ping():
                    warnings.warn(
                        f"{_describe_broker(name, broker)} did not answer a "
                        "ping. Tests that publish to it will fail, and the "
                        "per-test reset cannot clear it.",
                        UserWarning,
                        stacklevel=2,
                    )

            self.domain.setup_database()

    def teardown(self) -> None:
        """Drop the database schema of every configured provider, then close the domain.

        Closing releases the domain's folder, so a later fixture can build a
        new ``Domain`` on the same folder.
        """
        try:
            with self.domain.domain_context():
                self.domain.drop_database()
        finally:
            self.domain.close()

    @contextmanager
    def domain_context(self) -> Iterator[Domain]:
        """Push the domain context for one test, then reset the data stores and pop.

        Inside the block, ``current_domain`` resolves to this domain. On exit, the
        method resets all data in this fixture's domain (its providers, brokers and
        event store), then pops the context. The context is popped even when a
        reset raises.

        A test that leaves another domain's context pushed still fails with
        ``AssertionError: Popped wrong domain context``. Before the method raises
        that error, it pops the leaked contexts and this fixture's context. Later
        tests then start from the stack this fixture found.
        """
        ctx = self.domain.domain_context()
        ctx.push()

        try:
            yield self.domain
        finally:
            try:
                for provider in self.domain.databases.values():
                    provider.clear()

                for broker in self.domain.brokers.values():
                    broker.clear()

                self.domain._require_event_store().clear()
            finally:
                try:
                    ctx.pop()
                except AssertionError:
                    _pop_through(ctx)
                    raise


def _pop_through(ctx: DomainContext) -> None:
    """Pop contexts off the stack down to and including ``ctx``.

    Leaves the stack unchanged when ``ctx`` is not on it.
    """
    popped: list[DomainContext] = []
    while (top := _domain_ctx_stack.pop()) is not None:
        if top is ctx:
            return
        popped.append(top)

    for other in reversed(popped):
        _domain_ctx_stack.push(other)


def _describe_broker(name: str, broker: Broker) -> str:
    """Name a broker for a warning, showing its URI without the password."""
    uri = broker._adapter.config.get("URI")
    display = _display_uri(uri) if uri is not None else None
    if display is not None:
        return f"Broker '{name}' at {display}"

    return f"Broker '{name}' ({broker._adapter.config.get('provider')} provider)"


_SECRET_QUERY_KEYS = frozenset({"password", "ssl_password"})


def _display_uri(uri: object) -> str | None:
    """Return ``uri`` with any password replaced by ``***``.

    Returns ``None`` when ``uri`` is not a string or cannot be parsed, so the
    caller never falls back to showing the raw value.
    """
    if not isinstance(uri, str):
        return None

    try:
        parts = urlsplit(uri)
        # ``urlsplit`` parses ``port`` lazily, and reading it rejects a malformed
        # netloc.
        _ = parts.port
    except ValueError:
        return None

    if not parts.hostname:
        return None

    # An ``@`` past the netloc means an unencoded ``/``, ``?`` or ``#`` in the
    # password split the userinfo early, so part of the password would show.
    if "@" in parts.path or "@" in parts.query or "@" in parts.fragment:
        return None

    userinfo, at, hostport = parts.netloc.rpartition("@")
    if at:
        username, colon, _ = userinfo.partition(":")
        netloc = f"{username}{':***' if colon else ''}@{hostport}"
    else:
        netloc = hostport

    # redis-py also accepts the password, and the passphrase for an encrypted
    # TLS client key, as query arguments.
    query = urlencode(
        [
            (key, "***" if key.lower() in _SECRET_QUERY_KEYS else value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
        ],
        safe="*",
    )

    # ``urlsplit`` puts an unencoded ``#`` in a password, and the text after it,
    # into the fragment. The function drops the fragment.
    return urlunsplit((parts.scheme, netloc, parts.path, query, ""))
