import importlib.util
import sys
from pathlib import Path


def _load_domain(folder: str):
    """Run ``<folder>/domain.py`` beside this file, entered in ``sys.modules`` first."""
    name = f"multi_domain_applications_001_{folder}"
    path = Path(__file__).parent / folder / "domain.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"No module at {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


identity = _load_domain("identity")
catalogue = _load_domain("catalogue")
fulfillment = _load_domain("fulfillment")

identity_domain = identity.identity_domain
catalogue_domain = catalogue.catalogue_domain
fulfillment_domain = fulfillment.fulfillment_domain
CustomerRegistered = fulfillment.CustomerRegistered
CustomerSyncHandler = fulfillment.CustomerSyncHandler
Recipient = fulfillment.Recipient


# --8<-- [start:fastapi-lifespan]
# my_app/api/app.py
from contextlib import asynccontextmanager

from fastapi import FastAPI

# Also import identity_domain, catalogue_domain and fulfillment_domain
# from my_app.identity, my_app.catalogue and my_app.fulfillment.


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialized = []
    try:
        # Initialize all domains at startup
        for d in [identity_domain, catalogue_domain, fulfillment_domain]:
            d.init()
            initialized.append(d)
            with d.domain_context():
                d.setup_database()
        yield
    finally:
        # Close only the domains whose init() finished, in reverse order
        for d in reversed(initialized):
            d.close()


app = FastAPI(lifespan=lifespan)
# --8<-- [end:fastapi-lifespan]

# --8<-- [start:fastapi-app]
from protean import current_domain
from protean.integrations.fastapi import (
    DomainContextMiddleware,
    register_exception_handlers,
)

app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={
        "/customers": identity_domain,
        "/products": catalogue_domain,
        "/shipments": fulfillment_domain,
    },
)
register_exception_handlers(app)


@app.post("/customers", status_code=201)
async def register_customer(payload: dict) -> dict:
    return {"domain": current_domain.name}


@app.get("/products")
async def list_products() -> dict:
    return {"domain": current_domain.name}


# --8<-- [end:fastapi-app]


# --8<-- [start:fixtures]
import pytest

from protean.integrations.pytest import DomainFixture

# Also import identity_domain and fulfillment_domain
# from my_app.identity and my_app.fulfillment.


@pytest.fixture(scope="session")
def identity_fixture():
    identity_domain.config["command_processing"] = "sync"
    identity_domain.config["event_processing"] = "sync"
    fixture = DomainFixture(identity_domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


@pytest.fixture(scope="session")
def fulfillment_fixture():
    fulfillment_domain.config["command_processing"] = "sync"
    fulfillment_domain.config["event_processing"] = "sync"
    fixture = DomainFixture(fulfillment_domain)
    fixture.setup()
    yield fixture
    fixture.teardown()


# --8<-- [end:fixtures]


# --8<-- [start:cross-domain-test]
def test_customer_registration_creates_recipient(fulfillment_fixture):
    with fulfillment_fixture.domain_context():
        # The event the identity domain publishes, as fulfillment defines it
        event = CustomerRegistered(customer_id="cust-1", name="Alice")
        CustomerSyncHandler().on_registered(event)

        repo = fulfillment_domain.repository_for(Recipient)
        recipients = repo.query.filter(name="Alice").all()
        assert recipients.total == 1
        assert recipients.first.customer_id == "cust-1"


# --8<-- [end:cross-domain-test]


# --8<-- [start:api-tests]
from fastapi.testclient import TestClient

# Also import app from my_app.api.app.


@pytest.fixture
def client():
    return TestClient(app)


def test_customer_endpoint_uses_identity_domain(client):
    response = client.post("/customers", json={"name": "Alice"})
    assert response.status_code == 201
    assert response.json() == {"domain": "Identity"}


def test_product_endpoint_uses_catalogue_domain(client):
    response = client.get("/products")
    assert response.status_code == 200
    assert response.json() == {"domain": "Catalogue"}


# --8<-- [end:api-tests]
