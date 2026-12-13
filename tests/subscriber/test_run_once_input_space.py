"""``run_once`` over every combination of the inputs it decides on (ADR-0017).

Each test case is one cell of the product of these dimensions:

- ``initial``: the marker before the delivery. No marker, with a handler that
  publishes one message or none. A marker with no messages, or one that holds
  one message.
- ``position``: the databases of the markers the handler runs inside, outermost
  first. The handler's own marker is on ``default``.
- ``dispatches``: how many times the Unit of Work dispatches the message, one or
  two.
- ``send``: whether the broker sends the Unit of Work's messages or the first
  send raises.
- ``rival``: whether another worker, with its own Unit of Work, sends the stored
  message and clears the marker after this worker reads the marker and before
  it sends.

``_expected`` states the contract for every cell. A cell that the product holds
and the contract does not cover fails.
"""

import contextvars
import itertools
import json
from typing import NamedTuple

import pytest

from protean.core.subscriber import BaseSubscriber
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.utils.consume_idempotency import run_once
from protean.utils.globals import current_domain

OUT = "out"
MESSAGE_ID = "msg-1"
HANDLER = "tests.Handler"
OUTER_HANDLER = "tests.OuterHandler"
MESSAGE = {"n": 1}

FRESH_PUBLISHES = "no marker, the handler publishes"
FRESH_SILENT = "no marker, the handler publishes nothing"
MARKED_EMPTY = "a marker with no messages"
MARKED_HOLDING = "a marker that holds one message"

OUTERMOST: tuple[str, ...] = ()
BELOW_SAME_REPO = ("default",)
BELOW_OTHER_REPO = ("secondary",)
BELOW_OTHER_BELOW_SAME_REPO = ("default", "secondary")

SENDS = "sends"
FAILS = "the first send fails"


class Cell(NamedTuple):
    initial: str
    position: tuple[str, ...]
    dispatches: int
    send: str
    rival: bool


class Outcome(NamedTuple):
    raises: bool
    calls: int
    sent: list[dict]
    stored: list[dict] | None
    # The messages each outer marker holds, outermost first.
    outer_stored: list[list[dict] | None]


def _cells() -> list[Cell]:
    cells = []
    for initial, position, dispatches, send, rival in itertools.product(
        (FRESH_PUBLISHES, FRESH_SILENT, MARKED_EMPTY, MARKED_HOLDING),
        (OUTERMOST, BELOW_SAME_REPO, BELOW_OTHER_REPO, BELOW_OTHER_BELOW_SAME_REPO),
        (1, 2),
        (SENDS, FAILS),
        (False, True),
    ):
        # A rival reads a stored marker, and there is none before a first
        # delivery. Two first deliveries are the unique index's case.
        if rival and initial in (FRESH_PUBLISHES, FRESH_SILENT):
            continue
        # Below a marker on the same repository, this worker's transaction
        # writes the handler's marker, so a rival's clear waits for its commit
        # and the two cannot interleave.
        if rival and "default" in position:
            continue
        cells.append(Cell(initial, position, dispatches, send, rival))
    return cells


def _expected(cell: Cell) -> Outcome:
    to_send = [MESSAGE] if cell.initial in (FRESH_PUBLISHES, MARKED_HOLDING) else []
    fails = cell.send == FAILS and bool(to_send)
    rival_sent = to_send if cell.rival else []

    if fails and not cell.rival and "default" not in cell.position:
        stored = to_send
    else:
        # A send clears the marker, a rival's send clears it, or an outer
        # marker on the same repository holds the messages.
        stored = None

    return Outcome(
        raises=fails,
        calls=1 if cell.initial in (FRESH_PUBLISHES, FRESH_SILENT) else 0,
        sent=rival_sent + ([] if fails else to_send),
        stored=stored,
        outer_stored=[(to_send if fails else None) or None for _ in cell.position],
    )


class OnDefault(BaseSubscriber):
    def __call__(self, payload: dict) -> None:
        pass


class OnSecondary(BaseSubscriber):
    def __call__(self, payload: dict) -> None:
        pass


def _setup(test_domain) -> None:
    test_domain.config["databases"]["secondary"] = {"provider": "memory"}
    test_domain.register(OnDefault, stream="in", idempotent=True)
    test_domain.register(
        OnSecondary, stream="in", idempotent=True, database="secondary"
    )
    test_domain.init(traverse=False)
    test_domain.setup_database()


def _repo(test_domain, database: str = "default"):
    return test_domain._get_processed_message_repo(database)


def _outer_message_id(depth: int) -> str:
    return f"outer-msg-{depth}"


def _stored(test_domain, message_id, handler, database="default"):
    marker = _repo(test_domain, database).find_marker(message_id, handler)
    if marker is None or marker.unsent_messages is None:
        return None
    return [json.loads(item["message"]) for item in marker.unsent_messages]


def _sent(test_domain) -> list[dict]:
    adapter = test_domain.brokers["default"]._adapter
    return [message.payload for message in adapter.read(OUT, "check", 100)]


def _fail_next_publish(test_domain, monkeypatch) -> None:
    adapter = test_domain.brokers["default"]._adapter
    send = adapter.publish
    failures = {"left": 1}

    def publish(stream, message):
        if failures["left"]:
            failures["left"] -= 1
            raise RuntimeError("broker down")
        return send(stream, message)

    monkeypatch.setattr(adapter, "publish", publish)


def _handler(publishes: bool, calls: list[int]):
    def call() -> None:
        calls.append(1)
        if publishes:
            current_domain.brokers["default"].publish(OUT, MESSAGE)

    return call


def _rival(test_domain) -> None:
    """Deliver the message in a context of its own, as a second worker does."""

    def deliver() -> None:
        with test_domain.domain_context(), UnitOfWork():
            run_once(_repo(test_domain), MESSAGE_ID, HANDLER, lambda: None)

    contextvars.Context().run(deliver)


def _deliver(test_domain, monkeypatch, cell: Cell, calls: list[int]) -> None:
    repo = _repo(test_domain)
    call = _handler(cell.initial == FRESH_PUBLISHES, calls)

    def nest(depth: int) -> None:
        if depth == len(cell.position):
            for _ in range(cell.dispatches):
                run_once(repo, MESSAGE_ID, HANDLER, call)
            return
        run_once(
            _repo(test_domain, cell.position[depth]),
            _outer_message_id(depth),
            OUTER_HANDLER,
            lambda: nest(depth + 1),
        )

    with UnitOfWork():
        nest(0)
        if cell.rival:
            _rival(test_domain)
        if cell.send == FAILS:
            _fail_next_publish(test_domain, monkeypatch)


@pytest.mark.transactional
@pytest.mark.parametrize("cell", _cells(), ids=lambda cell: "/".join(map(str, cell)))
def test_run_once_cell(test_domain, monkeypatch, cell: Cell):
    _setup(test_domain)
    if cell.initial in (MARKED_EMPTY, MARKED_HOLDING):
        messages = [(OUT, MESSAGE, "default")] if cell.initial == MARKED_HOLDING else []
        with UnitOfWork():
            _repo(test_domain).mark(MESSAGE_ID, HANDLER, messages)
    expected = _expected(cell)
    calls: list[int] = []

    if expected.raises:
        with pytest.raises(TransactionError):
            _deliver(test_domain, monkeypatch, cell, calls)
    else:
        _deliver(test_domain, monkeypatch, cell, calls)

    assert (
        Outcome(
            raises=expected.raises,
            calls=len(calls),
            sent=_sent(test_domain),
            stored=_stored(test_domain, MESSAGE_ID, HANDLER),
            outer_stored=[
                _stored(test_domain, _outer_message_id(depth), OUTER_HANDLER, database)
                for depth, database in enumerate(cell.position)
            ],
        )
        == expected
    )
