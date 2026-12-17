"""Validate a query's fields when it is built.

Usage:
    query = ListProductsByCategory(category="electronics", min_rating=4)
"""

from protean import Domain, Projection, Query
from protean.fields import Identifier, Integer, String

domain = Domain()


class ProductCatalog(Projection):
    """A read model of the product catalog."""

    product_id: Identifier(identifier=True)
    name: String(max_length=200)
    category: String(max_length=50)
    rating: Integer(default=0)


class ListProductsByCategory(Query, part_of="ProductCatalog"):
    """List the products in one category."""

    category: String(required=True, choices=["electronics", "books", "apparel"])
    min_rating: Integer(default=0, min_value=0, max_value=5)
    page: Integer(default=1)


domain.init()


if __name__ == "__main__":
    query = ListProductsByCategory(category="electronics", min_rating=4)
    print("category:", query.category, "min_rating:", query.min_rating)
