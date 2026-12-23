# --8<-- [start:process_manager]
from ordering_es import (
    OrderConfirmed,
    OrderCreated,
    OrderSummary,
    PaymentFailed,
    PaymentPending,
    PaymentTracking,
)

from protean.testing import given


def test_payment_tracking_waits_for_the_payment():
    tracking = given(
        PaymentTracking,
        OrderConfirmed(order_id="o1"),
        PaymentPending(order_id="o1", payment_id="pay-1"),
    )

    assert tracking.status == "payment_pending"
    assert tracking.transition_count == 2
    assert not tracking.is_complete


def test_payment_tracking_ends_when_the_payment_fails():
    tracking = given(
        PaymentTracking,
        OrderConfirmed(order_id="o1"),
        PaymentFailed(order_id="o1", payment_id="pay-1"),
    )

    assert tracking.status == "failed"
    assert tracking.is_complete


# --8<-- [end:process_manager]


# --8<-- [start:projection]
def test_the_summary_follows_the_order():
    summary = given(
        OrderCreated(order_id="o1", customer="Alice", amount=99.99),
        OrderConfirmed(order_id="o1"),
    ).then(OrderSummary, order_id="o1")

    assert summary.found
    summary.has(customer="Alice", status="CONFIRMED")


def test_an_unknown_order_has_no_summary():
    summary = given(
        OrderCreated(order_id="o1", customer="Alice", amount=99.99),
    ).then(OrderSummary, order_id="o2")

    assert summary.not_found


# --8<-- [end:projection]
