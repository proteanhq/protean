# Chapter 2: Rich Fields and Value Objects

We enrich our `Book` aggregate with more field types and replace the plain `float` price with a `Money` value object that captures both amount and currency.

## Enriching the Book Aggregate

Our Book currently has just `title`, `author`, `isbn`, and `price`. A real bookstore needs more fields, and a price needs a currency. Start with the imports and a `Genre` enum:

```
# fragment
import datetime
from enum import Enum

from protean import Aggregate, Domain, ValueObject
from protean.fields import auto, field

domain = Domain()
```

```
# fragment
class Genre(Enum):
    FICTION = "FICTION"
    NON_FICTION = "NON_FICTION"
    SCIENCE = "SCIENCE"
    HISTORY = "HISTORY"
    BIOGRAPHY = "BIOGRAPHY"
    FANTASY = "FANTASY"
    MYSTERY = "MYSTERY"
```

### The Money Value Object

A `float` stores only a number, but a price also has a currency. Let's create a `Money` value object to capture both. A value object is an immutable object defined by its attributes, with no identity of its own (see [Value Objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md) for more).

```
# fragment
class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: float
```

### The New Book Fields

Now declare `Book` with the new fields, and embed `Money` by naming it in the annotation of `price`:

```
# fragment
type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: Money | None = None
    description: str | None = None
    publication_date: datetime.date | None = None
    page_count: int | None = None
    in_print: bool = True
    genre: Genre | None = None
    tags: list[str] = field(default_factory=list)
```

We have added:

- **`Money`** for `price`, in place of `float`.
- **`str`** for `description`, with no `max_length`, so it holds long-form text.
- **`datetime.date`** for `publication_date`, a date without time.
- **`int`** for `page_count`, whole numbers.
- **`bool`** for `in_print`, true/false with a default of `True`.
- **`Genre`** for `genre`, which restricts values to the members of the `Enum`.
- **`list[str]`** for `tags`, a list of strings.

For the complete list of field types and options, see the [Fields reference](https://docs.proteanhq.com/dev/reference/fields/index.md).

When we create a book, we pass a `Money` instance:

```
# fragment
def price_a_book() -> Book:
    book = Book(
        title="The Great Gatsby",
        author="F. Scott Fitzgerald",
        price=Money(amount=12.99),
    )
    assert book.price is not None
    print(f"Price: ${book.price.amount} {book.price.currency}")
    # Price: $12.99 USD
    return book
```

The currency defaults to `"USD"` because we set `default="USD"` on the field. The `price` field now holds both the amount and the currency in one `Money` value object.

### Constraining with Choices

The `genre` field uses a Python `Enum` to restrict valid values. Attempting to create a book with an invalid genre raises a `ValidationError`:

```
>>> Book(title="Test", author="Test", genre="ROMANCE")
ValidationError: {'genre': ["Input should be 'FICTION', 'NON_FICTION', ..."]}
```

Protean checks field values when you create or change the aggregate. It raises an error on an invalid value, so your domain never holds an invalid aggregate.

## Value Equality

Two value objects with the same attributes are considered equal. Identity does not matter, only the values:

```
# fragment
def compare_prices() -> tuple[bool, bool]:
    price1 = Money(amount=12.99, currency="USD")
    price2 = Money(amount=12.99, currency="USD")
    price3 = Money(amount=14.99, currency="USD")

    print(price1 == price2)  # True: same values
    print(price1 == price3)  # False: different amount
    return price1 == price2, price1 == price3
```

## The Address Value Object

Let's also create an `Address` value object for shipping addresses:

```
# fragment
class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    zip_code: str = field(max_length=20)
    country: str = field(max_length=50, default="US")
```

We will use this in the next chapter when we build the `Order` aggregate.

## Putting It Together

```
# fragment
if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Book)

        # Create a book with rich fields and a Money value object
        gatsby = Book(
            title="The Great Gatsby",
            author="F. Scott Fitzgerald",
            isbn="9780743273565",
            price=Money(amount=12.99),
            description="A story of the mysteriously wealthy Jay Gatsby.",
            page_count=180,
            genre=Genre.FICTION,
            tags=["classic", "american", "jazz-age"],
        )
        repo.add(gatsby)

        print(f"Book: {gatsby.title}")
        assert gatsby.price is not None
        assert gatsby.genre is not None
        print(f"Price: ${gatsby.price.amount} {gatsby.price.currency}")
        print(f"Genre: {gatsby.genre.value}, Pages: {gatsby.page_count}")
        print(f"Tags: {gatsby.tags}")

        # Value objects are equal by value, not identity
        price1 = Money(amount=12.99, currency="USD")
        price2 = Money(amount=12.99, currency="USD")
        price3 = Money(amount=14.99, currency="USD")

        print(f"\nMoney(12.99, USD) == Money(12.99, USD)? {price1 == price2}")
        print(f"Money(12.99, USD) == Money(14.99, USD)? {price1 == price3}")

        # Create an Address value object
        shipping = Address(
            street="123 Main St",
            city="Springfield",
            state="IL",
            zip_code="62704",
        )
        print(f"\nAddress: {shipping.street}, {shipping.city}, {shipping.state}")
        print(f"Country (default): {shipping.country}")

        # Retrieve and verify persistence
        saved = repo.get(gatsby.book_id)
        print(
            f"\nRetrieved: {saved.title}, ${saved.price.amount} {saved.price.currency}"
        )

        # Verify
        assert saved.price.amount == 12.99
        assert saved.price.currency == "USD"
        assert price1 == price2
        assert price1 != price3
        assert shipping.country == "US"
        print("\nAll checks passed!")
```

Replace `bookshelf.py` with the Full Source at the end of this page, then run it:

```
$ python bookshelf.py
Book: The Great Gatsby
Price: $12.99 USD
Genre: FICTION, Pages: 180
Tags: ['classic', 'american', 'jazz-age']

Money(12.99, USD) == Money(12.99, USD)? True
Money(12.99, USD) == Money(14.99, USD)? False

Address: 123 Main St, Springfield, IL
Country (default): US

Retrieved: The Great Gatsby, $12.99 USD

All checks passed!
```

The repository saved the `Money` value object and loaded it back unchanged. You write no extra persistence code for a value object.

## What We Built

- **Rich field types**: `str`, `datetime.date`, `int`, `bool`, `list[str]`, and an `Enum` for constraining values.
- **`Money` value object**: An immutable object that groups amount and currency together.
- **`Address` value object**: Ready for use in orders.
- **`Money` annotation**: Embeds a value object inside an aggregate.

Our Book aggregate now has more field types and a price that carries its currency. In the next chapter, we will build the `Order` aggregate with child entities.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it before you run the chapter.

bookshelf.py after chapter 2

```
import datetime
from enum import Enum

from protean import Aggregate, Domain, ValueObject
from protean.fields import auto, field

domain = Domain()


class Genre(Enum):
    FICTION = "FICTION"
    NON_FICTION = "NON_FICTION"
    SCIENCE = "SCIENCE"
    HISTORY = "HISTORY"
    BIOGRAPHY = "BIOGRAPHY"
    FANTASY = "FANTASY"
    MYSTERY = "MYSTERY"




class Money(ValueObject):
    currency: str = field(max_length=3, default="USD")
    amount: float




class Address(ValueObject):
    street: str = field(max_length=200)
    city: str = field(max_length=100)
    state: str | None = field(max_length=50, default=None)
    zip_code: str = field(max_length=20)
    country: str = field(max_length=50, default="US")




type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: Money | None = None
    description: str | None = None
    publication_date: datetime.date | None = None
    page_count: int | None = None
    in_print: bool = True
    genre: Genre | None = None
    tags: list[str] = field(default_factory=list)




domain.init()


def price_a_book() -> Book:
    book = Book(
        title="The Great Gatsby",
        author="F. Scott Fitzgerald",
        price=Money(amount=12.99),
    )
    assert book.price is not None
    print(f"Price: ${book.price.amount} {book.price.currency}")
    # Price: $12.99 USD
    return book


def compare_prices() -> tuple[bool, bool]:
    price1 = Money(amount=12.99, currency="USD")
    price2 = Money(amount=12.99, currency="USD")
    price3 = Money(amount=14.99, currency="USD")

    print(price1 == price2)  # True: same values
    print(price1 == price3)  # False: different amount
    return price1 == price2, price1 == price3


if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Book)

        # Create a book with rich fields and a Money value object
        gatsby = Book(
            title="The Great Gatsby",
            author="F. Scott Fitzgerald",
            isbn="9780743273565",
            price=Money(amount=12.99),
            description="A story of the mysteriously wealthy Jay Gatsby.",
            page_count=180,
            genre=Genre.FICTION,
            tags=["classic", "american", "jazz-age"],
        )
        repo.add(gatsby)

        print(f"Book: {gatsby.title}")
        assert gatsby.price is not None
        assert gatsby.genre is not None
        print(f"Price: ${gatsby.price.amount} {gatsby.price.currency}")
        print(f"Genre: {gatsby.genre.value}, Pages: {gatsby.page_count}")
        print(f"Tags: {gatsby.tags}")

        # Value objects are equal by value, not identity
        price1 = Money(amount=12.99, currency="USD")
        price2 = Money(amount=12.99, currency="USD")
        price3 = Money(amount=14.99, currency="USD")

        print(f"\nMoney(12.99, USD) == Money(12.99, USD)? {price1 == price2}")
        print(f"Money(12.99, USD) == Money(14.99, USD)? {price1 == price3}")

        # Create an Address value object
        shipping = Address(
            street="123 Main St",
            city="Springfield",
            state="IL",
            zip_code="62704",
        )
        print(f"\nAddress: {shipping.street}, {shipping.city}, {shipping.state}")
        print(f"Country (default): {shipping.country}")

        # Retrieve and verify persistence
        saved = repo.get(gatsby.book_id)
        print(
            f"\nRetrieved: {saved.title}, ${saved.price.amount} {saved.price.currency}"
        )

        # Verify
        assert saved.price.amount == 12.99
        assert saved.price.currency == "USD"
        assert price1 == price2
        assert price1 != price3
        assert shipping.country == "US"
        print("\nAll checks passed!")
```

## Next

[Chapter 3: Entities and Associations →](https://docs.proteanhq.com/dev/tutorials/bookshelf/03-entities-and-associations/index.md)
