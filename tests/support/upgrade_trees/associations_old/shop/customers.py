from protean.fields import String
from shop.domain import shop


@shop.aggregate
class Customer:
    customer_code: String(identifier=True, max_length=10)
    name: String(max_length=50)
