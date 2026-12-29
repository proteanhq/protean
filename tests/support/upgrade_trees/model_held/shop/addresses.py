# isort: skip_file
from protean.fields import String
from shop.domain import shop


@shop.value_object
class Address:
    city = String(referenced_as="town")


@shop.value_object
class Price:
    amount = String(referenced_as="price_amount")


@shop.value_object
class Weight:
    grams = String(referenced_as="weight_grams")


@shop.value_object
class Free:
    free = String(referenced_as="free_name")
