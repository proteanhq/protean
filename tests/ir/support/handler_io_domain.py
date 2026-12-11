"""Domain module for the HANDLER_PERSISTS_AND_CALLS_OUT tests.

The rule reads each handler's method bodies through the behavioral view. It
flags a method where a `repository_for(...)` call and a call into a known I/O
library both resolve. The rule parses this source and runs none of it, so the
HTTP calls need no server and the repository calls need no database.

Both calls must resolve for the rule to fire. The `repo.get(...)` and
`repo.add(...)` calls resolve to nothing, so the rule detects persistence from
`repository_for`. `AliasedCallOut` tests the skip of an unresolved call.
"""

import urllib.parse
import urllib.request

import httpx

from protean import handle
from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.process_manager import BaseProcessManager
from protean.fields import Identifier, String
from protean.utils.globals import current_domain

PARTNER_URL = "https://partner.example/orders"


class IoOrder(BaseAggregate):
    name = String(max_length=50)


class IoPlaced(BaseEvent):
    order_id = Identifier()


class PersistsAndCallsOut(BaseEventHandler):
    """Positive case: the call out runs inside the transaction that the repository access opened."""

    @handle(IoPlaced)
    def persists_and_calls_out(self, event):
        repo = current_domain.repository_for(IoOrder)
        order = repo.get(event.order_id)
        repo.add(order)
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class OnlyCallsOut(BaseEventHandler):
    """Negative case: with no repository access, no transaction is open during the call.

    The call then costs only wall-clock time.
    """

    @handle(IoPlaced)
    def notify_partner(self, event):
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class OnlyPersists(BaseEventHandler):
    """Negative case: a transaction with no call out."""

    @handle(IoPlaced)
    def record(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="recorded"))


class SplitAcrossSiblings(BaseEventHandler):
    """Most important negative case: persist and call out in separate handler methods.

    Authors write this shape by the ADR on handlers that persist or call out
    (ADR-0031). A finding here would be the false positive that the rule exists
    to avoid.
    """

    @handle(IoPlaced)
    def persist_half(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="split"))

    @handle(IoPlaced)
    def call_out_half(self, event):
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class AliasedCallOut(BaseEventHandler):
    """Negative case: the call goes through a local alias, so its callee does not resolve.

    The rule reports nothing for that call, which keeps the result reproducible.
    """

    @handle(IoPlaced)
    def persists_and_calls_indirectly(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="aliased"))
        send = _resolve_sender()
        send(PARTNER_URL, json={"order_id": event.order_id})


def _resolve_sender():
    return httpx.post


class IoFulfillmentPM(BaseProcessManager):
    """Positive case on a process manager.

    The process manager's dispatch loop also wraps each method in its own Unit
    of Work. A method that persists and then makes an external call holds locks
    during that call, the same as in an event handler.
    """

    order_id = Identifier()
    status = String(default="new")

    @handle(IoPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        self.order_id = event.order_id
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="pm"))
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class BuildsAUrlOnly(BaseEventHandler):
    """Negative case: `urllib.parse.urlencode` comes from an I/O module and does only string work.

    Without the verb check, the rule would flag this call from the module name
    alone.
    """

    @handle(IoPlaced)
    def record(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="url"))
        urllib.parse.urlencode({"order_id": event.order_id})


class BuildsAClientOnly(BaseEventHandler):
    """Negative case: `httpx.Client` is a constructor and sends no request."""

    @handle(IoPlaced)
    def record(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="client"))
        httpx.Client()


class CallsOutBeforePersisting(BaseEventHandler):
    """Negative case: the external call runs before the first repository access and the transaction.

    Two calls in one method are a hazard only in the order persist, then call out.
    """

    @handle(IoPlaced)
    def record(self, event):
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="before"))


class PersistsThenReachesAnUnambiguousName(BaseEventHandler):
    """Positive case through a name in ``UNAMBIGUOUS_IO_NAMES``.

    The rule counts `urlopen` without the verb check, because it reaches the
    network and resolves from its module.
    """

    @handle(IoPlaced)
    def record(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="urlopen"))
        urllib.request.urlopen(PARTNER_URL)


class PersistsThenCallsOutOnOneLine(BaseEventHandler):
    """Positive case: the persist call and the call out share one line, with the call out second.

    The rule compares columns as well as lines to find the order. The
    ``fmt: off`` comments stop ``ruff format`` from splitting the line at the
    semicolon.
    """

    @handle(IoPlaced)
    def record(self, event):
        # fmt: off
        repo = current_domain.repository_for(IoOrder); httpx.post(PARTNER_URL)
        # fmt: on
        repo.add(IoOrder(name="oneline"))
