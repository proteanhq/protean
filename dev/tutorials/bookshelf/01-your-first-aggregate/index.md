# Chapter 1: Your First Aggregate

We create the foundation of our online bookstore, **Bookshelf**. By the end, we will have a working `Book` aggregate that we can create, persist, and retrieve, all running in-memory with zero infrastructure setup.

Over the course of this tutorial we will build a complete bookstore that manages books, orders, and inventory. We start with just a `Book`.

## Setting Up

Create a new directory for the project and install Protean. The `shell` extra adds the interactive shell that this chapter uses later:

```
mkdir bookshelf
cd bookshelf
pip install "protean[shell]"
```

Now create a file called `bookshelf.py`. Every Protean application begins with a **Domain**, the central registry for all your business logic:

```
# fragment
from protean import Aggregate, Domain

domain = Domain()
```

Protean ships with in-memory adapters for databases, brokers, and event stores, so you can focus entirely on domain modeling without setting up any infrastructure.

## Defining the Book Aggregate

An aggregate is a cluster of related objects treated as a single unit, the core building block of a Protean domain (see [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) for more).

Let's define a `Book`:

```
# fragment
from protean import Aggregate, Domain

from protean.fields import auto, field

domain = Domain()


type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: float | None = None
```

Notice that:

- `Book` inherits from `Aggregate`, and `domain.init()` registers it with the domain.
- **Fields** define the aggregate's data. Each annotation, such as `str` or `float`, states the type of a field.
- `title` and `author` have no default, so they must be present when creating a `Book`. `isbn` and `price` default to `None`. `max_length` constrains the string length.
- `type BookId = str` names the type of a book's identity. A `BookId` is a string.
- `auto(identifier=True)` makes `book_id` the identifier of a `Book`. Protean generates a UUID for it when you create a `Book`. Later chapters that declare a `Book` annotate each field that holds its identity with `BookId`. See [Identity](https://docs.proteanhq.com/dev/guides/domain-definition/identity/index.md) for the other ways to declare an identifier.

## Creating a Book

With the aggregate defined, let's create an instance. Add this to the bottom of `bookshelf.py`:

```
# fragment
domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        # Create a book
        book = Book(
            title="The Great Gatsby",
            author="F. Scott Fitzgerald",
            isbn="9780743273565",
            price=12.99,
        )
        print(f"Created: {book.title} by {book.author}")
        print(f"ID: {book.book_id}")
```

Two important steps happen here:

1. **`domain.init()`** initializes the domain, resolving references, validating the model, and setting up adapters. It also finds the element classes in the domain's folder and registers them.
1. **`domain.domain_context()`** activates the domain for the current block. Inside this context, Protean knows which domain is active and can route operations correctly.

Run it:

```
$ python bookshelf.py
Created: The Great Gatsby by F. Scott Fitzgerald
ID: 5eb04301-f191-4bca-9e49-8e5a948f07f6
```

Notice that the ID is a UUID generated automatically. Every aggregate instance gets a unique identity the moment it is created.

## Persisting and Retrieving

Creating a `Book` object gives you an in-memory instance, but it is not persisted yet. To save and retrieve books, use a **repository**. Replace the `__main__` block at the bottom of `bookshelf.py` with this final version:

```
# fragment
if __name__ == "__main__":
    with domain.domain_context():
        # Create a book
        book = Book(
            title="The Great Gatsby",
            author="F. Scott Fitzgerald",
            isbn="9780743273565",
            price=12.99,
        )
        print(f"Created: {book.title} by {book.author}")
        print(f"ID: {book.book_id}")

        # Persist it
        repo = domain.repository_for(Book)
        repo.add(book)

        # Retrieve it
        saved_book = repo.get(book.book_id)
        print(f"Retrieved: {saved_book.title} (${saved_book.price})")

        # Verify
        assert saved_book.title == "The Great Gatsby"
        assert saved_book.author == "F. Scott Fitzgerald"
        assert saved_book.price == 12.99
        print("All checks passed!")
```

- **`domain.repository_for(Book)`** returns a repository bound to the `Book` aggregate. You don't need to define one, Protean provides a default repository backed by the in-memory adapter.
- **`repo.add(book)`** persists the book. In the default in-memory adapter, this stores the object in a dictionary. With a real database, this would insert a row.
- **`repo.get(book.book_id)`** retrieves the book by its identifier.

Run it again:

```
$ python bookshelf.py
Created: The Great Gatsby by F. Scott Fitzgerald
ID: 5eb04301-f191-4bca-9e49-8e5a948f07f6
Retrieved: The Great Gatsby ($12.99)
All checks passed!
```

Everything runs in-memory right now. When we are ready for a real database, we will swap in a different adapter through configuration. Domain code stays exactly the same. We will do this in [Chapter 8](https://docs.proteanhq.com/dev/tutorials/bookshelf/08-persistence/index.md).

## Exploring in the Shell

Protean includes an interactive shell that pre-loads your domain. Try it:

```
$ protean shell --domain bookshelf
```

Inside the shell, the domain is already initialized and activated. You can create books, persist them, and query, all interactively:

```
>>> book = Book(title="1984", author="George Orwell", price=9.99)
>>> repo = domain.repository_for(Book)
>>> repo.add(book)
>>> retrieved = repo.get(book.book_id)
>>> retrieved.title
'1984'
```

The shell is a great way to experiment as you build out the domain.

## What We Built

- A **Domain**, the registry that holds our domain elements.
- A **Book aggregate** with fields that describe its data.
- **Created** a Book instance, which got an auto-generated ID.
- **Persisted** it through a repository and **retrieved** it back.

All of this ran in-memory with no infrastructure. In the next chapter, we will add richer fields and create value objects for price and address.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it before you run the chapter.

bookshelf.py after chapter 1

```
from protean import Aggregate, Domain

from protean.fields import auto, field

domain = Domain()


type BookId = str


class Book(Aggregate):
    book_id: BookId = auto(identifier=True)
    title: str = field(max_length=200)
    author: str = field(max_length=150)
    isbn: str | None = field(max_length=13, default=None)
    price: float | None = None




domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        # Create a book
        book = Book(
            title="The Great Gatsby",
            author="F. Scott Fitzgerald",
            isbn="9780743273565",
            price=12.99,
        )
        print(f"Created: {book.title} by {book.author}")
        print(f"ID: {book.book_id}")

        # Persist it
        repo = domain.repository_for(Book)
        repo.add(book)

        # Retrieve it
        saved_book = repo.get(book.book_id)
        print(f"Retrieved: {saved_book.title} (${saved_book.price})")

        # Verify
        assert saved_book.title == "The Great Gatsby"
        assert saved_book.author == "F. Scott Fitzgerald"
        assert saved_book.price == 12.99
        print("All checks passed!")
```

## Next

[Chapter 2: Rich Fields and Value Objects →](https://docs.proteanhq.com/dev/tutorials/bookshelf/02-fields-and-value-objects/index.md)
