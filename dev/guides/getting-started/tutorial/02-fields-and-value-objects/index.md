# Chapter 2: Rich Fields and Value Objects

We enrich our `Book` aggregate with more field types and replace the plain `Float` price with a `Money` value object that captures both amount and currency.

## Enriching the Book Aggregate

Our Book currently has just `title`, `author`, `isbn`, and `price`. A real bookstore needs more fields, and a price needs a currency. Start with the imports and a `Genre` enum:

```
# fragment
from enum import Enum

from protean import Aggregate, Domain, ValueObject
from protean.fields import Boolean, Date, Float, Integer, List, String, Text
from protean.fields import ValueObject as ValueObjectField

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

`protean` exports the `ValueObject` base class, and `protean.fields` exports a `ValueObject` field class with the same name, so the code imports the field class as `ValueObjectField`.

### The Money Value Object

A `Float` stores only a number, but a price also has a currency. Let's create a `Money` value object to capture both. A value object is an immutable object defined by its attributes, with no identity of its own (see [Value Objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md) for more).

```
# fragment
class Money(ValueObject):
    currency: String(max_length=3, default="USD")
    amount: Float(required=True)
```

### The New Book Fields

Now declare `Book` with the new fields, and embed `Money` with a `ValueObjectField`:

```
# fragment
class Book(Aggregate):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price = ValueObjectField(Money)
    description: Text()
    publication_date: Date()
    page_count: Integer()
    in_print: Boolean(default=True)
    genre: String(max_length=20, choices=Genre)
    tags: List(content_type=String)
```

We have added:

- **`ValueObjectField(Money)`** for `price`, in place of `Float()`.
- **`Text`** for `description`. Long-form text, unlike `String` which has a `max_length` cap.
- **`Date`** for `publication_date`, a date without time.
- **`Integer`** for `page_count`, whole numbers.
- **`Boolean`** for `in_print`, true/false with a default of `True`.
- **`List`** for `tags`, a list of strings.
- **`choices=Genre`** on the `genre` field restricts values to a Python `Enum`.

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
    print(f"Price: ${book.price.amount} {book.price.currency}")
    # Price: $12.99 USD
    return book
```

The currency defaults to `"USD"` because we set `default="USD"` on the field. The `price` field now holds both the amount and the currency in one `Money` value object.

### Constraining with Choices

The `genre` field uses a Python `Enum` to restrict valid values. Attempting to create a book with an invalid genre raises a `ValidationError`:

```
>>> Book(title="Test", author="Test", genre="ROMANCE")
ValidationError: {'genre': ["Value 'ROMANCE' is not a valid choice. ..."]}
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
    street: String(max_length=200, required=True)
    city: String(max_length=100, required=True)
    state: String(max_length=50)
    zip_code: String(max_length=20, required=True)
    country: String(max_length=50, default="US")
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
            genre=Genre.FICTION.value,
            tags=["classic", "american", "jazz-age"],
        )
        repo.add(gatsby)

        print(f"Book: {gatsby.title}")
        print(f"Price: ${gatsby.price.amount} {gatsby.price.currency}")
        print(f"Genre: {gatsby.genre}, Pages: {gatsby.page_count}")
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
        saved = repo.get(gatsby.id)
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

- **Rich field types**: `Text`, `Date`, `Integer`, `Boolean`, `List`, and `choices` for constraining values.
- **`Money` value object**: An immutable object that groups amount and currency together.
- **`Address` value object**: Ready for use in orders.
- **`ValueObject` field**: Embeds a value object inside an aggregate.

Our Book aggregate now has more field types and a price that carries its currency. In the next chapter, we will build the `Order` aggregate with child entities.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it before you run the chapter.

bookshelf.py after chapter 2

```
from enum import Enum

from protean import Aggregate, Domain, ValueObject
from protean.fields import Boolean, Date, Float, Integer, List, String, Text
from protean.fields import ValueObject as ValueObjectField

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
    currency: String(max_length=3, default="USD")
    amount: Float(required=True)




class Address(ValueObject):
    street: String(max_length=200, required=True)
    city: String(max_length=100, required=True)
    state: String(max_length=50)
    zip_code: String(max_length=20, required=True)
    country: String(max_length=50, default="US")




class Book(Aggregate):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price = ValueObjectField(Money)
    description: Text()
    publication_date: Date()
    page_count: Integer()
    in_print: Boolean(default=True)
    genre: String(max_length=20, choices=Genre)
    tags: List(content_type=String)




domain.init()


def price_a_book() -> Book:
    book = Book(
        title="The Great Gatsby",
        author="F. Scott Fitzgerald",
        price=Money(amount=12.99),
    )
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
            genre=Genre.FICTION.value,
            tags=["classic", "american", "jazz-age"],
        )
        repo.add(gatsby)

        print(f"Book: {gatsby.title}")
        print(f"Price: ${gatsby.price.amount} {gatsby.price.currency}")
        print(f"Genre: {gatsby.genre}, Pages: {gatsby.page_count}")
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
        saved = repo.get(gatsby.id)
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

[Chapter 3: Entities and Associations →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/03-entities-and-associations/index.md)
