"""Fixture: @domain.entity injects BaseEntity methods and auto-id."""

from protean.domain import Domain
from protean.fields import Identifier, String

domain = Domain(__file__, "TestDomain")


@domain.entity
class Address:
    street = String(required=True)


addr = Address(street="Main St")  # type: ignore[call-arg]
reveal_type(addr.id)  # E: Revealed type is "builtins.str"
reveal_type(
    addr.to_dict
)  # E: Revealed type is "def () -> builtins.dict[builtins.str, Any]"
addr._events  # Should not error — attribute from BaseEntity


# An abstract entity registered with a decorator still gets ``id`` at runtime.
@domain.entity(abstract=True)
class Located:
    street = String()


reveal_type(Located.id)  # E: Revealed type is "builtins.str"


# At runtime the annotation-only identifier is the only identity, so no ``id``.
@domain.entity
class Parcel:
    barcode: Identifier(identifier=True)


parcel = Parcel(barcode="1")
reveal_type(parcel.id)  # E: Revealed type is "Any"
Parcel(barcode="1", id="extra")  # E: Unexpected keyword argument "id"  [call-arg]
