# --8<-- [start:customer]
from identity import domain
from identity.identities import AddressId, CustomerId

from protean import Aggregate, Entity
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto, field


class Address(Entity, part_of="Customer"):
    address_id: AddressId = auto(identifier=True)
    street: str
    city: str


domain.register(Address)


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str
    addresses: list[Address] = field(default_factory=list)
    default_address_id: AddressId | None = None

    def add_address(self, street, city):
        self.addresses.append(Address(street=street, city=city))

    def remove_address(self, address_id):
        address = next((c for c in self.addresses if c.address_id == address_id), None)
        if address is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        self.addresses.remove(address)
        if self.default_address_id == address_id:
            self.default_address_id = None

    def set_default_address(self, address_id):
        if not any(address.address_id == address_id for address in self.addresses):
            raise ObjectNotFoundError("No linked entities matching criteria found")
        self.default_address_id = address_id


domain.register(Customer)


# --8<-- [end:customer]
