import httpx

from protean import Aggregate, Domain, Event, EventHandler, current_domain, handle
from protean.fields import Identifier, String

domain = Domain(name="Customers")
domain.config["event_processing"] = "sync"


# --8<-- [start:customer]
VALIDATOR_URL = "https://address-validator.example.com/normalize"


class AddressSubmitted(Event, part_of="Customer"):
    customer_id: Identifier(required=True)
    raw_address: String(required=True)


class Customer(Aggregate):
    customer_id: Identifier(identifier=True)
    address: String()

    def submit_address(self, raw_address):
        self.raise_(
            AddressSubmitted(customer_id=self.customer_id, raw_address=raw_address)
        )

    def set_address(self, normalized):
        self.address = normalized


# --8<-- [end:customer]


# --8<-- [start:normalize]
class CustomerAddressHandler(EventHandler, part_of=Customer):
    @handle(AddressSubmitted)
    def normalize_and_store(self, event):
        # The call comes first, so the transaction opens at repo.get, after it returns.
        result = httpx.post(VALIDATOR_URL, json={"address": event.raw_address}).json()

        repo = current_domain.repository_for(Customer)
        customer = repo.get(event.customer_id)
        customer.set_address(result["normalized"])
        repo.add(customer)


# --8<-- [end:normalize]

domain.init()
