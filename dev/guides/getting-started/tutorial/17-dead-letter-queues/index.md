# Chapter 17: Handling Failures with Dead Letter Queues

The marketing team wants every ISBN in the report in upper case. A developer changes `BookReportHandler` and drops the `or ""` default on the way. The change crashes on every book without an ISBN, and the server moves those messages to the **dead-letter queue** (DLQ). Meanwhile, new books are being added but the marketing dashboard is not updating.

## How the DLQ Works

When a handler fails to process a message:

1. The server runs the handler again after `retry_delay_seconds`, a fixed delay. `max_retries` counts every attempt, the first one included, so `max_retries = 3` runs the handler three times.
1. After the last attempt fails, the server moves the message to the DLQ.
1. The handler continues processing subsequent messages. One failure does not block the stream. The exception is a handler that orders messages with `sequential_by`: a failed message stops its partition and stays out of the DLQ, as "Halt on poison" in [How the consumer enforces ordering](https://docs.proteanhq.com/dev/reference/server/sequential-by/#how-the-consumer-enforces-ordering) describes.

## Introducing the Bug

Make the same change in `bookshelf/handlers.py`. In `on_book_fact`, replace both `event.isbn or ""` expressions with `event.isbn.upper()`. Then restart the server and add a book that has no ISBN:

```
$ curl -X POST http://localhost:8000/books \
  -H "Content-Type: application/json" \
  -d '{"title": "Brave New World", "author": "Aldous Huxley", "price_amount": 14.99}'
```

The fact event for this book reaches `on_book_fact` with `isbn` set to `None`, and `None.upper()` raises `AttributeError`. The server logs an `access.handler_failed` line for each of the three attempts, with the exception in `error_type` and `error_message`:

```
2026-12-22T03:37:42.756696Z [error    ] access.handler_failed          [protean.access] aggregate=Book ... error_message="'NoneType' object has no attribute 'upper'" error_type=AttributeError ... handler=BookReportHandler.on_book_fact kind=event ...
```

## Discovering the Problem

List DLQ entries:

```
$ protean dlq list --domain bookshelf
┏━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━┓
┃ DLQ ID          ┃ Subscription    ┃ Consumer Group                    ┃ Failure Reason ┃ Failed At           ┃ Retries ┃
┡━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━┩
│ 1797910664780-0 │ bookshelf::book │ bookshelf.handlers.BookReportH... │ unknown        │ 2026-12-22 03:37:44 │       3 │
└─────────────────┴─────────────────┴───────────────────────────────────┴────────────────┴─────────────────────┴─────────┘

1 DLQ message(s) found.
```

The Failure Reason column reads `unknown`. A stream subscription writes no reason into the DLQ entry. The exception text is in the server's `access.handler_failed` log line above.

## Inspecting a Failed Message

Get the full details of a failed message:

```
$ protean dlq inspect 1797910664780-0 --domain bookshelf
DLQ ID:          1797910664780-0
Original ID:     1797910662719-0
Stream:          bookshelf::book
Consumer Group:  bookshelf.handlers.BookReportHandler
DLQ Stream:      bookshelf::book:dlq
Failure Reason:  unknown
Failed At:       2026-12-22 03:37:44
Retry Count:     3

Payload:
{
  "data": {
    "title": "Brave New World",
    "author": "Aldous Huxley",
    "isbn": null,
    ...
  },
  "metadata": {
    "headers": {
      "type": "Bookshelf.BookFactEvent.v1",
      ...
    },
    ...
  }
}
```

The payload shows the cause: the fact event carries `"isbn": null`.

## The Fix-and-Replay Cycle

1. **Fix the bug**: Put the default back, so a book without an ISBN stores an empty string:

   ```
   # fragment
   class BookReportHandler(EventHandler, part_of=Book):
       @handle("$any")
       def on_book_fact(self, event):
           # Only process fact events (ignore delta events like BookAdded)
           if not event.__class__.__name__.endswith("FactEvent"):
               return

           repo = current_domain.repository_for(BookReport)
           price = event.price.amount if event.price is not None else None

           report = repo.get_or_none(event.id)
           if report is None:
               report = BookReport(
                   book_id=event.id,
                   title=event.title,
                   author=event.author,
                   price=price,
                   isbn=(event.isbn or "").upper(),  # isbn is optional
               )
           else:
               report.title = event.title
               report.author = event.author
               report.price = price
               report.isbn = (event.isbn or "").upper()  # isbn is optional

           repo.add(report)
   ```

1. **Deploy the fix** and restart the server.

1. **Replay the failed messages**:

   ```
   # Replay a single message
   $ protean dlq replay 1797910664780-0 --domain bookshelf
   Replayed message '1797910664780-0' to stream 'bookshelf::book'.

   # Or replay every failed message of one subscription
   $ protean dlq replay-all --subscription bookshelf::book --domain bookshelf --yes
   Replayed 1 message(s) to stream 'bookshelf::book'.
   ```

   `replay-all` and `purge` need `--subscription`. Without `--yes`, each asks for confirmation first.

1. **Verify** the marketing dashboard now shows all books.

## Purging Abandoned Messages

If a message is truly unrecoverable (bad data that will never process successfully), purge it:

```
$ protean dlq purge --subscription bookshelf::book --domain bookshelf --yes
Purged 0 message(s) from DLQ.
```

The replay above emptied the DLQ, so there is nothing left to purge.

## DLQ Configuration

The DLQ behavior is configured in `domain.toml`:

```
[server.stream_subscription]
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true
```

- **`max_retries`**: How many times the server runs the handler in all, the first attempt included, before it moves the message to the DLQ.
- **`retry_delay_seconds`**: The fixed delay between attempts.
- **`enable_dlq`**: Set to `false` to disable DLQ (failed messages are dropped instead).

## What We Built

- Understanding of the **fix-and-replay cycle**: discover, inspect, fix, replay, verify.
- Using `protean dlq list`, `inspect`, `replay`, `replay-all`, and `purge`.
- Configuring retry behavior and DLQ settings.

In the next chapter, we will set up monitoring so the team knows about problems before customers report them.

## Next

[Chapter 18: Monitoring Subscription Health →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/18-monitoring/index.md)
