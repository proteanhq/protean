# Chapter 19: The Great Catalog Import, Run on Priority Lanes

Bookshelf has acquired the catalog of **Vintage Press**, 50,000 books that need to be imported. Running 50,000 `AddBook` commands through the normal pipeline would flood the Redis streams and starve real-time orders and browsing. We need a way to run the import without delaying production traffic.

## Priority Lanes

Protean supports **priority lanes**, two Redis streams for each stream category:

| Lane         | Purpose                     | Priority Levels        |
| ------------ | --------------------------- | ---------------------- |
| **Primary**  | Normal production traffic   | NORMAL, HIGH, CRITICAL |
| **Backfill** | Bulk operations, migrations | BULK, LOW              |

The outbox processor publishes each event to the lane that its priority selects. On each turn, a stream subscription reads the primary lane first. It reads the backfill lane only when that read finds the primary lane empty, and then it reads both lanes together. The priority holds per batch: a production event that arrives while a backfill batch runs waits for that batch to finish.

Lanes apply only to messages that a stream subscription reads, so they need `default_subscription_type = "stream"`, as configured in Chapter 12.

## Configuration

Enable priority lanes in `domain.toml`. Add the table after `[server]`:

```
[server.priority_lanes]
enabled = true
```

## The Import Script

Vintage Press sends the catalog as a CSV file with a header row. This sample, `vintage_press.csv`, has three of the 50,000 rows:

```
title,author,isbn,price
Homage to Catalonia,George Orwell,9780141183053,22.50
Down and Out in Paris and London,George Orwell,,11.00
The Road to Wigan Pier,George Orwell,9780141185293,12.99
```

Create `import_vintage_press.py` in the project root, next to `domain.toml`:

```
import csv
import sys

from bookshelf import domain
from bookshelf.commands import AddBook

from protean.utils.processing import Priority, processing_priority


def import_catalog(csv_path: str) -> int:
    """Import the Vintage Press catalog with BULK priority."""
    count = 0
    with domain.domain_context(), processing_priority(Priority.BULK):
        with open(csv_path, newline="", encoding="utf-8") as f:
            for count, row in enumerate(csv.DictReader(f), 1):
                domain.process(
                    AddBook(
                        title=row["title"],
                        author=row["author"],
                        isbn=row["isbn"] or None,
                        price_amount=float(row["price"]),
                    )
                )
                if count % 10000 == 0:
                    print(f"Progress: {count:,} books imported...")

    print(f"Import complete: {count:,} books imported with BULK priority.")
    return count


if __name__ == "__main__":
    domain.init()
    import_catalog(sys.argv[1])
```

The `processing_priority(Priority.BULK)` context manager gives every command processed inside it, and every event those commands raise, the `BULK` priority. The outbox processor publishes these events to the backfill lane in place of the primary lane.

You can also set priority on one `domain.process()` call:

```
# fragment
def add_bulk_book() -> None:
    domain.process(
        AddBook(title="...", author="...", price_amount=9.99),
        priority=Priority.BULK,
    )
```

## Running the Import

Start the import in one terminal while the server processes both lanes:

```
# Terminal 1: server (processes both lanes)
$ protean server --domain bookshelf

# Terminal 2: run the bulk import
$ python import_vintage_press.py vintage_press.csv
Import complete: 3 books imported with BULK priority.

# Terminal 3: production traffic continues normally
$ curl -X POST http://localhost:8000/orders ...
```

The script prints a progress line after every 10,000 books, so the full catalog prints `Progress: 10,000 books imported...` through `Progress: 50,000 books imported...` before the last line.

## Monitoring the Import

Check the subscriptions while the import runs. This status comes from an import of 3,000 books:

```
$ protean subscriptions status --domain bookshelf
                                             Subscriptions: bookshelf
┏━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━┳━━━━━━━━━┳━━━━━━━━━┳━━━━━┳━━━━━━━━━━━┳━━━━━━━━━┓
┃ Handler              ┃ Type   ┃ Stream                   ┃ Lag ┃ Lag (s) ┃ Pending ┃ DLQ ┃ Consumers ┃ Status  ┃
┡━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━╇━━━━━━━━━╇━━━━━━━━━╇━━━━━╇━━━━━━━━━━━╇━━━━━━━━━┩
│ BookEventHandler     │ stream │ bookshelf::book          │   0 │       - │       0 │   - │         4 │ ok      │
│ OrderEventHandler    │ stream │ bookshelf::order         │   0 │       - │       0 │   - │         4 │ ok      │
│ BookReportHandler    │ stream │ bookshelf::book          │   0 │       - │       0 │   - │         3 │ ok      │
│ BookCommandHandler   │ stream │ bookshelf::book:command  │   0 │       - │       0 │   - │         4 │ ok      │
│ OrderCommandHandler  │ stream │ bookshelf::order:command │   0 │       - │       0 │   - │         4 │ ok      │
│ BookCatalogProjector │ stream │ bookshelf::book          │   0 │       - │       0 │   - │         4 │ ok      │
│ OutboxProcessor      │ outbox │ default → default        │ 626 │       - │     626 │   - │         - │ lagging │
└──────────────────────┴────────┴──────────────────────────┴─────┴─────────┴─────────┴─────┴───────────┴─────────┘

7 subscription(s), 6 ok, 1 lagging, total lag: 626
```

The Lag column of a handler counts the primary lane only. A lag of zero means that the handler has read every message in the primary lane. Production events that still wait in the outbox, or that arrive during a backfill batch, can still wait. The `OutboxProcessor` row counts the import's events that wait in the outbox. The event handlers and the projector on `bookshelf::book` consume the backfill lane, `bookshelf::book:backfill`, at their own pace. The `lag` field of each consumer group shows how far each one is behind on that lane:

```
$ redis-cli XINFO GROUPS bookshelf::book:backfill
```

## Priority Levels

| Level      | Value | Use Case                              |
| ---------- | ----- | ------------------------------------- |
| `BULK`     | -100  | Data migrations, large imports        |
| `LOW`      | -50   | Background tasks, non-urgent updates  |
| `NORMAL`   | 0     | Standard production traffic (default) |
| `HIGH`     | 50    | Time-sensitive operations             |
| `CRITICAL` | 100   | System-critical operations            |

## What We Built

- **Priority lanes** for isolating bulk operations from production traffic.
- A **bulk import script** using `processing_priority(Priority.BULK)`.
- Understanding of how a stream subscription reads the primary lane before the backfill lane.

That completes Part IV. The bookstore now has full production operations: message tracing, dead-letter queue management, monitoring, and bulk import support. In the next chapter, we will tackle advanced patterns starting with process managers.

## Full Source

bookshelf.py after chapter 19

```
import csv

from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import Float, Identifier, String, Text
from protean.utils.globals import current_domain
from protean.utils.processing import Priority, processing_priority

domain = Domain(name="bookshelf")


class Book(Aggregate):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price: Float(default=0.0)
    description: Text()


class AddBook(Command, part_of=Book):
    title: String(max_length=200, required=True)
    author: String(max_length=150, required=True)
    isbn: String(max_length=13)
    price_amount: Float(required=True)
    description: Text()


class BookAdded(Event, part_of=Book):
    book_id: Identifier(required=True)
    title: String(max_length=200, required=True)


class BookCommandHandler(CommandHandler, part_of=Book):
    @handle(AddBook)
    def add_book(self, command: AddBook) -> None:
        book = Book(
            title=command.title,
            author=command.author,
            isbn=command.isbn,
            price=command.price_amount,
            description=command.description,
        )
        book.raise_(BookAdded(book_id=book.id, title=book.title))
        current_domain.repository_for(Book).add(book)


domain.init()


def add_bulk_book() -> None:
    domain.process(
        AddBook(title="...", author="...", price_amount=9.99),
        priority=Priority.BULK,
    )


# import_vintage_press.py
def import_catalog(csv_path: str):
    """Import the Vintage Press catalog with BULK priority."""
    with domain.domain_context(), processing_priority(Priority.BULK):
        with open(csv_path) as f:
            reader = csv.DictReader(f)
            for i, row in enumerate(reader, 1):
                domain.process(
                    AddBook(
                        title=row["title"],
                        author=row["author"],
                        isbn=row.get("isbn", ""),
                        price_amount=float(row["price"]),
                    )
                )
                if i % 10000 == 0:
                    print(f"Progress: {i:,} books imported...")

        print(f"Import complete: {i:,} books imported with BULK priority.")


if __name__ == "__main__":
    import sys

    import_catalog(sys.argv[1])
```

## Next

[Chapter 20: Orchestrating Multi-Step Workflows with Process Managers →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/20-process-managers/index.md)
