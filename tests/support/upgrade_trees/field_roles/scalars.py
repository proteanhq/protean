from vendor import make_key

from protean import Aggregate, Command, ValueObject
from protean.fields import Integer, String, Text


def make_code():
    return "A1"


class Product(Aggregate):
    sku = String(max_length=20, identifier=True)


class Page(Aggregate):
    slug = Text(identifier=True, max_length=40)


class Counter(Aggregate):
    number = Integer(description="Number", identifier=True, required=True)


class Coupon(Aggregate):
    code = String(identifier=True, max_length=20, default=make_code)


class Unbounded(Aggregate):
    code = String(identifier=True)


class Constant(Aggregate):
    code = String(identifier=True, max_length=20, default="A1")


class Unsorted(Aggregate):
    code = String(identifier=True, max_length=20, default=make_key)


class Named(Aggregate):
    code = String(
        identifier=True,
        max_length=20,
        error_messages={"required": "Give a code", "unique": "Taken"},
    )


class FindProduct(Command):
    sku = String(identifier=True)


class Barcode(ValueObject):
    digits = String(identifier=True, max_length=20)
