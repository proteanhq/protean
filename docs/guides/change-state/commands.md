# Commands

<span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to define a command, submit it for processing, and control when it runs. To
learn what a command is, see [Commands](../../concepts/building-blocks/commands.md).

## Define a command {#defining-commands}

Subclass `Command`, and name the aggregate that the command changes in `part_of`:

```python hl_lines="13-15"
--8<-- "guides/change-state/006/domain.py:full"
```

Pass `part_of` the aggregate class, or its name as a string when the aggregate comes
later in the module.

Give each field a plain value or a value object as its type. When a command carries a
group of values, declare a value object with the fields the command needs:

```python
# fragment
class OrderLine(ValueObject):
    sku: str
    quantity: int


class PlaceOrder(Command, part_of=Order):
    order_id: OrderId
    lines: list[OrderLine]
```

`OrderId` is the shared type of the order's identity, such as
`type OrderId = str`. `lines` has no default, so the command requires it and refuses
`[]`.

A field whose type names an entity or an aggregate raises `IncorrectUsageError` when
the class statement runs. The check reads unions, type arguments such as `list[Item]`,
and type aliases. A quoted name raises once it resolves, when the class statement runs
or at `domain.init()`. To carry the data of an entity, see
[Carry entity data in a value object](../domain-definition/value-objects.md#projecting-entities-into-value-objects).

A command cannot change after you create it. Create a new command to send other values.

The [`Command` reference][protean.Command] lists every class keyword.
[Read legacy payloads leniently](../evolving-events.md#read-legacy-payloads-leniently)
covers `lenient`.

## Submit a command {#submitting-commands}

Create the command, and pass it to `domain.process()`. Protean finds its
[command handler](./command-handlers.md):

```shell
In [1]: command = PublishArticle(article_id="1")

In [2]: publishing.process(command)
```

In a web application, create and submit the command in the API endpoint, from the data of
the request.

The [`Domain.process` reference][protean.domain.Domain.process] lists every argument, what the
call returns, and the exceptions it raises.

## Handle a command at once or later {#synchronous-vs-asynchronous-processing}

Pass `asynchronous` to choose for one command:

```python
--8<-- "guides/change-state/commands/002/domain.py:modes"
```

To choose for every command, set `command_processing` in `domain.toml`:

```toml
command_processing = "sync"  # or "async"
```

Or set it in code:

```python
# fragment
--8<-- "guides/change-state/commands/003/domain.py:sync_config"
```

An `event_processing` setting makes the same choice for events:

```python
# fragment
--8<-- "guides/change-state/commands/004/domain.py:config"
```

[Protean handles a command at once or later](../../concepts/building-blocks/commands.md#commands-are-handled-at-once-or-later)
compares the two modes.

In a `"sync"` domain, a command that you submit inside a Unit of Work with
`asynchronous=True` runs after the commit.
[`command_processing`](../../reference/configuration/index.md#command_processing) states
the default, and what each setting does with the `asynchronous` argument.
[Recording the result of a call](../../patterns/calling-external-systems-from-handlers.md#recording-the-result-of-a-call)
uses a deferred command.

## Run the server for later commands {#how-asynchronous-processing-works}

Start the Protean server to handle the commands that wait:

```shell
protean server --domain path/to/domain.py
```

The [CLI documentation](../../reference/cli/index.md) lists the options of the command.

The server reads commands from the event store or from a broker, as
[`default_subscription_type`](../../reference/server/configuration.md) sets.
[The server reads waiting commands from the event store or a broker](../../concepts/building-blocks/commands.md#the-server-reads-waiting-commands-from-the-event-store-or-a-broker)
describes both paths.

When you use a broker, follow these rules:

- Set `enabled = true` under [`[outbox]`](../server/outbox.md#enable-the-outbox). The
  outbox publishes an asynchronous command when a `stream` subscription reads the
  command's stream category. With the outbox off, `domain.process()` raises
  `ConfigurationError` for such a command and stores nothing.
- Set `default_subscription_type = "stream"` under `[server]` in a process that submits
  a command and has no command handler for its stream category. When the configuration of
  that process chooses `event_store` for the category, the command gets no outbox row, and
  a `stream` handler in another process never receives it.
- Give every command handler of an aggregate the same subscription type. Command
  handlers in one stream category share one subscription, and it takes its settings from
  the first handler registered.
- Submit the command again when `domain.process()` raises `TransactionError` outside a
  Unit of Work. The write to the outbox failed, and the server never runs the stored
  command.

## Stop a repeated submission from running twice {#idempotency}

The examples from here on use this `Order` aggregate and its commands:

```python
--8<-- "guides/change-state/commands/001/domain.py:elements"
```

1. Configure a Redis connection in `domain.toml`. Without one, Protean accepts the key
   and does not check for a repeat:

    ```toml
    [idempotency]
    redis_url = "redis://localhost:6379/5"
    ttl = 86400       # Seconds an accepted or success entry lives
    error_ttl = 60    # Seconds an error entry lives
    ```

2. Choose a key that identifies the request, and pass it with the command. Send the same
   key when you retry the request:

    ```python
    --8<-- "guides/change-state/commands/001/domain.py:place"
    ```

A repeated key returns the result of the first submission when that one succeeded or
waits for the server, and the handler does not run again. When the first submission
raised an error, a repeat runs the handler again.

The store keeps the result as JSON. When a handler returns a value that JSON cannot
hold, such as a `set`, the store logs a warning and records no result, and a retry with
the same key runs the handler again.

To learn that a submission is a repeat, pass `raise_on_duplicate=True`:

```python
--8<-- "guides/change-state/commands/001/domain.py:place_once"
```

A handler reads the key from the command's metadata:

```python
--8<-- "guides/change-state/commands/001/domain.py:handler"
```

The [`idempotency` section](../../reference/configuration/index.md#idempotency) lists the
settings and their defaults. The
[Command Idempotency](../../patterns/command-idempotency.md) pattern covers the checks
that a handler and a subscription make.

## Set a deadline {#deadlines-and-timeouts}

Give a command a deadline when it is of no use after some time, such as a card charge for
a checkout session that expires. Protean does not run a command whose deadline has
passed.

Pass an absolute `deadline` or a relative `timeout`. Passing both raises
`IncorrectUsageError`:

```python
--8<-- "guides/change-state/commands/003/domain.py:set_deadline"
```

A handler reads the deadline from the command's metadata:

```python
--8<-- "guides/change-state/commands/003/domain.py:read_deadline"
```

A command that this handler submits gets the same deadline, unless the call sets its own:

```python
--8<-- "guides/change-state/commands/003/domain.py:propagation"
```

An event carries no deadline, so a command that an event handler submits gets only a
[default deadline](#default-deadlines). Pass a deadline in that call when the command
needs another.

### Handle an expired command {#what-happens-when-a-command-expires}

With `asynchronous=False`, catch `CommandExpiredError`:

```python
--8<-- "guides/change-state/commands/003/domain.py:expired"
```

For commands that the server handles, set an alert on the `protean.command.expired`
metric. The server skips an expired command and raises nothing to the caller. The
[`CommandExpiredError` reference](../../reference/exceptions.md#commandexpirederror)
states what happens in each mode, and the
[Expiring Stale Commands](../../patterns/expiring-stale-commands.md) pattern helps you
choose a deadline.

### Set a default deadline {#default-deadlines}

Set `timeout` on a command handler to give its commands a deadline:

```python
--8<-- "guides/change-state/commands/005/domain.py:handler_timeout"
```

To cover every command in the domain, set `command_default_timeout` in `domain.toml`:

```toml
command_default_timeout = 30  # Seconds
```

[`command_default_timeout`](../../reference/configuration/index.md#command_default_timeout)
states the order in which Protean looks for a deadline.

---

!!! seealso "See also"
    **Concept overview:** [Commands](../../concepts/building-blocks/commands.md): The role of commands as immutable DTOs expressing intent.

    **Related guides:**

    - [Command Handlers](./command-handlers.md): Processing commands and persisting state changes.
    - [Application Services](./application-services.md): An alternative for synchronous use cases.

    **Patterns:**

    - [Command Idempotency](../../patterns/command-idempotency.md): Ensuring commands can be safely retried without side effects.
    - [Expiring Stale Commands](../../patterns/expiring-stale-commands.md): Choosing which commands need a deadline.
