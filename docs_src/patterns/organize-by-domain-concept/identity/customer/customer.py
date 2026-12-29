# --8<-- [start:customer]
from protean.exceptions import ObjectNotFoundError
from identity import domain

from protean import Aggregate, Entity
from protean.fields import field


class Address(Entity, part_of="Customer"):
    street: str
    city: str


domain.register(Address)


class Customer(Aggregate):
    name: str
    addresses: list[Address] = field(default_factory=list)
    default_address_id: str | None = None

    def add_address(self, street, city):
        self.addresses.append(Address(street=street, city=city))

    def remove_address(self, address_id):
        address = next((c for c in self.addresses if c.id == address_id), None)
        if address is None:
            raise ObjectNotFoundError("No linked entities matching criteria found")
        self.addresses.remove(address)
        if self.default_address_id == address_id:
            self.default_address_id = None

    def set_default_address(self, address_id):
        self.get_one_from_addresses(id=address_id)
        self.default_address_id = address_id


domain.register(Customer)


# --8<-- [end:customer]
