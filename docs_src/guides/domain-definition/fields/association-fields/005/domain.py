from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, String

domain = Domain(name="Catalog")


# --8<-- [start:via]
class Product(Aggregate):
    name: String(max_length=100)
    reviews = HasMany("Review", via="product_sku")


class Review(Entity, part_of=Product):
    content: String(max_length=1000)
    product_sku: String()  # Custom foreign key field


# --8<-- [end:via]

domain.init()
