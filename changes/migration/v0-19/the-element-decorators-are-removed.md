---
section: true
order: 570
---
## The element decorators are removed

The class statement declares an element, and its class keywords give the options.
These older forms are removed:

| Old form | Error in 0.19 |
| --- | --- |
| An element decorator, such as `@domain.aggregate`, or a call such as `domain.aggregate(Order)` | `AttributeError` |
| `domain.register_database_model(...)` | `AttributeError` |
| An option on `register()`, such as `domain.register(Order, event_sourced=True)` | `TypeError` |
| An import of a `Base*` name of an element kind, such as `BaseAggregate` | `ImportError` |

[`protean upgrade`](../../reference/cli/upgrade.md#what-the-rewrite-changes)
rewrites these forms and lists each
[form it leaves unchanged](../../reference/cli/upgrade.md#forms-the-rewrite-leaves-unchanged).
It reads the source without importing it, so it runs on code that no longer loads:

```shell
protean upgrade src/
```

The command copies these old options to the class statement unchanged and does not report
them: `provider`, `database`, `stream_category`, `published`, `auto_add_id_field` and
`aggregate_cluster`. On the element kinds that the table of old options below lists for
them, the class statement raises `ConfigurationError`, so the rewritten module does not
load. Rename or delete each one as the table says before you run the code.

Before:

```python
# fragment
@domain.aggregate(stream_category="orders")
class Order:
    customer_name = String(max_length=50, required=True)


@domain.command(part_of=Order)
class PlaceOrder:
    customer_name = String(max_length=50, required=True)


class OrderCommandHandler(BaseCommandHandler):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder) -> str:
        order = Order(customer_name=command.customer_name)
        current_domain.repository_for(Order).add(order)
        return order.id


domain.register(OrderCommandHandler, part_of=Order)
```

After:

```python
--8<-- "reference/migration/v0-19/007/domain.py:after"
```

To change a listed form by hand:

1. Add the base class of the element kind as the last base, such as `Aggregate`.
   Import it from `protean`. The
   [element bases](../../reference/domain-elements/element-bases.md) reference
   lists the base of each kind.
2. Move each option to the class statement as a class keyword. Rename, move or
   delete the options in the table after these steps.
3. Delete the decorator, or the options of the `register()` call.
4. Delete the whole `register()` call of these classes, because the call raises
   `IncorrectUsageError`:
    - A class with `abstract=True` in its class statement.
    - A class with `domain=domain` in its class statement.
    - A subclass of a class that has a domain.
    - A class whose `part_of`, `projector_for` or `event_type` is a class that has a
      domain, such as `class OrderCommandHandler(CommandHandler, part_of=Order):` where
      `Order` has `domain=domain`.
5. For any other class outside the domain's folder, do one of these. `domain.init()`
   [registers every class in the folder](../compose-a-domain/register-elements.md#by-folder).
    - Pass `domain=domain` as a class keyword, and delete the `register()` call.
    - Call `domain.register(Order)`.

| Old option | Element kind | Change |
| --- | --- | --- |
| `is_event_sourced` | Aggregate | Rename to `event_sourced` |
| `provider` | Aggregate, projection, subscriber | Rename to `database` |
| `database` | Repository, database model | Rename to `database_type` |
| `schema_name` | Aggregate, entity, projection | Move to a [database model](#stored-names-table-names-and-sql-indexes-move-to-a-database-model) |
| `provider`, `database` | Entity | Delete. The entity [takes the database of its aggregate](#an-entity-takes-no-database-option) |
| `stream_category` | Command handler | Delete. Protean takes the value from the handler's aggregate |
| `published` | Command | Delete |
| `auto_add_id_field` | Process manager | Delete |
| `aggregate_cluster` | Aggregate, entity, command, event | Delete |
| `internal`, `auto_generated` | Every kind | Delete |

The method decorators, such as `@handle`, `@apply` and `@invariant.post`, work as
before. So do the domain's enricher decorators, such as `@domain.event_enricher`.

### Differences between the decorator and the class statement

An element decorator, a call such as `domain.aggregate(Order)` and
`register_database_model()` rebuilt a class that did not inherit from the element base,
directly or through a parent class. The new class had the element base as its only base,
and its name left out the enclosing class. A class statement keeps the other bases and the
enclosing name. `register()` never rebuilt such a class: it raised `NotSupportedError`, as
it does in 0.19. `protean upgrade` reports neither difference, so check the classes that a
removed form rebuilt by hand:

- **A class with a mixin**: The element gains the mixin's methods and annotated fields. In
  `class Book(LabelMixin, Aggregate):`, a `label: str` on `LabelMixin` becomes a stored
  field that the constructor requires. The command also annotates old field calls on the
  mixin, such as `label = String()`, so the element gains those fields too. To keep the
  0.18 behaviour, remove the mixin from the bases. To keep the mixin, pass its required
  fields in each constructor call and add their columns to the table.
- **An event handler, projector, process manager or subscriber declared inside another
  class or a function**: Its qualified name gains the enclosing name, so `shop.H` becomes
  `shop.Outer.H`. The qualified name is the Redis consumer group of each of these kinds. An
  event handler, projector or process manager that reads from the event store keeps its
  position in the stream `position-<qualified name>-<category>`. Under a new name, the
  handler or subscriber starts again from the first message in the stream and repeats its
  side effects. Set `__qualname__` to the old name before you start the 0.19 server. The
  handler or subscriber then continues from the message where it stopped:

```python
# fragment
class Outer:
    class H(EventHandler, part_of=Order):
        __qualname__ = "H"
```
