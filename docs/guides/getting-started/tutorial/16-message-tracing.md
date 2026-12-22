# Chapter 16: Following the Trail with Message Tracing

A customer reports that their order was confirmed but inventory was
never updated. The support team needs to trace what happened: did the
command arrive? Did the event fire? Did the handler run? Where did the
chain break?

## Correlation and Causation

Every message in Protean carries two tracing identifiers:

- **Correlation ID**: Shared by all messages in the same causal chain.
  When you dispatch a command with a correlation ID, every command and event
  in the chain carries it.
- **Causation ID**: Points to the immediate parent message. If Event B
  was caused by Command A, then B's causation ID is A's message ID.

Together, they form a tree. For a book added with the correlation ID
`a8fa675f-e3c2-4305-87bc-8880e0e12f2c`, the tree has three messages:

```
AddBook (command)            ← correlation_id = "a8fa675f-e3c2-4305-87bc-8880e0e12f2c"
  ├─ BookAdded (event)       ← causation_id = AddBook's message ID
  └─ BookFactEvent (event)   ← causation_id = AddBook's message ID
```

`BookFactEvent` is the fact event from Chapter 15. Protean raises it with
`BookAdded` because `Book` has `fact_events=True`.

The handlers that react to `BookAdded` do not appear in the tree. A handler
adds a node only when it sends a command or raises an event.

## Setting Correlation IDs

Create `trace_book.py` in the project root, next to `domain.toml`:

```python
--8<-- "guides/getting-started/tutorial/ch16/domain.py:full"
```

`add_traced_book()` passes a `correlation_id` to `domain.process()`. Every
event the command raises inherits it. `print_trace()` asks the event store's
`build_causation_tree()` for the tree of a correlation ID, which starts at the
first command, and prints one line for each message.

Run the script:

```shell
$ python trace_book.py
Correlation ID: a8fa675f-e3c2-4305-87bc-8880e0e12f2c
Bookshelf.AddBook.v1 (COMMAND)
  Bookshelf.BookAdded.v1 (EVENT)
  Bookshelf.BookFactEvent.v1 (EVENT)
```

## Tracing with the CLI

`protean events trace` prints the same tree from the command line. Pass the
correlation ID that the script printed:

```shell
$ protean events trace a8fa675f-e3c2-4305-87bc-8880e0e12f2c --domain bookshelf
CMD Bookshelf.AddBook.v1 (592b7113-ebbf-43dd-85ed-4449a66751e9) @ 2026-12-22 03:37:18
├── EVT Bookshelf.BookAdded.v1 (bookshelf::book-855b710a-3d3f-49b3-8044-...) @ 2026-12-22 03:37:18
└── EVT Bookshelf.BookFactEvent.v1 (bookshelf::book-fact-855b710a-3d3f-49b3-...) @ 2026-12-22 03:37:18

Causation tree: 3 message(s) for correlation ID 'a8fa675f-e3c2-4305-87bc-8880e0e12f2c'
```

For a correlation ID with no messages, the command prints
`No events found for correlation ID '<id>'`. `--flat` prints the messages as a
table in place of the tree.

## Debugging the Customer's Issue

With the order's correlation ID, the support team can:

1. Find the `ConfirmOrder` command in the trace.
2. See if it produced an `OrderConfirmed` event.
3. See if a `ReserveInventory` command follows `OrderConfirmed`. If it is
   missing, the `OrderEventHandler` method that sends it failed or did not run,
   and the server log holds the handler's error line.

## What We Built

- Understanding of **correlation IDs** and **causation IDs**.
- Using `protean events trace` to visualize causal chains.
- A debugging workflow for tracing production issues.

In the next chapter, we will handle the case where a handler fails
entirely, dead-letter queue management.

## Next

[Chapter 17: Handling Failures with Dead Letter Queues →](17-dead-letter-queues.md)
