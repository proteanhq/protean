# Handlers

Command handlers, event handlers, and query handlers process messages. Command and event handlers are associated with aggregates and use the `@handle` decorator. Query handlers are associated with projections and use the `@read` decorator.

**Guides:** [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md) · [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md) · [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md)

______________________________________________________________________

## CommandHandler

Bases: `Element`, `HandlerMixin`, `OptionsMixin`

Base class for command handlers, which process the commands for one aggregate.

Each method marked `@handle(SomeCommand)` processes one command class and changes the aggregate's state. Subscription options control how the server reads the handler's commands.

**Meta Options**

| Option                 | Type                                 | Default  | Description                                                                                                                                                                                                                                                                                     |
| ---------------------- | ------------------------------------ | -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`             | `bool`                               | `False`  | When `True`, the class is a base for other command handlers. A class statement does not register it in a domain.                                                                                                                                                                                |
| `part_of`              | `type` or `str`                      | Required | The aggregate whose commands this handler processes, as the class or its name.                                                                                                                                                                                                                  |
| `stream_category`      | `str`                                | `None`   | Read-only. Derived from the associated aggregate's stream category.                                                                                                                                                                                                                             |
| `timeout`              | seconds or `timedelta`               | `None`   | Default validity window for commands routed to this handler. Overrides the domain-level `command_default_timeout`. A deadline or timeout passed to `domain.process()` overrides it. `None` uses `command_default_timeout`, and when that is unset too, commands get no window.                  |
| `retries`              | `int`                                | `None`   | Maximum retry attempts on a transient exception. Overrides the domain-level `server.transient_retry` config. `None` uses that config.                                                                                                                                                           |
| `backoff`              | `str`                                | `None`   | Delay strategy between retries: `"exponential"`, `"linear"` or `"fixed"`. `None` uses the `server.transient_retry` config.                                                                                                                                                                      |
| `retry_exceptions`     | `type`, `str` or an iterable of them | `None`   | Exception classes or dotted paths treated as transient. They replace the configured set. `None` uses the `server.transient_retry` config. Its default set is `ConnectionError`, `TimeoutError` and `SendError`.                                                                                 |
| `sequential_by`        | `str`                                | `None`   | Name of a direct attribute on every command the handler handles. Registration checks that each command has the attribute, that the stream category has one key, and that the broker supports it. Commands do not pass through the outbox, so Protean does not partition them by this value yet. |
| `subscription_type`    | `SubscriptionType` or `str`          | `None`   | The subscription type (STREAM or EVENT_STORE), as the enum member or its name. `None` uses `server.default_subscription_type`.                                                                                                                                                                  |
| `subscription_profile` | `SubscriptionProfile` or `str`       | `None`   | A built-in profile (PRODUCTION, FAST, BATCH, DEBUG, PROJECTION) as the enum member or its name, or a custom profile name from `[server.profiles]`.                                                                                                                                              |
| `subscription_config`  | `dict`                               | `{}`     | Custom configuration overrides that take precedence over profile defaults.                                                                                                                                                                                                                      |
| `suppress_checks`      | `tuple` of `str`                     | `()`     | Diagnostic codes that `protean check` does not report for this handler.                                                                                                                                                                                                                         |

Configuration Priority (highest to lowest):

```
1. Handler Meta subscription_config
2. Handler Meta subscription_profile
3. Handler Meta subscription_type
4. Server-level handler-specific config
5. Server-level defaults
6. Profile defaults
7. Hardcoded defaults
```

Example::

```
@domain.command_handler(
    part_of=Order,
    subscription_profile=SubscriptionProfile.PRODUCTION,
    subscription_config={"messages_per_tick": 50},
)
class OrderCommandHandler(BaseCommandHandler):
    @handle(PlaceOrder)
    def handle_place_order(self, command):
        pass
```

______________________________________________________________________

## EventHandler

Bases: `Element`, `HandlerMixin`, `OptionsMixin`

Base class for event handlers, which process domain events.

The server engine runs event handlers, except when `event_processing` is `"sync"`. The Unit of Work then runs them as it commits, before the commit returns.

**Meta Options**

| Option                 | Type                                 | Default        | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| ---------------------- | ------------------------------------ | -------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `abstract`             | `bool`                               | `False`        | When `True`, the class is a base for other event handlers. A class statement does not register it in a domain.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `part_of`              | `type` or `str`                      | `None`         | The aggregate whose events this handler processes, as the class or its name. Registration fails unless `part_of` or `stream_category` is set.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `source_stream`        | `str`                                | `None`         | Only events whose origin stream is in this category reach the handler. A value without `::` gets the domain prefix. Only an event store subscription applies this filter.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `stream_category`      | `str`                                | From `part_of` | The stream category to subscribe to. A value without `::` gets the domain prefix (`all_orders` becomes `<domain>::all_orders`). `$all` stays as written.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `retries`              | `int`                                | `None`         | Maximum retry attempts on a transient exception. It overrides the domain-level `server.transient_retry` config. `None` uses that config.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `backoff`              | `str`                                | `None`         | Delay strategy between retries: `"exponential"`, `"linear"` or `"fixed"`. `None` uses the `server.transient_retry` config.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `retry_exceptions`     | `type`, `str` or an iterable of them | `None`         | Exception classes or dotted paths treated as transient. They replace the configured set. `None` uses the `server.transient_retry` config. That config's default set is `ConnectionError`, `TimeoutError` and `SendError`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `sequential_by`        | `str`                                | `None`         | Name of a direct attribute on every event the handler handles. The publisher routes each event to a partition stream for its value of that attribute. The handler never runs two events with the same value at the same time. `domain.init()` raises when a handled event lacks the attribute. It also raises when two handlers set different keys on one stream category. It raises as well when the broker cannot partition streams, except for the inline broker. Partitioning applies only to a stream subscription. An event-store subscription ignores it, and the inline broker treats it as a no-op. `None` declares no key. A stream subscription on a category that another handler partitions still consumes it partition by partition. |
| `subscription_type`    | `SubscriptionType` or `str`          | `None`         | The subscription type (STREAM or EVENT_STORE), as the enum member or its name. `None` uses `server.default_subscription_type`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `subscription_profile` | `SubscriptionProfile` or `str`       | `None`         | A built-in profile (PRODUCTION, FAST, BATCH, DEBUG, PROJECTION) as the enum member or its name, or a custom profile name from `[server.profiles]`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `subscription_config`  | `dict`                               | `{}`           | Custom configuration overrides that take precedence over profile defaults.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `suppress_checks`      | `tuple` of `str`                     | `()`           | Diagnostic codes that `protean check` does not report for this handler.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |

The subscription options combine with server-level settings in a fixed priority order. See the server configuration reference for that order, and the event handlers guide for a walk-through.

Example::

```
@domain.event_handler(
    part_of=Order,
    subscription_profile=SubscriptionProfile.PRODUCTION,
    subscription_config={"messages_per_tick": 50},
)
class OrderEventHandler(BaseEventHandler):
    @handle(OrderPlaced)
    def handle_order_placed(self, event):
        pass
```

A handler that reads every stream from the event store::

```
@domain.event_handler(
    stream_category="$all",
    subscription_type=SubscriptionType.EVENT_STORE,
    subscription_profile=SubscriptionProfile.PROJECTION,
)
class ProjectionBuilder(BaseEventHandler):
    @handle(OrderPlaced)
    def handle_order_placed(self, event):
        pass
```

______________________________________________________________________

## QueryHandler

Bases: `Element`, `HandlerMixin`, `OptionsMixin`

Base class for query handlers, which process queries for one projection and return the result.

A query handler runs synchronously, with no stream category, no subscription configuration and no `UnitOfWork`. Callers run a query with `domain.dispatch()`.

**Meta Options**

| Option            | Type             | Default  | Description                                                                                                    |
| ----------------- | ---------------- | -------- | -------------------------------------------------------------------------------------------------------------- |
| `abstract`        | `bool`           | `False`  | When `True`, the class is a base for other query handlers. A class statement does not register it in a domain. |
| `part_of`         | `type` or `str`  | Required | The projection whose queries this handler answers, as the class or its name.                                   |
| `suppress_checks` | `tuple` of `str` | `()`     | Diagnostic codes that `protean check` does not report for this handler.                                        |

Example::

```
@domain.query_handler(part_of=OrderSummary)
class OrderSummaryQueryHandler(BaseQueryHandler):
    @read(GetOrdersByCustomer)
    def get_by_customer(self, query):
        view = current_domain.view_for(OrderSummary)
        return view.query.filter(
            customer_id=query.customer_id
        ).all()

result = domain.dispatch(GetOrdersByCustomer(customer_id="123"))
```
