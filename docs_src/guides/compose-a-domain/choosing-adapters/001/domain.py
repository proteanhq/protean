from protean import Domain, Projection
from protean.fields import Identifier, String

domain = Domain()


# --8<-- [start:named-database]
class ProductSearchIndex(Projection, database="search"):
    product_id: Identifier(identifier=True)
    name: String(max_length=200)
    description: String()


# --8<-- [end:named-database]

domain.init()
