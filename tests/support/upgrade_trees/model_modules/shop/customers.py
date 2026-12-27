# isort: skip_file
from protean import Index
from protean.fields import String, ValueObject
from shop.addresses import Address
from shop.domain import shop

EMAIL_INDEX = "CREATE INDEX b ON customer (email)"


@shop.aggregate(
    indexes=[
        Index.from_sql("sqlite", "CREATE INDEX a ON customer (email)"),
        Index.from_sql("sqlite", EMAIL_INDEX),
    ]
)
class Customer:
    name = String(max_length=50, referenced_as="full_name")
    email = String(max_length=50)
    shipping_address = ValueObject(Address)
