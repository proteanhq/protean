from protean import Domain
from protean.fields import String, ValueObject

d = Domain()


@d.value_object
class Address:
    city = String(referenced_as="town")


@d.value_object
class Price:
    amount = String(referenced_as="price_amount")


@d.value_object
class Weight:
    grams = String(referenced_as="weight_grams")


@d.value_object
class Height:
    metres = String(referenced_as="height_metres")


@d.value_object
class Colour:
    shade = String(referenced_as="colour_shade")


@d.value_object
class Phone:
    digits = String(referenced_as="phone_digits")


@d.value_object
class Size:
    width = String(referenced_as="size_width")


@d.value_object
class Shape:
    corners = String(referenced_as="shape_corners")


@d.value_object
class Free:
    free = String(referenced_as="free_name")


Home = Address
PRICES = {"list": Price}
OPTIONS = {"value_object_cls": Height}
Embedded = ValueObject


def weigh():
    chosen = Weight
    return chosen


class Kinds:
    colour = Colour


def kinds():
    return Shape


@d.aggregate
class Customer:
    Call = Phone
    home = ValueObject(Home)
    price = ValueObject(PRICES["list"])
    weight = ValueObject(weigh())
    height = ValueObject(**OPTIONS)
    colour = ValueObject(Kinds.colour)
    phone = ValueObject(Call)
    size = Embedded(Size)
    shape = ValueObject(kinds().kind)
    name = String(referenced_as="full_name")
