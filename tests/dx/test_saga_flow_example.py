"""Run ``check`` and the saga flow on the add-saga-flow before and after assets.

``test_examples.py`` only initializes each asset. Both assets define events and
aggregates with the same names. Each asset runs under its own ``run_name``,
which gives its registrations a separate namespace. The runner mirrors
``test_examples.py``.
"""

from __future__ import annotations

import ast
import re
import runpy
from pathlib import Path
from typing import Any

import pytest

from protean import dx
from protean.core.event import BaseEvent
from protean.domain import Domain
from protean.ir.builder import IRBuilder
from protean.utils.sync_dispatch import dispatch_events_sync

# The tests build their domains from package data and skip the autouse
# ``test_domain`` fixture and its setup cost.
pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
ASSETS_DIR = PACK_ROOT / dx.SKILLS_DIR / "add-saga-flow" / "assets"

# The runner executes an asset by path, so it needs the pack unpacked on disk.
# ``dx.pack_files()`` gives no filesystem root for a zip install. CI installs
# unzipped, so the module skips only for a zip install.
if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the saga assets are executed by path",
        allow_module_level=True,
    )


def _load(asset_name: str, run_name: str) -> tuple[dict[str, Any], Domain]:
    """Run one saga asset and return its namespace and its initialized domain."""
    namespace = runpy.run_path(str(ASSETS_DIR / asset_name), run_name=run_name)
    domains = [value for value in namespace.values() if isinstance(value, Domain)]
    assert len(domains) == 1, f"{asset_name} must define exactly one Domain"
    domain = domains[0]
    domain.init(traverse=False)
    return namespace, domain


def _build_ir(asset_name: str, run_name: str) -> dict:
    _, domain = _load(asset_name, run_name)
    return IRBuilder(domain).build()


def _findings(ir: dict, code: str) -> list[dict]:
    return [d for d in ir["diagnostics"] if d["code"] == code]


def _saga_statuses(domain: Domain, pm_cls: type, order_id: str) -> list[str]:
    """Return the status the saga recorded at each transition, in order."""
    stream = f"{pm_cls.meta_.stream_category}-{order_id}"
    messages = domain.event_store.read(stream)
    return [message.to_domain_object().state["status"] for message in messages]


def _final_transition(domain: Domain, pm_cls: type, order_id: str):
    stream = f"{pm_cls.meta_.stream_category}-{order_id}"
    return domain.event_store.read(stream)[-1].to_domain_object()


def _run_saga(namespace: dict[str, Any], domain: Domain, order_id: str, total: float):
    """Place an order, which runs the saga in-process, and return its statuses."""
    with domain.domain_context():
        domain.process(
            namespace["PlaceOrder"](
                order_id=order_id, customer_id="CUST-1", total=total
            )
        )
        return _saga_statuses(domain, namespace["OrderFulfillmentPM"], order_id)


def test_before_asset_reports_process_manager_unclosed():
    ir = _build_ir("saga_before_unclosed.py", "_saga_before_")

    findings = _findings(ir, "PROCESS_MANAGER_UNCLOSED")
    assert len(findings) > 0, "the before asset must report PROCESS_MANAGER_UNCLOSED"
    finding = findings[0]
    # Pin the full FQN, run_name prefix included, so a cross-contaminated PM from
    # the after asset (``_saga_after_.OrderFulfillmentPM``) cannot satisfy this.
    assert finding["element"] == "_saga_before_.OrderFulfillmentPM"
    assert finding["level"] == "info"


def test_after_asset_clears_process_manager_unclosed():
    ir = _build_ir("saga_after_closed.py", "_saga_after_")

    assert _findings(ir, "PROCESS_MANAGER_UNCLOSED") == [], (
        "the after asset closes the saga with end=True handlers, so "
        "PROCESS_MANAGER_UNCLOSED must not fire"
    )


def test_after_asset_reports_no_warnings():
    """The skill tells readers to resolve what ``check`` reports, so its fix asset has no warning of its own.

    Two such warnings are an unhandled command (``UNUSED_COMMAND``) and an
    aggregate that no command reaches (``AGGREGATE_WITHOUT_COMMAND_HANDLER``).
    """
    ir = _build_ir("saga_after_closed.py", "_saga_after_warnings_")

    warnings = [d for d in ir["diagnostics"] if d["level"] in ("warning", "error")]
    assert warnings == [], [(d["code"], d["element"]) for d in warnings]


def test_before_asset_reports_no_warnings():
    # The before asset isolates one diagnostic. A warning of its own would hide
    # which ``check`` finding the lesson is about. Two such warnings are an
    # unhandled command and an aggregate that no command reaches.
    ir = _build_ir("saga_before_unclosed.py", "_saga_before_warnings_")

    warnings = [d for d in ir["diagnostics"] if d["level"] in ("warning", "error")]
    assert warnings == [], [(d["code"], d["element"]) for d in warnings]


def _code_only(asset_name: str, drop_end: bool = False) -> str:
    """Return a dump of one asset's parsed code, with every docstring dropped.

    A reworded docstring or a reflowed comment leaves the dump unchanged, and a
    one-token change to the code changes it. With ``drop_end``, the dump also
    drops every ``end=True`` argument to ``@handle``, so the two assets compare on
    everything except the markers.
    """
    tree = ast.parse((ASSETS_DIR / asset_name).read_bytes())
    for node in ast.walk(tree):
        if drop_end and isinstance(node, ast.Call):
            node.keywords = [
                k
                for k in node.keywords
                if not (
                    k.arg == "end"
                    and isinstance(k.value, ast.Constant)
                    and k.value.value is True
                )
            ]
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            continue
        body = node.body
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            node.body = body[1:] or [ast.Pass()]
    return ast.dump(tree)


def _end_marker_count(asset_name: str) -> int:
    tree = ast.parse((ASSETS_DIR / asset_name).read_bytes())
    return sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for k in node.keywords
        if k.arg == "end"
        and isinstance(k.value, ast.Constant)
        and k.value.value is True
    )


def test_the_assets_differ_only_by_the_end_markers():
    # SKILL.md's account of the before asset holds only while the pair is a
    # minimal diff. SKILL.md calls the before asset "the flow with the terminal
    # handlers removed". Its fix marks a terminating handler on each terminal
    # path. The before asset once also dropped ``PaymentFailed``,
    # ``Order.cancel``, ``Inventory.release`` and ``PAYMENT_LIMIT``. It also
    # dropped the payment branch, the saga's ``reservation_id``, and both
    # compensating commands with their handlers. The pair then differed by 87
    # lines and taught several changes at once. A reader could not apply the fix
    # to it.
    assert _code_only("saga_before_unclosed.py", drop_end=True) == _code_only(
        "saga_after_closed.py", drop_end=True
    ), (
        "the before asset must be the after asset with the two end=True markers "
        "removed and nothing else changed"
    )

    # The after asset carries one marker per terminal path.
    assert _end_marker_count("saga_after_closed.py") == 2
    assert _end_marker_count("saga_before_unclosed.py") == 0


def test_after_asset_runs_the_success_path():
    namespace, domain = _load("saga_after_closed.py", "_saga_after_success_")

    statuses = _run_saga(namespace, domain, order_id="ORD-SUCCESS", total=100.0)

    # Each status comes from a different aggregate's event: "awaiting_payment"
    # from StockReserved, "shipping" from PaymentConfirmed, "fulfilled" from
    # ShipmentDispatched. The sequence is the whole flow having run.
    assert statuses == [
        "reserving_stock",
        "awaiting_payment",
        "shipping",
        "fulfilled",
    ]

    with domain.domain_context():
        final = _final_transition(
            domain, namespace["OrderFulfillmentPM"], "ORD-SUCCESS"
        )

    # The success terminal is marked end=True, so the saga closes here. Without
    # this the test passes on the status alone, and dropping end=True from
    # on_shipment_dispatched would go unnoticed.
    assert final.is_complete is True


def test_after_asset_runs_the_compensating_path():
    namespace, domain = _load("saga_after_closed.py", "_saga_after_failure_")

    # Over PAYMENT_LIMIT, so Payment raises PaymentFailed instead of confirming.
    statuses = _run_saga(namespace, domain, order_id="ORD-FAILED", total=900.0)

    assert statuses == ["reserving_stock", "awaiting_payment", "cancelled"]

    with domain.domain_context():
        final = _final_transition(domain, namespace["OrderFulfillmentPM"], "ORD-FAILED")

        # The failure terminal is marked end=True too, so the compensating path
        # closes the saga as well. PROCESS_MANAGER_UNCLOSED cannot catch a
        # missing end=True here, because the success terminal already clears it.
        assert final.is_complete is True

        # Both compensating commands ran: the reservation is released and the
        # order is cancelled.
        reservation = domain.repository_for(namespace["Inventory"]).get(
            final.state["reservation_id"]
        )
        assert reservation.status == "released"

        order = domain.repository_for(namespace["Order"]).get("ORD-FAILED")
        assert order.status == "cancelled"


def test_before_asset_runs_the_flow_without_closing_it():
    # The open before asset still reaches "fulfilled", so a reader who checks
    # only the status misses the absent ``end=True``.
    namespace, domain = _load("saga_before_unclosed.py", "_saga_before_run_")

    statuses = _run_saga(namespace, domain, order_id="ORD-OPEN", total=100.0)

    assert statuses == [
        "reserving_stock",
        "awaiting_payment",
        "shipping",
        "fulfilled",
    ]

    with domain.domain_context():
        final = _final_transition(domain, namespace["OrderFulfillmentPM"], "ORD-OPEN")

    # No handler is marked end=True and none calls mark_as_complete(), so the
    # instance stays open after the flow has run to its last step.
    assert final.is_complete is False


def test_before_asset_compensates_without_closing_either():
    # The before asset once lacked its failure terminal. It runs the after asset's
    # compensation and leaves the saga open. Neither terminal closes the saga, so
    # the diagnostic is about the markers alone.
    namespace, domain = _load("saga_before_unclosed.py", "_saga_before_failure_")

    # Over PAYMENT_LIMIT, so Payment raises PaymentFailed instead of confirming.
    statuses = _run_saga(namespace, domain, order_id="ORD-OPEN-FAIL", total=900.0)

    assert statuses == ["reserving_stock", "awaiting_payment", "cancelled"]

    with domain.domain_context():
        final = _final_transition(
            domain, namespace["OrderFulfillmentPM"], "ORD-OPEN-FAIL"
        )
        assert final.is_complete is False

        reservation = domain.repository_for(namespace["Inventory"]).get(
            final.state["reservation_id"]
        )
        assert reservation.status == "released"

        order = domain.repository_for(namespace["Order"]).get("ORD-OPEN-FAIL")
        assert order.status == "cancelled"


def _snapshot(domain: Domain) -> dict[str, list[dict[str, Any]]]:
    snapshot = {}
    for record in domain.registry.aggregates.values():
        items = domain.repository_for(record.cls)._dao.query.all().items
        snapshot[record.cls.__name__] = sorted(
            (item.to_dict() for item in items), key=lambda d: repr(sorted(d.items()))
        )
    return snapshot


def _stored_events(domain: Domain) -> list[BaseEvent]:
    messages = domain.event_store.read("$all")
    objects = [message.to_domain_object() for message in messages]
    return [obj for obj in objects if isinstance(obj, BaseEvent)]


@pytest.mark.parametrize(
    ("asset_name", "total", "last_status"),
    [
        ("saga_before_unclosed.py", 100.0, "fulfilled"),
        ("saga_before_unclosed.py", 900.0, "cancelled"),
        ("saga_after_closed.py", 100.0, "fulfilled"),
        ("saga_after_closed.py", 900.0, "cancelled"),
    ],
)
def test_redelivering_every_event_changes_nothing(
    asset_name: str, total: float, last_status: str
):
    # Events arrive at least once. A second delivery of the stored events, newest
    # first, adds no record and leaves the saga where it ended. The before asset
    # matters most, because its saga stays open and every repeated event reaches
    # a live instance.
    run_name = f"_saga_redelivery_{Path(asset_name).stem}_{int(total)}_"
    namespace, domain = _load(asset_name, run_name)
    pm_cls = namespace["OrderFulfillmentPM"]

    with domain.domain_context():
        _run_saga(namespace, domain, order_id="ORD-REPEAT", total=total)
        before = _snapshot(domain)
        # Read the events once, before redelivery: each delivery writes a new
        # saga transition, and those must stay out of the loop.
        events = _stored_events(domain)
        assert events, "the flow must have stored events"
        # One record per aggregate the flow reached. Shipping is reached only on
        # the success path.
        reached = {name for name, records in before.items() if records}
        assert {"Order", "Inventory", "Payment"} <= reached
        assert all(len(records) <= 1 for records in before.values())

        for event in reversed(events):
            dispatch_events_sync([event], domain.handlers_for)

        assert _snapshot(domain) == before
        assert _saga_statuses(domain, pm_cls, "ORD-REPEAT")[-1] == last_status


def _events_on(domain: Domain, aggregate_cls: type, order_id: str) -> list[Any]:
    stream = f"{aggregate_cls.meta_.stream_category}-{order_id}"
    return [message.to_domain_object() for message in domain.event_store.read(stream)]


@pytest.mark.parametrize(
    ("amount", "payment_event", "payment_status"),
    [(100.0, "PaymentConfirmed", "confirmed"), (900.0, "PaymentFailed", "failed")],
)
def test_each_create_command_twice_keeps_one_record_and_reports_again(
    amount: float, payment_event: str, payment_status: str
):
    # A repeated create command keeps the stored fields and raises the step's
    # event again. A saga that lost its own transition still gets its reply this
    # way. The repeated RequestPayment carries a different amount and charges
    # nothing. No PlaceOrder runs, so no saga instance reacts to the events.
    namespace, domain = _load("saga_after_closed.py", f"_saga_repeat_{int(amount)}_")
    order_id = "ORD-TWICE"
    commands = [
        (
            namespace["CreateReservation"](order_id=order_id),
            namespace["CreateReservation"](order_id=order_id),
        ),
        (
            namespace["RequestPayment"](order_id=order_id, amount=amount),
            namespace["RequestPayment"](order_id=order_id, amount=amount + 1000),
        ),
        (
            namespace["CreateShipment"](order_id=order_id),
            namespace["CreateShipment"](order_id=order_id),
        ),
    ]

    with domain.domain_context():
        for first, repeat in commands:
            domain.process(first)
            domain.process(repeat)

        for name in ("Inventory", "Payment", "Shipping"):
            records = domain.repository_for(namespace[name])._dao.query.all().items
            assert [record.order_id for record in records] == [order_id], name

        payment = domain.repository_for(namespace["Payment"]).get(order_id)
        assert payment.status == payment_status
        assert float(payment.amount) == amount

        expected = {
            "Inventory": ("StockReserved", {"reservation_id": order_id}),
            "Payment": (
                payment_event,
                {"payment_id": order_id}
                if payment_event == "PaymentConfirmed"
                else {"reason": "amount over the limit"},
            ),
            "Shipping": ("ShipmentDispatched", {"tracking_id": order_id}),
        }
        for name, (event_name, fields) in expected.items():
            events = _events_on(domain, namespace[name], order_id)
            assert [type(event).__name__ for event in events] == [event_name] * 2
            for event in events:
                assert event.order_id == order_id
                for field, value in fields.items():
                    assert getattr(event, field) == value, (name, field)


@pytest.mark.parametrize(
    "asset_name", ["saga_before_unclosed.py", "saga_after_closed.py"]
)
def test_a_repeated_place_order_changes_nothing(asset_name: str):
    # A second PlaceOrder finds the order and returns, so it neither raises nor
    # stores a second order or saga step.
    namespace, domain = _load(asset_name, f"_saga_place_twice_{Path(asset_name).stem}_")
    pm_cls = namespace["OrderFulfillmentPM"]

    with domain.domain_context():
        _run_saga(namespace, domain, order_id="ORD-PLACE", total=100.0)
        before = _snapshot(domain)
        statuses = _saga_statuses(domain, pm_cls, "ORD-PLACE")

        domain.process(
            namespace["PlaceOrder"](
                order_id="ORD-PLACE", customer_id="CUST-2", total=5.0
            )
        )

        assert _snapshot(domain) == before
        assert _saga_statuses(domain, pm_cls, "ORD-PLACE") == statuses


@pytest.mark.parametrize(
    "asset_name", ["saga_before_unclosed.py", "saga_after_closed.py"]
)
def test_two_orders_keep_one_record_each(asset_name: str):
    """Each create handler looks its record up by the order id, so a second order gets records of its own."""
    namespace, domain = _load(asset_name, f"_saga_two_orders_{Path(asset_name).stem}_")

    with domain.domain_context():
        _run_saga(namespace, domain, order_id="ORD-A", total=100.0)
        _run_saga(namespace, domain, order_id="ORD-B", total=100.0)

        snapshot = _snapshot(domain)
        for name in ("Order", "Inventory", "Payment", "Shipping"):
            ids = sorted(
                record.get("order_id", record.get("id")) for record in snapshot[name]
            )
            assert ids == ["ORD-A", "ORD-B"], name


# The steps whose command can already have run when the saga issues it, and
# the commands that ran before. A saga handler that fails after it issues its
# command loses its own transition, and the command's reply finds no saga.
# Processing the commands before PlaceOrder stands in for that first attempt.
LOST_TRANSITION_STEPS = {
    "on_order_placed": ["CreateReservation"],
    "on_stock_reserved": ["CreateReservation", "RequestPayment"],
    "on_payment_confirmed": ["CreateReservation", "RequestPayment", "CreateShipment"],
}


# The compensating path stops at payment, so it never reaches the shipment step.
LOST_TRANSITION_CASES = [
    (asset_name, step, total, last_status)
    for asset_name in ("saga_before_unclosed.py", "saga_after_closed.py")
    for step in sorted(LOST_TRANSITION_STEPS)
    for total, last_status in ((100.0, "fulfilled"), (900.0, "cancelled"))
    if not (total > 500.0 and step == "on_payment_confirmed")
]


@pytest.mark.parametrize(
    ("asset_name", "step", "total", "last_status"), LOST_TRANSITION_CASES
)
def test_a_saga_whose_command_already_ran_still_completes(
    asset_name: str, step: str, total: float, last_status: str
):
    # The saga issues a command that already ran. The repeat raises the step's
    # event again, so the saga gets its reply and ends.
    commands = LOST_TRANSITION_STEPS[step]
    run_name = f"_saga_lost_{Path(asset_name).stem}_{step}_{int(total)}_"
    namespace, domain = _load(asset_name, run_name)
    order_id = "ORD-LOST"
    arguments = {"RequestPayment": {"amount": total}}

    with domain.domain_context():
        for name in commands:
            domain.process(
                namespace[name](order_id=order_id, **arguments.get(name, {}))
            )

        statuses = _run_saga(namespace, domain, order_id=order_id, total=total)

    assert statuses[-1] == last_status


@pytest.mark.parametrize(
    "asset_name", ["saga_before_unclosed.py", "saga_after_closed.py"]
)
@pytest.mark.parametrize(
    ("total", "closing_step", "end_status"),
    [(100.0, "Shipping", "fulfilled"), (900.0, "Payment", "cancelled")],
)
def test_an_early_closing_event_still_ends_the_saga(
    asset_name: str, total: float, closing_step: str, end_status: str
):
    # A closing event can reach the saga before the step it follows, when the saga
    # lost the transitions in between. The framework closes an ``end=True`` saga
    # even after an early return from the handler. The closing handler therefore
    # still sets the end status, and on the failure path it compensates.
    run_name = f"_saga_early_{Path(asset_name).stem}_{closing_step}_"
    namespace, domain = _load(asset_name, run_name)
    pm_cls = namespace["OrderFulfillmentPM"]
    order_id = "ORD-EARLY"

    with domain.domain_context():
        # Start the saga but hold the CreateReservation it issues, so the saga
        # stays at "reserving_stock".
        domain.config["command_processing"] = "async"
        domain.process(
            namespace["PlaceOrder"](
                order_id=order_id, customer_id="CUST-1", total=total
            ),
            asynchronous=False,
        )
        domain.config["command_processing"] = "sync"
        assert _saga_statuses(domain, pm_cls, order_id) == ["reserving_stock"]

        # The reservation exists, but its StockReserved never reached the saga,
        # so the saga stored no reservation_id.
        inventory_repository = domain.repository_for(namespace["Inventory"])
        inventory_repository.add(namespace["Inventory"](order_id=order_id))

        if closing_step == "Payment":
            record = namespace["Payment"].charge(order_id, total)
        else:
            record = namespace["Shipping"].dispatch(order_id)
        domain.repository_for(namespace[closing_step]).add(record)

        assert _saga_statuses(domain, pm_cls, order_id)[-1] == end_status
        final = _final_transition(domain, pm_cls, order_id)
        assert final.is_complete is (asset_name == "saga_after_closed.py")

        order = domain.repository_for(namespace["Order"]).get(order_id)
        reservation = inventory_repository.get(order_id)
        if end_status == "cancelled":
            assert reservation.status == "released"
            assert order.status == "cancelled"
        else:
            assert reservation.status == "reserved"
            assert order.status == "placed"


def _strip_docstrings(function: ast.FunctionDef) -> ast.FunctionDef:
    body = function.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        function.body = body[1:] or [ast.Pass()]
    return function


def _skill_fragment_handlers() -> dict[str, ast.FunctionDef]:
    text = (PACK_ROOT / dx.SKILLS_DIR / "add-saga-flow" / "SKILL.md").read_text()
    blocks = re.findall(r"```python\n# fragment\n(.*?)```", text, flags=re.DOTALL)
    found = {}
    for block in blocks:
        for node in ast.parse(block).body:
            if isinstance(node, ast.FunctionDef):
                found[node.name] = node
    return found


def test_skill_fragments_match_the_after_asset():
    # SKILL.md shows the saga's handlers one step at a time. Each fragment must
    # be the asset's method, so a guard added to the asset reaches the page.
    fragments = _skill_fragment_handlers()
    assert sorted(fragments) == [
        "on_order_placed",
        "on_payment_failed",
        "on_shipment_dispatched",
        "on_stock_reserved",
    ]

    tree = ast.parse((ASSETS_DIR / "saga_after_closed.py").read_bytes())
    [pm] = [
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "OrderFulfillmentPM"
    ]
    methods = {node.name: node for node in pm.body if isinstance(node, ast.FunctionDef)}

    for name, fragment in fragments.items():
        assert ast.dump(_strip_docstrings(fragment)) == ast.dump(
            _strip_docstrings(methods[name])
        ), name
