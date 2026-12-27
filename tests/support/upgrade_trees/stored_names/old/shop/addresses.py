# isort: skip_file
from protean.fields import String
from shop.domain import shop


@shop.value_object
class Address:
    street = String(max_length=80)
    city = String(max_length=40, referenced_as="town")
