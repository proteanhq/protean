"""Validate a query's fields when it is built.

Usage:
    query = ListProductsByCategory(category="electronics", min_rating=4)
"""

from protean import Domain, Projection, Query
from protean.fields import field

domain = Domain()


class ProductCatalog(Projection):
    """A read model of the product catalog."""

    product_id: str = field(identifier=True, max_length=36)
    name: str | None = field(max_length=200, default=None)
    category: str | None = field(max_length=50, default=None)
    rating: int = 0


class ListProductsByCategory(Query, part_of="ProductCatalog"):
    """List the products in one category."""

    category: str = field(max_length=50, choices=["electronics", "books", "apparel"])
    min_rating: int = field(min_value=0, max_value=5, default=0)
    page: int = 1


domain.init()


if __name__ == "__main__":
    query = ListProductsByCategory(category="electronics", min_rating=4)
    print("category:", query.category, "min_rating:", query.min_rating)
