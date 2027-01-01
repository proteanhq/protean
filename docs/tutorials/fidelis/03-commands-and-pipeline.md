# Chapter 3: Commands and the Processing Pipeline

Calling `account.deposit()` directly works for in-process code, but
external APIs need a clear contract. Now we introduce **commands**, typed data
objects that represent the intent to do something, and **command handlers**
that receive those commands, load the aggregate from the event store, call the
appropriate domain method, and persist the result.

## Defining Commands

Commands are imperative: they describe what we want to happen.

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch03/domain.py:commands"
```

Commands and events follow different naming conventions:

- **Commands** use imperative verbs: `OpenAccount`, `MakeDeposit`,
  `MakeWithdrawal`.
- **Events** (from the previous chapter) use past tense: `AccountOpened`,
  `DepositMade`, `WithdrawalMade`.

Commands express **intent** ("I want to make a deposit"). Events express
**facts** ("A deposit was made"). This distinction matters. A command can be
rejected, but an event is an immutable record of something that already
happened.

Each command is linked to an aggregate via `part_of=Account`. This tells
Protean which aggregate the command targets.

## The Command Handler

A command handler receives commands and orchestrates the work:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch03/domain.py:command_handler"
```

The command handler follows a consistent pattern:

1. **Load** the aggregate from the repository (or create a new one)
2. **Call** the domain method with data from the command
3. **Save** the aggregate back to the repository

The handler is a thin coordinator. It does not contain business logic. The
aggregate's methods contain the business logic (the `deposit()` and
`withdraw()` methods we wrote in Chapter 2).

!!! tip "current_domain"
    `current_domain` refers to the active domain of the current context.
    Inside handlers, it gives you access to repositories and other
    domain services without passing the domain around explicitly.

## Processing Commands

The `domain.process()` method ties everything together:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch03/domain.py:usage"
```

Run it:

```shell
$ python fidelis.py
Account opened: 5eb04301-f191-4bca-9e49-8e5a948f07f6
Account: Alice Johnson
Balance: $1350.00

All checks passed!
```

## How It Works

When you call `domain.process(OpenAccount(...))`, Protean:

1. Looks up the registered command handler for `OpenAccount`'s
   `part_of` aggregate (`Account`)
2. Calls the matching `@handle(OpenAccount)` method
3. The handler creates the aggregate, raises events, and persists it
4. Events are written to the event store
5. The command handler's return value is returned to the caller

For now we configure synchronous processing:

```python
# fragment
--8<-- "guides/getting-started/es-tutorial/ch03/domain.py:sync_config"
```

The `logging` line sets Protean's log level to `WARNING` before
`domain.init()` configures logging. Protean then prints only warnings and
errors, and the script's output shows only what the script prints.

In Chapter 8, we will switch to asynchronous processing, where the Protean
server handles commands and events in a separate process.

## Stream Categories

Behind the scenes, events are organized into **streams**. Each
aggregate instance has its own stream:

- `fidelis::account-{id}`: Events for a specific account
- `fidelis::account`: The category stream containing all account events

Commands are dispatched through a command stream:

- `fidelis::account:command-{id}`: Commands for a specific account

Stream categories are derived from the aggregate's class name. You
rarely need to think about them, but they become important when
configuring subscriptions in Chapter 8.

## What We Built

- **Commands** (`OpenAccount`, `MakeDeposit`, `MakeWithdrawal`) that
  express intent with typed fields.
- A **Command Handler** that follows the load-mutate-save pattern.
- The **`domain.process()`** pipeline that routes commands to handlers.
- Synchronous processing for development.

The domain now has a clean external contract: submit a command, and
the system handles the rest. Next, we will add business rules that
protect the aggregate from invalid state transitions.

## Full Source

??? example "fidelis.py after chapter 3"

    ```python
    --8<-- "guides/getting-started/es-tutorial/ch03/domain.py:full"
    ```

## Next

[Chapter 4: Business Rules That Never Break →](04-business-rules.md)
