# --8<-- [start:current]
from protean import Aggregate, Domain, Event, Upcaster, ValueObject
from protean.fields import Identifier, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="Customers")


class Address(ValueObject):
    street = String()
    city = String()
    state = String()
    zip_code = String()


class Customer(Aggregate):
    customer_id = Identifier(identifier=True)


class CustomerRegistered(Event, part_of=Customer):
    __version__ = 3
    customer_id = Identifier(required=True)
    first_name = String(required=True)
    last_name = String()
    address = ValueObjectField(Address)


# --8<-- [end:current]


# --8<-- [start:split-name]
class UpcastCustomerRegisteredV1ToV2(
    Upcaster,
    event_type=CustomerRegistered,
    from_version=1,
    to_version=2,
):
    def upcast(self, data: dict) -> dict:
        full_name = data.pop("customer_name")
        parts = full_name.split(" ", 1)
        data["first_name"] = parts[0]
        data["last_name"] = parts[1] if len(parts) > 1 else ""
        return data


# --8<-- [end:split-name]


# --8<-- [start:nest-address]
class UpcastCustomerRegisteredV2ToV3(
    Upcaster,
    event_type=CustomerRegistered,
    from_version=2,
    to_version=3,
):
    def upcast(self, data: dict) -> dict:
        data["address"] = {
            "street": data.pop("street", ""),
            "city": data.pop("city", ""),
            "state": data.pop("state", ""),
            "zip_code": data.pop("zip_code", ""),
        }
        return data


# --8<-- [end:nest-address]

domain.init()
