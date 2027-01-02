import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from protean import Aggregate
from protean.exceptions import ValidationError
from protean.server import Engine
from protean.utils.globals import g
from tests.docs.support import load_example
from tests.shared import FrozenClock

pytestmark = pytest.mark.no_test_domain

BUILT_AT = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)

REQUEST = {
    "current_user": SimpleNamespace(id="u-123"),
    "tenant_id": "acme-corp",
    "client_ip": "10.0.0.1",
    "request_id": "req-1",
}
EVENT_EXTENSIONS = {
    "user_id": "u-123",
    "tenant_id": "acme-corp",
    "ip_address": "10.0.0.1",
}


@pytest.fixture
def enrichers():
    example = load_example("guides/domain-behavior/message-enrichment/001/domain.py")
    return example


def test_event_enrichers_add_the_request_context(enrichers, capsys):
    with enrichers.domain.domain_context(**REQUEST):
        enrichers.show_extensions(enrichers.User(email="jane@example.com"))

    assert capsys.readouterr().out.strip() == str(EVENT_EXTENSIONS)


def test_event_enrichers_fall_back_when_there_is_no_request(enrichers):
    with enrichers.domain.domain_context():
        user = enrichers.User(email="jane@example.com")
        user.register()

    assert user._events[0]._metadata.extensions == {
        "user_id": "system",
        "tenant_id": None,
        "ip_address": None,
    }


def test_extensions_survive_serialization(enrichers, capsys):
    with enrichers.domain.domain_context(**REQUEST):
        user = enrichers.User(email="jane@example.com")
        user.register()
        enrichers.round_trip(user._events[0])

    assert capsys.readouterr().out.splitlines() == [str(EVENT_EXTENSIONS)] * 2


def test_command_enrichers_add_the_request_context(enrichers):
    with enrichers.domain.domain_context(**REQUEST):
        enrichers.domain.process(
            enrichers.RegisterUser(user_id="x1", email="jane@example.com"),
            asynchronous=False,
        )
        stored = enrichers.domain.event_store.read_last_message(
            f"{enrichers.User.meta_.stream_category}:command-x1"
        )

    assert stored.metadata.extensions == {
        "request_id": "req-1",
        "ip_address": "10.0.0.1",
    }


def test_later_enrichers_win_on_a_shared_key():
    example = load_example("guides/domain-behavior/message-enrichment/002/domain.py")

    with example.domain.domain_context():
        account = example.Account()
        account.open()

    assert account._events[0]._metadata.extensions == {
        "source": "tenant-enricher",
        "user_id": "u-123",
        "tenant_id": "t-456",
    }


def test_the_displayed_enricher_test_passes(enrichers):
    enrichers.test_events_carry_the_tenant()


@pytest.fixture
def placed_order():
    example = load_example("guides/domain-behavior/message-enrichment/004/domain.py")
    with example.domain.domain_context():
        g.tenant_id = "acme"
        g.user_id = "user-42"
        g.request_id = "req-1"
        example.domain.repository_for(example.Inventory).add(
            example.Inventory(product_id="prod-1")
        )
        order = example.Order(items=[{"product_id": "prod-1", "quantity": 2}])
        order.place()
        example.domain.repository_for(example.Order).add(order)
        [message] = example.domain.event_store.read(f"saasapp::order-{order.order_id}")
        yield example, order, message


def _handle(example, handler_cls, message):
    engine = Engine(domain=example.domain, test_mode=True)
    assert asyncio.run(engine.handle_message(handler_cls, message)) is True


def test_the_stored_event_carries_the_enriched_extensions(placed_order):
    _, _, message = placed_order

    assert message.metadata.extensions == {
        "tenant_id": "acme",
        "user_id": "user-42",
        "request_id": "req-1",
    }
    assert "tenant_id" not in message.data


def test_the_inventory_handler_reserves_stock_for_the_tenant(placed_order):
    example, order, message = placed_order

    _handle(example, example.InventoryEventHandler, message)

    inventory = example.domain.repository_for(example.Inventory).get("prod-1")
    assert inventory.reservations == [
        {"order_id": order.order_id, "quantity": 2, "tenant_id": "acme"}
    ]
    assert example.InventoryEventHandler.meta_.stream_category == "saasapp::order"


def test_the_audit_projector_records_who_placed_the_order(placed_order):
    example, order, message = placed_order

    _handle(example, example.OrderAuditProjector, message)

    audit = example.domain.repository_for(example.OrderAuditProjection).get(
        order.order_id
    )
    assert (audit.action, audit.performed_by, audit.request_id, audit.tenant_id) == (
        "placed",
        "user-42",
        "req-1",
        "acme",
    )
    assert audit.timestamp == message.metadata.headers.time


def test_the_audit_projector_records_unknown_when_no_user_is_set(placed_order):
    example, _, _ = placed_order
    with example.domain.domain_context():
        order = example.Order(items=[{"product_id": "prod-1", "quantity": 1}])
        order.place()
        example.domain.repository_for(example.Order).add(order)
        [message] = example.domain.event_store.read(f"saasapp::order-{order.order_id}")
        _handle(example, example.OrderAuditProjector, message)

        audit = example.domain.repository_for(example.OrderAuditProjection).get(
            order.order_id
        )
    assert message.metadata.extensions["user_id"] is None
    assert audit.performed_by == "unknown"


def test_a_repeated_event_reserves_the_stock_again(placed_order):
    example, _, message = placed_order

    _handle(example, example.InventoryEventHandler, message)
    _handle(example, example.InventoryEventHandler, message)

    inventory = example.domain.repository_for(example.Inventory).get("prod-1")
    assert len(inventory.reservations) == 2


def test_a_repeated_event_makes_the_audit_projector_raise(placed_order):
    example, _, message = placed_order
    _handle(example, example.OrderAuditProjector, message)

    g.message_in_context = message
    with pytest.raises(ValidationError, match="already present"):
        example.OrderAuditProjector._handle(message)


@pytest.fixture
def audited():
    module = load_example("guides/domain-behavior/message-enrichment/003/domain.py")
    with module.domain.domain_context():
        yield module


def test_an_unsaved_article_has_no_audit_values(audited):
    audited.domain.clock = FrozenClock(BUILT_AT)
    article = audited.Article(title="Draft", body="...")

    assert article.created_at == BUILT_AT
    assert article.updated_at == BUILT_AT
    assert article.created_by is None
    assert article.updated_by is None


def test_saving_in_a_context_stamps_the_acting_user(audited):
    audited.publish_hello()

    articles = audited.domain.repository_for(audited.Article).query.all().items
    assert len(articles) == 1
    (article,) = articles
    assert article.title == "Hello"
    assert article.created_by == "alice"
    assert article.updated_by == "alice"
    assert article.created_at is not None
    assert article.updated_at is not None


def test_create_stamps_both_timestamps_and_users(audited):
    stored, _ = audited.create_then_update()

    assert stored.title == "Draft"
    assert stored.created_at is not None
    assert stored.updated_at is not None
    assert stored.created_by == "alice"
    assert stored.updated_by == "alice"


def test_update_keeps_the_creation_values_and_refreshes_the_update_values(audited):
    stored, final = audited.create_then_update()

    assert final.title == "Published"
    assert final.created_at == stored.created_at
    assert final.created_by == "alice"
    assert final.updated_at > stored.updated_at
    assert final.updated_by == "bob"


def test_saving_without_a_user_leaves_the_audit_users_empty(audited):
    repo = audited.domain.repository_for(audited.Article)
    article = audited.Article(title="Anonymous", body="...")
    repo.add(article)

    stored = repo.get(article.article_id)
    assert stored.created_by is None
    assert stored.updated_by is None
    assert stored.created_at is not None


def test_a_later_update_does_not_claim_an_anonymous_create(audited):
    repo = audited.domain.repository_for(audited.Article)
    article = audited.Article(title="Anonymous", body="...")
    repo.add(article)

    with audited.domain.domain_context(current_user="bob"):
        repo = audited.domain.repository_for(audited.Article)
        stored = repo.get(article.article_id)
        stored.title = "Edited"
        repo.add(stored)

    final = audited.domain.repository_for(audited.Article).get(article.article_id)
    assert final.created_by is None
    assert final.updated_by == "bob"


def test_a_save_with_no_change_keeps_the_update_values(audited):
    _, final = audited.create_then_update()

    with audited.domain.domain_context(current_user="carol"):
        repo = audited.domain.repository_for(audited.Article)
        repo.add(repo.get(final.article_id))
        stored = repo.get(final.article_id)

    assert stored.updated_by == "bob"
    assert stored.updated_at == final.updated_at


def test_the_enricher_skips_an_aggregate_without_audit_fields(audited):
    class Note(Aggregate):
        text: str

    audited.domain.register(Note)
    audited.domain.init(traverse=False)
    note = Note(text="No audit fields")

    audited.stamp_audit_user(note)

    assert not hasattr(note, "updated_by")
