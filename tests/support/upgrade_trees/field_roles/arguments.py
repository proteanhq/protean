from enum import Enum

from vendor import make_key

from protean import Aggregate, Command
from protean.fields import Auto, Identifier, List, String

FLAG = True


class Size(Enum):
    SMALL = "small"


class Order(Aggregate):
    seq = Auto(increment=True)
    position = Auto(True)
    plain = Auto(increment=False, identifier=False)
    unsure = Auto(identifier=FLAG)
    defaulted = Auto(default="7")
    limited = Auto(max_length=40)
    keys = List(Identifier)
    timed = Identifier(auto_now=True)
    listed = List(identifier=True)


class SameType(Aggregate):
    order_id = Auto(identifier=True, identity_type="string", identity_strategy="uuid")


class NoneType(Aggregate):
    order_id = Auto(identifier=True, identity_type=None, identity_function=None)


class OtherType(Aggregate):
    order_id = Auto(identifier=True, identity_type="integer")


class OtherStrategy(Aggregate):
    order_id = Auto(identifier=True, identity_strategy="function")


class UnreadType(Aggregate):
    order_id = Auto(identifier=True, identity_type=make_key)


class Constant(Aggregate):
    order_id = Identifier(identifier=True, default="7")


class NoDefault(Aggregate):
    order_id = Identifier(identifier=True, default=None)


class Unsorted(Aggregate):
    order_id = Identifier(identifier=True, default=make_key)


class Limited(Aggregate):
    order_id = Identifier(identifier=True, max_length=20)


class EnumKey(Aggregate):
    order_id = Identifier(identifier=True, choices=make_key)


class LocalEnumKey(Aggregate):
    order_id = Identifier(identifier=True, choices=Size)


class Messages(Command):
    order_id = Identifier(identifier=True, error_messages={"required": "Give an id"})


class Plain(Aggregate):
    code = Identifier()
    name = String()
    short_code = Identifier(max_length=9, description="Code", required=True)
    short_name = String(max_length=9, description="Code", required=True)
    unique_code = Identifier(unique=True)
