from unittest.mock import patch

import pytest
import redis
from fastapi.testclient import TestClient

from protean.adapters.broker.redis import RedisBroker
from protean.adapters.database.elasticsearch import ESDatabase
from protean.domain.context import has_domain_context
from protean.exceptions import ConfigurationError
from protean.infra import registry
from protean.utils import DomainObjects
from protean.utils.globals import current_domain
from tests.docs.support import DOCS_SRC, domain_from_config, load_example
from tests.support.lifespan import empty_with_blocks, lifespan_yields

pytestmark = pytest.mark.no_test_domain

AGGREGATE = (DomainObjects.AGGREGATE,)

APP = "guides/multi-domain-applications/001/app.py"


@pytest.fixture
def example():
    # The app's lifespan initializes the domains. A test that runs no lifespan
    # initializes them here, and a second ``init()`` in the lifespan is allowed.
    module = load_example("guides/multi-domain-applications/001/app.py")
    for domain in (
        module.identity_domain,
        module.catalogue_domain,
        module.fulfillment_domain,
    ):
        domain.init()
    return module


def _aggregates(domain):
    return {record.cls for record in domain.registry.aggregates.values()}


def test_each_domain_file_gives_its_domain_only_its_own_aggregates():
    identity = load_example("guides/multi-domain-applications/001/identity/domain.py")
    catalogue = load_example("guides/multi-domain-applications/001/catalogue/domain.py")
    fulfillment = load_example(
        "guides/multi-domain-applications/001/fulfillment/domain.py"
    )
    for domain in (
        identity.identity_domain,
        catalogue.catalogue_domain,
        fulfillment.fulfillment_domain,
    ):
        domain.init()

    assert _aggregates(identity.identity_domain) == {identity.Customer}
    assert _aggregates(catalogue.catalogue_domain) == set()
    assert _aggregates(fulfillment.fulfillment_domain) == {
        fulfillment.Order,
        fulfillment.Shipment,
        fulfillment.Recipient,
    }


def run_page_fixture(fixture):
    """Run a session fixture from the page as a generator: set up, yield, tear down."""
    steps = fixture.__wrapped__()
    yield next(steps)
    with pytest.raises(StopIteration):
        next(steps)


@pytest.fixture
def identity_fixture(example):
    yield from run_page_fixture(example.identity_fixture)


@pytest.fixture
def fulfillment_fixture(example):
    yield from run_page_fixture(example.fulfillment_fixture)


def test_each_domain_has_its_own_name(example):
    assert example.identity_domain.name == "Identity"
    assert example.catalogue_domain.name == "Catalogue"
    assert example.fulfillment_domain.name == "Fulfillment"


def test_each_domain_resolves_its_own_aggregate(example):
    with example.identity_domain.domain_context():
        assert (
            current_domain.fetch_element_cls_from_registry("Customer", AGGREGATE)
            is example.identity.Customer
        )

    with example.fulfillment_domain.domain_context():
        assert (
            current_domain.fetch_element_cls_from_registry("Recipient", AGGREGATE)
            is example.Recipient
        )


def test_a_domain_does_not_find_another_domains_aggregate(example):
    with (
        example.fulfillment_domain.domain_context(),
        pytest.raises(ConfigurationError),
    ):
        current_domain.fetch_element_cls_from_registry("Customer", AGGREGATE)

    with (
        example.identity_domain.domain_context(),
        pytest.raises(ConfigurationError),
    ):
        current_domain.fetch_element_cls_from_registry("Recipient", AGGREGATE)

    with (
        example.catalogue_domain.domain_context(),
        pytest.raises(ConfigurationError),
    ):
        current_domain.fetch_element_cls_from_registry("Customer", AGGREGATE)


def test_the_middleware_activates_the_domain_for_each_url_prefix(example):
    def active_domain() -> dict:
        if not has_domain_context():
            return {"domain": None}
        return {"domain": current_domain.name}

    for path in ("/customers", "/products", "/shipments", "/health"):
        example.app.get(path)(active_domain)

    client = TestClient(example.app)

    assert client.get("/customers").json() == {"domain": "Identity"}
    assert client.get("/products").json() == {"domain": "Catalogue"}
    assert client.get("/shipments").json() == {"domain": "Fulfillment"}
    assert client.get("/health").json() == {"domain": None}


def test_external_events_carry_the_shared_type_string(example):
    assert example.fulfillment.PaymentReceived.__type__ == "Billing.PaymentReceived.v1"
    assert example.fulfillment.StockReserved.__type__ == "Inventory.StockReserved.v1"
    assert (
        example.fulfillment.StockUnavailable.__type__ == "Inventory.StockUnavailable.v1"
    )


def test_the_sync_handler_stores_a_local_recipient_with_the_correlation_id(example):
    with example.fulfillment_domain.domain_context():
        event = example.CustomerRegistered(customer_id="cust-1", name="Alice")
        example.CustomerSyncHandler().on_registered(event)

        recipient = current_domain.repository_for(example.Recipient).find_by(
            customer_id="cust-1"
        )

    assert recipient.name == "Alice"
    assert recipient.delivery_address is None


def test_fact_events_add_a_fact_event_for_customer():
    example = load_example("guides/multi-domain-applications/002/domain.py")

    assert example.Customer.meta_.fact_events is True
    assert [
        name.rsplit(".", 1)[-1] for name in example.identity_domain.registry.events
    ] == ["CustomerFactEvent"]


def test_the_page_fixtures_set_up_each_domain_in_sync_mode(
    example, identity_fixture, fulfillment_fixture
):
    assert identity_fixture.domain is example.identity_domain
    assert fulfillment_fixture.domain is example.fulfillment_domain
    for fixture in (identity_fixture, fulfillment_fixture):
        assert fixture.domain.config["command_processing"] == "sync"
        assert fixture.domain.config["event_processing"] == "sync"


def test_the_cross_domain_test_on_the_page_passes(example, fulfillment_fixture):
    example.test_customer_registration_creates_recipient(fulfillment_fixture)


def test_the_api_tests_on_the_page_pass(example):
    client = TestClient(example.app)

    example.test_customer_endpoint_uses_identity_domain(client)
    example.test_product_endpoint_uses_catalogue_domain(client)


def test_the_lifespan_initializes_every_domain_before_serving(example):
    with TestClient(example.app) as client:
        response = client.post("/customers", json={"name": "Alice"})

    assert response.json() == {"domain": "Identity"}


def test_the_lifespan_closes_every_domain_in_reverse_order_on_shutdown(example):
    domains = [
        example.identity_domain,
        example.catalogue_domain,
        example.fulfillment_domain,
    ]
    closed = []
    patches = []
    for d in domains:

        def recording_close(d=d, original=d.close):
            closed.append(d.name)
            original()

        patches.append(patch.object(d, "close", side_effect=recording_close))

    with patches[0], patches[1], patches[2]:
        with TestClient(example.app):
            assert closed == []

    assert closed == ["Fulfillment", "Catalogue", "Identity"]


def test_the_lifespan_yield_sits_in_a_try_that_closes_the_domains():
    path = DOCS_SRC / APP

    source = path.read_text(encoding="utf-8")
    yields = lifespan_yields(source)

    assert yields
    assert all(closed for _, closed in yields), yields
    assert empty_with_blocks(source) == []


def test_the_subscriber_translates_the_payload_into_a_stored_recipient(example):
    example.fulfillment_domain.config["command_processing"] = "sync"

    with example.fulfillment_domain.domain_context():
        example.fulfillment.CustomerEventSubscriber()(
            {
                "type": "CustomerRegistered",
                "customer_id": "cust-9",
                "full_name": "Ada Lovelace",
                "shipping_address": "12 St James's Square",
            }
        )
        recipient = current_domain.repository_for(example.Recipient).find_by(
            customer_id="cust-9"
        )

    assert recipient.name == "Ada Lovelace"
    assert recipient.delivery_address == "12 St James's Square"


def test_the_subscriber_ignores_other_payload_types(example):
    example.fulfillment_domain.config["command_processing"] = "sync"

    with example.fulfillment_domain.domain_context():
        example.fulfillment.CustomerEventSubscriber()(
            {"type": "CustomerDeleted", "customer_id": "cust-9"}
        )
        stored = current_domain.repository_for(example.Recipient).query.all()

    assert stored.total == 0


def _pm_state(example, order_id):
    stream = (
        f"{example.fulfillment.OrderFulfillmentPM.meta_.stream_category}-{order_id}"
    )
    transitions = example.fulfillment_domain.event_store.read(stream)
    assert transitions
    return transitions[-1].to_domain_object()


def test_the_process_manager_completes_after_payment_and_stock(example):
    pm = example.fulfillment.OrderFulfillmentPM
    with example.fulfillment_domain.domain_context():
        pm._handle(example.fulfillment.OrderPlaced(order_id="ord-1"))
        pm._handle(
            example.fulfillment.PaymentReceived(payment_id="pay-1", order_id="ord-1")
        )
        pm._handle(
            example.fulfillment.StockReserved(
                order_id="ord-1", inventory_item_id="inv-1"
            )
        )
        # A completed process ignores later events.
        pm._handle(
            example.fulfillment.StockUnavailable(
                order_id="ord-1", inventory_item_id="inv-1"
            )
        )
        final = _pm_state(example, "ord-1")

    assert final.state["status"] == "completed"
    assert final.is_complete is True


def test_the_process_manager_ends_when_stock_is_unavailable(example):
    pm = example.fulfillment.OrderFulfillmentPM
    with example.fulfillment_domain.domain_context():
        pm._handle(example.fulfillment.OrderPlaced(order_id="ord-2"))
        pm._handle(
            example.fulfillment.StockUnavailable(
                order_id="ord-2", inventory_item_id="inv-1"
            )
        )
        # The process has ended, so a late payment does not move it on.
        pm._handle(
            example.fulfillment.PaymentReceived(payment_id="pay-2", order_id="ord-2")
        )
        final = _pm_state(example, "ord-2")

    assert final.state["status"] == "stock_unavailable"
    assert final.is_complete is True


def test_the_process_manager_waits_for_payment_before_stock(example):
    pm = example.fulfillment.OrderFulfillmentPM
    with example.fulfillment_domain.domain_context():
        pm._handle(example.fulfillment.OrderPlaced(order_id="ord-3"))
        pm._handle(
            example.fulfillment.StockReserved(
                order_id="ord-3", inventory_item_id="inv-1"
            )
        )
        final = _pm_state(example, "ord-3")

    assert final.state["status"] == "awaiting_payment"
    assert final.is_complete is False


CATALOGUE = "guides/multi-domain-applications/catalogue.toml"


@pytest.mark.elasticsearch
def test_catalogue_domain_stores_in_elasticsearch(tmp_path):
    # Built without domain.init(), which would ping localhost:9200.
    domain = domain_from_config(CATALOGUE, tmp_path, name="Catalogue")
    conn_info = dict(domain.config["databases"]["default"])

    provider = registry.databases.get(conn_info["provider"])(
        "default", domain, conn_info
    )

    assert type(provider) is ESDatabase
    nodes = provider._client.transport.node_pool.all()
    assert [node.base_url for node in nodes] == ["http://localhost:9200"]


def test_catalogue_domain_uses_its_own_redis_database(tmp_path):
    domain = domain_from_config(CATALOGUE, tmp_path, name="Catalogue")
    broker = domain.config["brokers"]["default"]

    assert registry.brokers.get(broker["provider"]) is RedisBroker
    # The broker builds its connection pool from this URI.
    pool = redis.ConnectionPool.from_url(broker["URI"])
    assert pool.connection_kwargs["db"] == 1
