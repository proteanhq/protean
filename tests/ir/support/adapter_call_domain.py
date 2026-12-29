"""Domain module whose methods call ``protean.adapters`` code.

ADAPTER_CALL_IN_DOMAIN reads each registered element's method bodies through
the behavioral view. It flags a call whose callee resolves under
``protean.adapters``. The rule parses this source and runs none of it, so the
adapters are never built and the attribute paths need not exist at run time.

The rule catches a call that INFRA_IMPORT_IN_DOMAIN misses: an adapter reached
through ``import protean`` attribute access. The import rule checks module-level
import names and sees only ``protean``. This module imports only ``protean`` at
the top, so each positive case here is one that only the call rule catches.
"""

import protean
from protean import Aggregate, ValueObject
from protean.fields import field


class AdapterCallOrder(Aggregate):
    """Positive case: a method reaches an adapter through ``import protean`` attribute access."""

    name: str | None = field(max_length=50, default=None)

    def provision(self):
        return protean.adapters.broker.inline.InlineBroker("default", None, {})


class AdapterCallOrderWithSuppressChecks(
    Aggregate, suppress_checks=["ADAPTER_CALL_IN_DOMAIN"]
):
    """The positive case of ``AdapterCallOrder``, with the rule suppressed on the element."""

    name: str | None = field(max_length=50, default=None)

    def provision(self):
        return protean.adapters.broker.inline.InlineBroker("default", None, {})


class AdapterCallMoney(ValueObject):
    """Positive case on a value object: the rule fires on every registered element type."""

    amount: str | None = field(max_length=10, default=None)

    def provision(self):
        return protean.adapters.broker.inline.InlineBroker("default", None, {})


class SiblingPrefixOrder(Aggregate):
    """Negative case: the callee resolves to ``protean.adaptersfoo``, another package.

    That package shares the ``protean.adapters`` string prefix. The rule matches
    ``startswith("protean.adapters.")`` with the dot, so it must not flag this
    call.
    """

    name: str | None = field(max_length=50, default=None)

    def provision(self):
        return protean.adaptersfoo.broker.inline.InlineBroker("default", None, {})


class MultiCallOrder(Aggregate):
    """Positive case with two adapter calls in one method, which give two findings in source order."""

    name: str | None = field(max_length=50, default=None)

    def provision(self):
        first = protean.adapters.broker.inline.InlineBroker("a", None, {})
        second = protean.adapters.broker.redis.RedisBroker("b", None, {})
        return first, second


class LocalImportOrder(Aggregate):
    """Positive case: a function-local import binds the adapter.

    A method's own imports resolve for the uses after them, so the aliased call
    resolves to the adapter.
    """

    name: str | None = field(max_length=50, default=None)

    def provision(self):
        from protean.adapters.broker.inline import InlineBroker as LocalBroker

        return LocalBroker("default", None, {})


class InjectedReceiverOrder(Aggregate):
    """Negative case: the adapter comes from a local variable, so the callee does not resolve.

    The rule skips a call it cannot resolve.
    """

    name: str | None = field(max_length=50, default=None)

    def provision(self):
        broker = self.brokers["default"]
        return broker.publish("stream", {})


class CleanOrder(Aggregate):
    """Clean case: no call reaches ``protean.adapters``, so the rule must flag nothing."""

    name: str | None = field(max_length=50, default=None)

    def total(self):
        # ``protean.utils.fqn`` resolves through ``import protean`` and is no
        # adapter, so the rule skips it.
        protean.utils.fqn(type(self))
        # A call on ``self._dao`` resolves to no FQN.
        return self._dao.filter(name="x")


class UnregisteredHelper:
    """Plain class with the same adapter call, left unregistered.

    The rule visits only registered elements, so it never flags this class.
    """

    def provision(self):
        return protean.adapters.broker.inline.InlineBroker("default", None, {})
