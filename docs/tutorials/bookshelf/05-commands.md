# Chapter 5: Commands and Handlers

We add an `AddBook` command and a handler that processes it, so books are added
through a formal command interface instead of direct aggregate creation.

!!! note "Alternative: Application Services"
    From here the tutorial sends state changes through Commands and Command
    Handlers. An [Application
    Service](../../guides/change-state/application-services.md) is another way to
    send a request to an aggregate: it receives requests directly and coordinates the
    domain logic. A domain can use both. See the [DDD
    Pathway](../../guides/pathways/ddd.md) for the reading order without commands.

## Defining a Command

So far we have created aggregates directly. In a real application, state
changes arrive as **commands**. Formal requests to do something, named with
imperative verbs:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch05/domain.py:command"
```

A command is an immutable data object. It carries the intent ("add this book")
and the data needed to fulfill it.

## The Command Handler

A **command handler** receives the command and orchestrates the state
change:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch05/domain.py:handler"
```

Notice the pattern: receive command, create aggregate, persist it, return
the result. Each handler method runs in a transaction automatically.

## Dispatching Commands

To dispatch a command, use `domain.process()`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch05/domain.py:usage"
```

We set `command_processing = "sync"` so commands are processed
immediately and `domain.process()` returns the handler's result.

Replace `bookshelf.py` with the Full Source at the end of this page, then run
it:

```shell
$ python bookshelf.py
Book added with ID: a3b2c1d0-...
Retrieved: The Great Gatsby by F. Scott Fitzgerald
Price: $12.99 USD

Total books: 2
  - The Great Gatsby
  - Brave New World

All checks passed!
```

Notice that we never touched the repository directly. The command handler did
that for us. Because the command handler makes the repository calls, a
background server can later process the same command asynchronously (Chapter
12).

## What We Built

- An **`AddBook` command**: an immutable intent object.
- A **`BookCommandHandler`**: receives the command, then creates and persists
  the aggregate.
- **`domain.process()`**: Dispatches commands to their handlers.

In the next chapter, we will add domain events and event handlers so the
system can react automatically when things happen.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it
before you run the chapter.

??? example "bookshelf.py after chapter 5"

    ```python
    --8<-- "guides/getting-started/tutorial/ch05/domain.py:full"
    ```

## Next

[Chapter 6: Events and Reactions →](06-events-and-reactions.md)
