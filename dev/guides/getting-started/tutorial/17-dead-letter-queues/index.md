# Chapter 17: Handling Failures with Dead Letter Queues

A deployment introduced a bug in the `BookReportHandler`. It crashes on books without an ISBN (the field is optional). The server retries the message three times, then moves it to the **dead-letter queue** (DLQ). Meanwhile, new books are being added but the marketing dashboard is not updating.

## How the DLQ Works

When a handler fails to process a message:

1. The message is retried (up to `max_retries` times, with exponential backoff).
1. After all retries are exhausted, the message is moved to the DLQ.
1. The handler continues processing subsequent messages. One failure does not block the stream.

## Discovering the Problem

List DLQ entries:

```
$ protean dlq list --domain bookshelf
Dead Letter Queue:
  ID          Stream                Handler              Error                  Time
  msg-001     bookshelf::book-fact  BookReportHandler     KeyError: 'isbn'      2024-03-15 10:23:45
  msg-002     bookshelf::book-fact  BookReportHandler     KeyError: 'isbn'      2024-03-15 10:24:12
```

## Inspecting a Failed Message

Get the full details of a failed message:

```
$ protean dlq inspect msg-001 --domain bookshelf
Message ID: msg-001
Stream: bookshelf::book-fact
Handler: BookReportHandler
Error: KeyError: 'isbn'
Traceback:
  File "bookshelf/handlers.py", line 42, in on_book_fact
    report.isbn = event.isbn  # isbn is None for this book!
    ...
Payload:
  {"id": "abc-123", "title": "Brave New World", "author": "Aldous Huxley", "isbn": null, ...}
Retries: 3/3
First failure: 2024-03-15 10:23:45
Last failure: 2024-03-15 10:23:52
```

Now we can see the issue: the handler assumes `isbn` is always present.

## The Fix-and-Replay Cycle

1. **Fix the bug**: Change the handler to store an empty string when `isbn` is `None`:

```
# fragment
class BookReportHandler(EventHandler, part_of=Book):
    """Consumes fact events to maintain the BookReport projection.

    Each fact event contains the complete current state, so we simply
    overwrite the projection entry: no need to apply deltas.

    When running with async event processing (``protean server``), this
    handler is automatically subscribed to the ``<domain>::book-fact``
    stream and invoked for every fact event.
    """

    @handle("$any")
    def on_book_fact(self, event):
        # Only process fact events (ignore delta events like BookAdded)
        if not event.__class__.__name__.endswith("FactEvent"):
            return

        repo = current_domain.repository_for(BookReport)

        try:
            report = repo.get(event.id)
            report.title = event.title
            report.author = event.author
            report.price = event.price
            report.isbn = event.isbn or ""  # isbn is optional
        except Exception:
            report = BookReport(
                book_id=event.id,
                title=event.title,
                author=event.author,
                price=event.price,
                isbn=event.isbn or "",  # isbn is optional
            )

        repo.add(report)
```

1. **Deploy the fix** and restart the server.
1. **Replay the failed messages**:

```
# Replay a single message
$ protean dlq replay msg-001 --domain bookshelf

# Or replay all failed messages
$ protean dlq replay-all --domain bookshelf
Replayed 2 messages. 0 failures.
```

1. **Verify** the marketing dashboard now shows all books.

## Purging Abandoned Messages

If a message is truly unrecoverable (bad data that will never process successfully), purge it:

```
$ protean dlq purge --domain bookshelf
Purged 0 messages from DLQ.
```

## DLQ Configuration

The DLQ behavior is configured in `domain.toml`:

```
[server.stream_subscription]
max_retries = 3
retry_delay_seconds = 1
enable_dlq = true
```

- **`max_retries`**: How many times to retry before moving to DLQ.
- **`retry_delay_seconds`**: Base delay between retries (exponential backoff is applied).
- **`enable_dlq`**: Set to `false` to disable DLQ (failed messages are dropped instead).

## What We Built

- Understanding of the **fix-and-replay cycle**: discover, inspect, fix, replay, verify.
- Using `protean dlq list`, `inspect`, `replay`, and `purge`.
- Configuring retry behavior and DLQ settings.

In the next chapter, we will set up monitoring so the team knows about problems before customers report them.

## Next

[Chapter 18: Monitoring Subscription Health →](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/18-monitoring/index.md)
