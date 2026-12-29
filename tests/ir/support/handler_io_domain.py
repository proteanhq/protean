"""Domain module for the HANDLER_PERSISTS_AND_CALLS_OUT tests.

The rule reads each handler's method bodies through the behavioral view. It
flags a method where one run makes a `repository_for(...)` call and then calls a
known I/O library. A run is one path through the method body. The rule parses
this source and runs none of it, so the HTTP calls need no server and the
repository calls need no database.

Both calls must resolve for the rule to fire. The `repo.get(...)` and
`repo.add(...)` calls resolve to nothing, so the rule detects persistence from
`repository_for`. `AliasedCallOut` tests the skip of an unresolved call.
"""

import contextlib
import urllib.parse
import urllib.request

import httpx

from protean import Aggregate, Event, EventHandler, ProcessManager, handle
from protean.fields import field
from protean.utils.globals import current_domain

PARTNER_URL = "https://partner.example/orders"


class IoOrder(Aggregate):
    name: str | None = field(max_length=50, default=None)


class IoPlaced(Event, part_of=IoOrder):
    order_id: str | None = None


class publish(Event, part_of=IoOrder):
    """An event that shares its name with an entry of ``UNAMBIGUOUS_IO_NAMES``."""

    order_id: str | None = None


class PersistsAndCallsOut(EventHandler, part_of=IoOrder):
    """Positive case: the call out runs inside the transaction that the repository access opened."""

    @handle(IoPlaced)
    def persists_and_calls_out(self, event):
        repo = current_domain.repository_for(IoOrder)
        order = repo.get(event.order_id)
        repo.add(order)
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class OnlyCallsOut(EventHandler, part_of=IoOrder):
    """Negative case: with no repository access, no transaction is open during the call.

    The call then costs only wall-clock time.
    """

    @handle(IoPlaced)
    def notify_partner(self, event):
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class OnlyPersists(EventHandler, part_of=IoOrder):
    """Negative case: a transaction with no call out."""

    @handle(IoPlaced)
    def record(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="recorded"))


class SplitAcrossSiblings(EventHandler, part_of=IoOrder):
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


class AliasedCallOut(EventHandler, part_of=IoOrder):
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


class IoFulfillmentPM(ProcessManager):
    """Positive case on a process manager.

    The process manager's dispatch loop also wraps each method in its own Unit
    of Work. A method that persists and then makes an external call holds locks
    during that call, the same as in an event handler.
    """

    order_id: str | None = None
    status: str = "new"

    @handle(IoPlaced, start=True, correlate="order_id")
    def on_placed(self, event):
        self.order_id = event.order_id
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="pm"))
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class BuildsAUrlOnly(EventHandler, part_of=IoOrder):
    """Negative case: `urllib.parse.urlencode` comes from an I/O module and does only string work.

    Without the verb check, the rule would flag this call from the module name
    alone.
    """

    @handle(IoPlaced)
    def record(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="url"))
        urllib.parse.urlencode({"order_id": event.order_id})


class BuildsAClientOnly(EventHandler, part_of=IoOrder):
    """Negative case: `httpx.Client` is a constructor and sends no request."""

    @handle(IoPlaced)
    def record(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="client"))
        httpx.Client()


class CallsOutBeforePersisting(EventHandler, part_of=IoOrder):
    """Negative case: the external call runs before the first repository access and the transaction.

    Two calls in one method are a hazard only in the order persist, then call out.
    """

    @handle(IoPlaced)
    def record(self, event):
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="before"))


class PersistsThenReachesAnUnambiguousName(EventHandler, part_of=IoOrder):
    """Positive case through a name in ``UNAMBIGUOUS_IO_NAMES``.

    The rule counts `urlopen` without the verb check, because it reaches the
    network and resolves from its module.
    """

    @handle(IoPlaced)
    def record(self, event):
        repo = current_domain.repository_for(IoOrder)
        repo.add(IoOrder(name="urlopen"))
        urllib.request.urlopen(PARTNER_URL)


class PersistsThenCallsOutOnOneLine(EventHandler, part_of=IoOrder):
    """Positive case: the persist call and the call out share one line, with the call out second.

    The rule reads the order from the statements, so a shared line changes
    nothing. The ``fmt: off`` comments stop ``ruff format`` from splitting the line at the
    semicolon.
    """

    @handle(IoPlaced)
    def record(self, event):
        # fmt: off
        repo = current_domain.repository_for(IoOrder); httpx.post(PARTNER_URL)
        # fmt: on
        repo.add(IoOrder(name="oneline"))


class PersistsInIfCallsOutInElse(EventHandler, part_of=IoOrder):
    """Negative case: the `if` branch persists and the `else` branch calls out."""

    @handle(IoPlaced)
    def on_placed(self, event):
        if event.order_id:
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        else:
            httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsInIfCallsOutInElif(EventHandler, part_of=IoOrder):
    """Negative case: the `if` branch persists and the `elif` branch calls out."""

    @handle(IoPlaced)
    def on_placed(self, event):
        if event.order_id == "1":
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        elif event.order_id == "2":
            httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsAndCallsOutInSeparateCases(EventHandler, part_of=IoOrder):
    """Negative case: one `case` block persists and another calls out."""

    @handle(IoPlaced)
    def on_placed(self, event):
        match event.order_id:
            case "1":
                current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
            case _:
                httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsAndReturnsBeforeTheCall(EventHandler, part_of=IoOrder):
    """Negative case: the branch that persists returns before the call."""

    @handle(IoPlaced)
    def on_placed(self, event):
        if event.order_id:
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
            return
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsAndRaisesBeforeTheCall(EventHandler, part_of=IoOrder):
    """Negative case: the branch that persists raises before the call."""

    @handle(IoPlaced)
    def on_placed(self, event):
        if event.order_id:
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
            raise ValueError("rejected")
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class CallsOutInTryPersistsInFinally(EventHandler, part_of=IoOrder):
    """Negative case: the `finally` block persists after the `try` body calls out."""

    @handle(IoPlaced)
    def on_placed(self, event):
        try:
            httpx.post(PARTNER_URL, json={"order_id": event.order_id})
        finally:
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))


class LoopPersistsAndReturnsBeforeTheCall(EventHandler, part_of=IoOrder):
    """Negative case: the loop's persisting branch returns, so no later iteration calls out."""

    @handle(IoPlaced)
    def on_placed(self, event):
        for attempt in range(3):
            if attempt:
                current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
                return
            httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsThenCallsOut(EventHandler, part_of=IoOrder):
    """Positive case: the call follows the persist with no branch between them."""

    @handle(IoPlaced)
    def on_placed(self, event):
        current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsInIfThenCallsOut(EventHandler, part_of=IoOrder):
    """Positive case: the run that takes the `if` branch persists and then calls out."""

    @handle(IoPlaced)
    def on_placed(self, event):
        if event.order_id:
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsCallsOutThenRaises(EventHandler, part_of=IoOrder):
    """Positive case: the run ends in an exception, and the call has already held the transaction."""

    @handle(IoPlaced)
    def on_placed(self, event):
        current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})
        raise ValueError("rejected")


class PersistsInTryCallsOutInExcept(EventHandler, part_of=IoOrder):
    """Positive case: the handler of a failure after the persist calls out."""

    @handle(IoPlaced)
    def on_placed(self, event):
        try:
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        except ValueError:
            httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class LoopCallsOutThenPersists(EventHandler, part_of=IoOrder):
    """Positive case: the second iteration calls out after the first one persists."""

    @handle(IoPlaced)
    def on_placed(self, event):
        for _ in range(3):
            httpx.post(PARTNER_URL, json={"order_id": event.order_id})
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))


class PersistsAndReturnsInTryCallsOutInFinally(EventHandler, part_of=IoOrder):
    """Positive case: the `finally` block calls out after the `try` body persists and returns."""

    @handle(IoPlaced)
    def on_placed(self, event):
        try:
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
            return
        finally:
            httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsAndCallsOutUnderOppositeTests(EventHandler, part_of=IoOrder):
    """Positive case: the two tests exclude each other, and the rule evaluates no condition."""

    @handle(IoPlaced)
    def on_placed(self, event):
        if event.order_id:
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        if not event.order_id:
            httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class ReadsARepositoryInTheCallArguments(EventHandler, part_of=IoOrder):
    """Positive case: Python reads the repository before it sends the request."""

    @handle(IoPlaced)
    def on_placed(self, event):
        httpx.post(
            PARTNER_URL,
            json=current_domain.repository_for(IoOrder).get(event.order_id).to_dict(),
        )


class CallsOutForEachItemOfARepository(EventHandler, part_of=IoOrder):
    """Positive case: a comprehension reads the repository, its iterable, before each call."""

    @handle(IoPlaced)
    def on_placed(self, event):
        [
            httpx.post(PARTNER_URL, json={"name": order.name})
            for order in current_domain.repository_for(IoOrder).query.all()
        ]


class CallsOutBeforeAndAfterPersisting(EventHandler, part_of=IoOrder):
    """Positive case: only the second call runs after the persist."""

    @handle(IoPlaced)
    def on_placed(self, event):
        httpx.get(PARTNER_URL)
        current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class CallsOutTwiceAfterPersisting(EventHandler, part_of=IoOrder):
    """Positive case: two calls run after the persist, and the rule reports the first."""

    @handle(IoPlaced)
    def on_placed(self, event):
        current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        httpx.get(PARTNER_URL)
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class CallsOutTwiceBeforePersisting(EventHandler, part_of=IoOrder):
    """Negative case: one call runs after another call, and both run before the persist."""

    @handle(IoPlaced)
    def on_placed(self, event):
        httpx.get(PARTNER_URL)
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})
        current_domain.repository_for(IoOrder).add(IoOrder(name="run"))


class PersistsAndRaisesUnderSuppress(EventHandler, part_of=IoOrder):
    """Positive case: `contextlib.suppress` stops the exception, so the run reaches the call."""

    @handle(IoPlaced)
    def on_placed(self, event):
        with contextlib.suppress(ValueError):
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
            raise ValueError("rejected")
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsAndRaisesUnderAnotherContextManager(EventHandler, part_of=IoOrder):
    """Negative case: the context manager lets the exception through, so no run reaches the call."""

    @handle(IoPlaced)
    def on_placed(self, event):
        with contextlib.nullcontext():
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
            raise ValueError("rejected")
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class LoopCallsOutPersistsAndBreaks(EventHandler, part_of=IoOrder):
    """Negative case: the loop ends after the persist, so no second iteration calls out."""

    @handle(IoPlaced)
    def on_placed(self, event):
        for _ in range(3):
            httpx.post(PARTNER_URL, json={"order_id": event.order_id})
            current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
            break


class LoopPersistsInIfCallsOutInElse(EventHandler, part_of=IoOrder):
    """Positive case: one iteration persists, and a later iteration calls out."""

    @handle(IoPlaced)
    def on_placed(self, event):
        for attempt in range(3):
            if attempt == 0:
                current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
            else:
                httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class InnerLoopCallsOutPersistsAndBreaks(EventHandler, part_of=IoOrder):
    """Positive case: `break` leaves the inner loop, and the outer loop starts it again."""

    @handle(IoPlaced)
    def on_placed(self, event):
        for _ in range(2):
            for _ in range(3):
                httpx.post(PARTNER_URL, json={"order_id": event.order_id})
                current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
                break


class CallsOutAfterALongElifChain(EventHandler, part_of=IoOrder):
    """Positive case: an `elif` chain of ten branches sits between the persist and the call."""

    @handle(IoPlaced)
    def on_placed(self, event):
        current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        if event.order_id == "0":
            _ = 0
        elif event.order_id == "1":
            _ = 1
        elif event.order_id == "2":
            _ = 2
        elif event.order_id == "3":
            _ = 3
        elif event.order_id == "4":
            _ = 4
        elif event.order_id == "5":
            _ = 5
        elif event.order_id == "6":
            _ = 6
        elif event.order_id == "7":
            _ = 7
        elif event.order_id == "8":
            _ = 8
        elif event.order_id == "9":
            _ = 9
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class CallsOutAfterALongSum(EventHandler, part_of=IoOrder):
    """Positive case: a sum of ten operands sits between the persist and the call."""

    @handle(IoPlaced)
    def on_placed(self, event):
        current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        _ = (
            event.order_id
            + event.order_id
            + event.order_id
            + event.order_id
            + event.order_id
            + event.order_id
            + event.order_id
            + event.order_id
            + event.order_id
            + event.order_id
        )
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class CallsOutAfterALongCallChain(EventHandler, part_of=IoOrder):
    """Positive case: a chain of ten calls sits between the persist and the call."""

    @handle(IoPlaced)
    def on_placed(self, event):
        current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        _ = (
            event.order_id.strip()
            .strip()
            .strip()
            .strip()
            .strip()
            .strip()
            .strip()
            .strip()
            .strip()
            .strip()
        )
        httpx.post(PARTNER_URL, json={"order_id": event.order_id})


class PersistsWhatTheCallReturns(EventHandler, part_of=IoOrder):
    """Negative case: a comprehension runs its iterable, the call, before it persists an item."""

    @handle(IoPlaced)
    def on_placed(self, event):
        [
            current_domain.repository_for(IoOrder).add(IoOrder(name=name))
            for name in httpx.get(PARTNER_URL).json()
        ]


class PersistsThenBuildsAnEventNamedPublish(EventHandler, part_of=IoOrder):
    """Negative case: `publish(...)` constructs an event of the domain and sends nothing."""

    @handle(IoPlaced)
    def on_placed(self, event):
        current_domain.repository_for(IoOrder).add(IoOrder(name="run"))
        publish(order_id=event.order_id)
