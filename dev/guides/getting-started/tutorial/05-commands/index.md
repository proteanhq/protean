# Chapter 5: Commands and Handlers

We add an `AddBook` command and a handler that processes it, so books are added through a formal command interface instead of direct aggregate creation.

Alternative: Application Services

From here the tutorial sends state changes through Commands and Command Handlers. An [Application Service](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md) is another way to send a request to an aggregate: it receives requests directly and coordinates the domain logic. A domain can use both. See the [DDD Pathway](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md) for the reading order without commands.

## Defining a Command

So far we have created aggregates directly. In a real application, state changes arrive as **commands**. Formal requests to do something, named with imperative verbs:

```
# fragment
class AddBook(Command, part_of=Book):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price_amount: Float(required=True)
    price_currency: String(max_length=3, default="USD")
    description: Text()
```

A command is an immutable data object. It carries the intent ("add this book") and the data needed to fulfill it.

## The Command Handler

A **command handler** receives the command and orchestrates the state change:

```
# fragment
class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add_book(self, command: AddBook) -> Identifier:
        book = Book(
            title=command.title,
            author=command.author,
            isbn=command.isbn,
            price=Money(
                amount=command.price_amount,
                currency=command.price_currency,
            ),
            description=command.description,
        )
        current_domain.repository_for(Book).add(book)
        return book.id
```

Notice the pattern: receive command, create aggregate, persist it, return the result. Each handler method runs in a transaction automatically.

## Dispatching Commands

To dispatch a command, use `domain.process()`:

```
# fragment
if __name__ == "__main__":
    with domain.domain_context():
        # Process a command to add a book
        book_id = domain.process(
            AddBook(
                title="The Great Gatsby",
                author="F. Scott Fitzgerald",
                isbn="9780743273565",
                price_amount=12.99,
                description="A story of the mysteriously wealthy Jay Gatsby.",
            )
        )
        print(f"Book added with ID: {book_id}")

        # The book is now in the repository
        book = current_domain.repository_for(Book).get(book_id)
        print(f"Retrieved: {book.title} by {book.author}")
        print(f"Price: ${book.price.amount} {book.price.currency}")

        # Add another book
        book_id_2 = domain.process(
            AddBook(
                title="Brave New World",
                author="Aldous Huxley",
                isbn="9780060850524",
                price_amount=14.99,
                description="A dystopian novel set in a futuristic World State.",
            )
        )

        # Verify both books exist
        all_books = current_domain.repository_for(Book).query.all()
        print(f"\nTotal books: {all_books.total}")
        for b in all_books.items:
            print(f"  - {b.title}")

        # Verify
        assert all_books.total == 2
        print("\nAll checks passed!")
```

We set `command_processing = "sync"` so commands are processed immediately and `domain.process()` returns the handler's result.

Replace `bookshelf.py` with the Full Source at the end of this page, then run it:

```
$ python bookshelf.py
Book added with ID: a3b2c1d0-...
Retrieved: The Great Gatsby by F. Scott Fitzgerald
Price: $12.99 USD

Total books: 2
  - The Great Gatsby
  - Brave New World

All checks passed!
```

Notice that we never touched the repository directly. The command handler did that for us. Because the command handler makes the repository calls, a background server can later process the same command asynchronously (Chapter 12).

## What We Built

- An **`AddBook` command**: an immutable intent object.
- A **`BookCommandHandler`**: receives the command, then creates and persists the aggregate.
- **`domain.process()`**: Dispatches commands to their handlers.

In the next chapter, we will add domain events and event handlers so the system can react automatically when things happen.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it before you run the chapter.

bookshelf.py after chapter 5

```
from protean import Aggregate, Command, CommandHandler, Domain, ValueObject, handle
from protean.fields import Float, Identifier, String, Text
from protean.fields import ValueObject as ValueObjectField
from protean.utils.globals import current_domain

domain = Domain()

domain.config["command_processing"] = "sync"


class Money(ValueObject):
    currency: String(max_length=3, default="USD")
    amount: Float(required=True)


class Book(Aggregate):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price = ValueObjectField(Money)
    description: Text()


class AddBook(Command, part_of=Book):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price_amount: Float(required=True)
    price_currency: String(max_length=3, default="USD")
    description: Text()




class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add_book(self, command: AddBook) -> Identifier:
        book = Book(
            title=command.title,
            author=command.author,
            isbn=command.isbn,
            price=Money(
                amount=command.price_amount,
                currency=command.price_currency,
            ),
            description=command.description,
        )
        current_domain.repository_for(Book).add(book)
        return book.id




domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        # Process a command to add a book
        book_id = domain.process(
            AddBook(
                title="The Great Gatsby",
                author="F. Scott Fitzgerald",
                isbn="9780743273565",
                price_amount=12.99,
                description="A story of the mysteriously wealthy Jay Gatsby.",
            )
        )
        print(f"Book added with ID: {book_id}")

        # The book is now in the repository
        book = current_domain.repository_for(Book).get(book_id)
        print(f"Retrieved: {book.title} by {book.author}")
        print(f"Price: ${book.price.amount} {book.price.currency}")

        # Add another book
        book_id_2 = domain.process(
            AddBook(
                title="Brave New World",
                author="Aldous Huxley",
                isbn="9780060850524",
                price_amount=14.99,
                description="A dystopian novel set in a futuristic World State.",
            )
        )

        # Verify both books exist
        all_books = current_domain.repository_for(Book).query.all()
        print(f"\nTotal books: {all_books.total}")
        for b in all_books.items:
            print(f"  - {b.title}")

        # Verify
        assert all_books.total == 2
        print("\nAll checks passed!")
```

## Next

[Chapter 6: Events and Reactions →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/06-events-and-reactions/index.md)
