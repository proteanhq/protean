from protean import Domain
from protean.fields import Identifier, Reference, String, ValueObject

d = Domain()
FULL_NAME = "full_name"
OPTIONS = {"schema_name": "agents"}
ABSTRACT = bool(d)


@d.aggregate
class Unique:
    email = String(unique=True, referenced_as="email_addr")


@d.aggregate
class Constant:
    constant = String(referenced_as=FULL_NAME)


@d.aggregate
class Buyer:
    buyer_id = Identifier(identifier=True, referenced_as="buyer_key")
    name = String()


@d.entity(part_of=Buyer)
class Order:
    buyer = Reference(Buyer, unique=True)


class Mixin:
    mixed = String(referenced_as="mixed_name")


@d.aggregate(abstract=ABSTRACT)
class Maybe:
    maybe = String(referenced_as="maybe_name")


@d.aggregate(abstract=True)
class Base:
    base = String(referenced_as="base_name")


@d.value_object
class Address:
    city = String(referenced_as="town")


@d.aggregate
class Supplier:
    home = ValueObject("Address")
    away = ValueObject("elsewhere.Address")


@d.value_object
class Price:
    amount = String(referenced_as="price_amount")


prices = [ValueObject(Price)]


@d.value_object
class Weight:
    grams = String(referenced_as="weight_grams")


@d.aggregate(abstract=True)
class Parcel:
    weight = ValueObject(Weight)


@d.value_object
class Height:
    metres = String(referenced_as="height_metres")


@d.aggregate(abstract=ABSTRACT)
class Box:
    height = ValueObject(Height)


class Twice:
    pass


@d.aggregate
class Twice:  # noqa: F811
    twice = String(referenced_as="twice_name")


class Outer:
    @d.aggregate
    class Inner:
        inner = String(referenced_as="inner_name")


@d.aggregate(**OPTIONS)
class Agent:
    agent = String(referenced_as="agent_name")


@d.projection(cache="default")
class Cached:
    key = Identifier(identifier=True)
    cached = String(referenced_as="cached_name")


@d.aggregate
class Reserved:
    dashed = String(referenced_as="-dashed")
    version = String(referenced_as="_version")


@d.aggregate
class Shared:
    first = String(referenced_as="same")
    second = String(referenced_as="same")
    third = String(referenced_as="plain")
    plain = String()


@d.aggregate(database=FULL_NAME)
class Elsewhere:
    placed = String(referenced_as="placed_name")


@d.entity(part_of="Nowhere")
class Orphan:
    orphan = String(referenced_as="orphan_name")


@d.aggregate(database="reports")
class Unconfigured:
    unconfigured = String(referenced_as="unconfigured_name")
