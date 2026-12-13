"""An idempotent projector's broker messages survive a failed send (ADR-0017)."""

from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector, on
from protean.exceptions import TransactionError
from protean.fields import Identifier, Integer, String
from protean.utils import fqn
from protean.utils.eventing import (
    DomainMeta,
    Message,
    MessageEnvelope,
    MessageHeaders,
    Metadata,
)
from protean.utils.globals import current_domain

OUT = "out"


class Product(BaseAggregate):
    name = String()


class ReviewApproved(BaseEvent):
    product_id = Identifier()


class ProductStats(BaseProjection):
    product_id = Identifier(identifier=True)
    total_reviews = Integer(default=0)


class AnnouncingProjector(BaseProjector):
    """Store the product's stats and announce the review on a broker."""

    calls: list[str] = []

    @on(ReviewApproved)
    def on_review_approved(self, event: ReviewApproved) -> None:
        type(self).calls.append(event.product_id)
        current_domain.repository_for(ProductStats).add(
            ProductStats(product_id=event.product_id, total_reviews=1)
        )
        current_domain.brokers["default"].publish(OUT, {"n": 1})


def _review_message(product_id: str) -> Message:
    event = ReviewApproved(product_id=product_id)
    headers = MessageHeaders(
        id=f"test::product-{product_id}-0",
        type=ReviewApproved.__type__,
        stream=f"test::product-{product_id}",
    )
    metadata = Metadata(
        headers=headers,
        envelope=MessageEnvelope.build(event.payload),
        domain=DomainMeta(
            fqn=fqn(ReviewApproved),
            kind="EVENT",
            stream_category="test::product",
            version=1,
        ),
    )
    return Message(data=event.payload, metadata=metadata)


@pytest.fixture(autouse=True)
def _register(test_domain):
    AnnouncingProjector.calls = []
    test_domain.register(Product)
    test_domain.register(ReviewApproved, part_of=Product)
    test_domain.register(ProductStats)
    test_domain.register(
        AnnouncingProjector,
        projector_for=ProductStats,
        aggregates=[Product],
        idempotent=True,
    )
    test_domain.init(traverse=False)
    # The ``db`` fixture creates the tables before the registration.
    test_domain.setup_database()


@pytest.mark.database
class TestProjectorUnsentMessages:
    def test_a_failed_send_is_sent_on_the_redelivery(self, test_domain, monkeypatch):
        adapter = test_domain.brokers["default"]._adapter
        send = adapter.publish
        failures = {"left": 1}

        def publish(stream, message):
            if failures["left"]:
                failures["left"] -= 1
                raise RuntimeError("broker down")
            return send(stream, message)

        monkeypatch.setattr(adapter, "publish", publish)
        product_id = str(uuid4())
        message = _review_message(product_id)

        with pytest.raises(TransactionError):
            AnnouncingProjector._handle(message)
        AnnouncingProjector._handle(message)

        sent = [m.payload for m in adapter.read(OUT, "check", 100)]
        assert sent == [{"n": 1}]
        assert AnnouncingProjector.calls == [product_id]
        repo = test_domain._get_processed_message_repo("default")
        marker = repo.find_marker(
            f"test::product-{product_id}-0",
            fqn(AnnouncingProjector.on_review_approved),
        )
        assert marker is not None
        assert marker.unsent_messages is None
