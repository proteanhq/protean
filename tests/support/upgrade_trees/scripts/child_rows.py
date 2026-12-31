"""Store parents and their children in a SQLite file, or load them and print the children.

Usage: ``python child_rows.py <tree> <database> store|load``. The test stores rows
with the old classes and loads them with the rewritten ones, each in a fresh process.
"""

import importlib
import json
import sys

tree, database, action = sys.argv[1:]
sys.path.insert(0, tree)
shop = importlib.import_module("shop.domain").shop
shop.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": f"sqlite:///{database}",
}
shop.init()

from shop.blog import Author, BlogPost
from shop.books import Book
from shop.comments import Comment, Review
from shop.orders import Address, Order, OrderItem, Parcel, Shipment


def store() -> None:
    shop.setup_database()
    books = shop.repository_for(Book)
    for isbn, texts in {"111": ["Good", "Long"], "222": ["Short"]}.items():
        book = Book(isbn=isbn, title=f"Book {isbn}")
        for text in texts:
            book.comments.append(Comment(text=text))
        book.reviews.append(Review(verdict=f"Review of {isbn}"))
        books.add(book)
    order = Order(id="o-1", billing=Address(street="Main"), payer_ref="c-1")
    order.items.append(OrderItem(sku="pen"))
    order.items.append(OrderItem(sku="ink"))
    order.shipment = Shipment(parcels=[Parcel(weight="2kg")])
    shop.repository_for(Order).add(order)
    author = Author(id="a-1", name="Ann")
    author.posts.append(BlogPost(title="Out"))
    author.drafts.append(BlogPost(title="Waiting"))
    shop.repository_for(Author).add(author)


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
    print(json.dumps(store() if action == "store" else load()))
