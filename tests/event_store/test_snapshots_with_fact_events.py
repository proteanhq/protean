from uuid import uuid4

import pytest

from protean import Aggregate, Event
from protean.core.aggregate import apply
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Identifier, String
from protean.infra.event_store import _is_fact_stream_identifier


class PromoLaunched(Event, part_of="Promo"):
    promo_id: Identifier(required=True)
    name: String(required=True, max_length=50)


class Promo(Aggregate, event_sourced=True, fact_events=True):
    """A sales promotion, registered with fact events on."""

    promo_id: Identifier(identifier=True)
    name: String(max_length=50, required=True)

    @classmethod
    def launch(cls, promo_id, name):
        promo = cls(promo_id=promo_id, name=name)
        promo.raise_(PromoLaunched(promo_id=promo_id, name=name))
        return promo

    @apply
    def launched(self, event: PromoLaunched):
        self.promo_id = event.promo_id
        self.name = event.name


class CouponIssued(Event, part_of="Coupon"):
    coupon_id: Identifier(required=True)
    code: String(required=True, max_length=50)


class Coupon(Aggregate, event_sourced=True):
    """A discount coupon, registered with fact events off."""

    coupon_id: Identifier(identifier=True)
    code: String(max_length=50, required=True)

    @classmethod
    def issue(cls, coupon_id, code):
        coupon = cls(coupon_id=coupon_id, code=code)
        coupon.raise_(CouponIssued(coupon_id=coupon_id, code=code))
        return coupon

    @apply
    def issued(self, event: CouponIssued):
        self.coupon_id = event.coupon_id
        self.code = event.code


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Promo)
    test_domain.register(PromoLaunched)
    test_domain.register(Coupon)
    test_domain.register(CouponIssued)
    test_domain.init(traverse=False)


@pytest.mark.parametrize(
    "identifier,expected",
    [
        ("fact-abc123", True),
        ("fact-", True),
        ("abc123", False),
        ("factory-123", False),
        ("fact", False),
        ("", False),
    ],
)
def test_is_fact_stream_identifier(identifier, expected):
    assert _is_fact_stream_identifier(identifier) is expected


@pytest.mark.eventstore
def test_create_snapshots_handles_fact_events_aggregate(test_domain):
    # Bulk snapshotting skips the ``{category}-fact-{id}`` streams, because fact events
    # have no ``@apply`` handler.
    repo = test_domain.repository_for(Promo)
    ids = []
    for i in range(3):
        pid = str(uuid4())
        ids.append(pid)
        with UnitOfWork():
            repo.add(Promo.launch(promo_id=pid, name=f"Promo {i}"))

    # Without the skip, the ``-fact-`` streams raise ``IncorrectUsageError`` here.
    count = test_domain.create_snapshots(Promo)
    assert count == 3

    for pid in ids:
        snapshot = test_domain.event_store._adapter.get_last_stream_message(
            f"test::promo:snapshot-{pid}"
        )
        assert snapshot is not None


@pytest.mark.eventstore
def test_create_snapshots_keeps_fact_prefixed_id_without_fact_events(test_domain):
    # The fact-stream skip applies only with ``fact_events=True``, so a ``fact-``
    # identifier elsewhere still gets a snapshot.
    coupon_id = "fact-special-001"
    repo = test_domain.repository_for(Coupon)
    with UnitOfWork():
        repo.add(Coupon.issue(coupon_id=coupon_id, code="SAVE10"))

    count = test_domain.create_snapshots(Coupon)
    assert count == 1

    snapshot = test_domain.event_store._adapter.get_last_stream_message(
        f"test::coupon:snapshot-{coupon_id}"
    )
    assert snapshot is not None
