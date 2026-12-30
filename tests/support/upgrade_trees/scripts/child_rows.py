"""Load parents from a SQLite file and print their children as JSON.

Usage: ``python child_rows.py <tree> <database>``.
"""

import importlib
import json
import sys

tree, database = sys.argv[1:]
sys.path.insert(0, tree)
shop = importlib.import_module("shop.domain").shop
shop.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": f"sqlite:///{database}",
}
shop.init()

from shop.blog import Author
from shop.books import Book
from shop.orders import Order


def load() -> dict[str, list[str]]:
    books = shop.repository_for(Book)
    order = shop.repository_for(Order).get("o-1")
    author = shop.repository_for(Author).get("a-1")
    found = {
        f"{isbn}.{name}": sorted(
            getattr(child, value) for child in getattr(books.get(isbn), name)
        )
        for isbn in ("111", "222")
        for name, value in (("comments", "text"), ("reviews", "verdict"))
    }
    return found | {
        "items": sorted(item.sku for item in order.items),
        "parcels": [parcel.weight for parcel in order.shipment.parcels],
        "billing": [order.billing.street],
        "payer": [order.payer_ref],
        "posts": [post.title for post in author.posts],
        "drafts": [post.title for post in author.drafts],
    }


with shop.domain_context():
    print(json.dumps(load()))
