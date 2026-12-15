from protean import Aggregate, Domain, Entity
from protean.fields import HasMany, Integer, String

domain = Domain(name="Catalogue")


# --8<-- [start:aggregate]
class Product(Aggregate):
    name: String(max_length=100)
    sku: String(identifier=True, max_length=20)
    reviews = HasMany("Review", via="reviewed_sku")


class Review(Entity, part_of=Product):
    content: String(max_length=1000)
    rating: Integer(min_value=1, max_value=5)
    reviewed_sku: String()  # Custom foreign key field


# --8<-- [end:aggregate]

domain.init()
