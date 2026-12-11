# Register elements

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

The domain object is used by the domain's elements to register themselves with
the domain.

## With decorators

```python hl_lines="7-11"
--8<-- "guides/compose-a-domain/002.py:full"
```

The [decorators](../../reference/domain-elements/element-decorators.md) section
lists every domain decorator, with examples.

## Passing additional options

Each element takes options as decorator arguments. The options depend on
the element kind. A [class statement](../../reference/domain-elements/element-decorators.md#class-statements)
takes the same options as class keywords.

```python hl_lines="7"
--8<-- "guides/compose-a-domain/015.py:full"
```

In the above example, the `User` aggregate's default stream category **`user`**
is customized to **`account`**.

Review the [object model](../../reference/domain-elements/object-model.md) to understand
multiple ways to pass these options. Refer to each domain element's
documentation to understand the additional options supported by that element.

See [element decorators](../../reference/domain-elements/element-decorators.md) for the full list of domain elements and their options.

## By folder

`domain.init()` registers each element class in the domain's folder, including
a class with no decorator and no `domain=`. The domain's folder is the folder
that holds the domain file, with every subfolder at any depth.

```text
shop/
├── domain.py        # shop = Domain()
├── orders/
│   └── order.py     # class Order(BaseAggregate)
└── billing/
    ├── domain.toml
    ├── domain.py    # billing = Domain()
    └── invoice.py   # class Invoice(BaseAggregate)
```

Here `shop.init()` registers `Order`. A subfolder that holds a `domain.toml`,
`.domain.toml` or `pyproject.toml` file starts another domain's folder, so
`Invoice` belongs to `billing` alone.

The traversal skips `__pycache__`, every folder whose name starts with a dot,
every folder that holds `pyvenv.cfg` and every symlinked folder. A class in a
skipped folder lies outside every domain's folder.

A folder belongs to one domain. When a second domain calls `init()` on a folder
that overlaps a folder another live domain holds, `init()` raises
`IncorrectUsageError` and names the first domain. `domain.close()` releases the
folder. `init(traverse=False)` claims no folder, so you register each class with
a decorator, `domain=` or `register()`.

These rules apply once a domain holds its folder:

- A class in the folder that names another domain, through `domain=`, a
  `part_of` class or a concrete parent class, raises `IncorrectUsageError`. The
  message names both domains.
- A class statement inside a function in the folder raises
  `IncorrectUsageError` after `init()`. Declare element classes at module level.
- A class that you register with `register()` after `init()` waits for the next
  `init()`. Until then, building it or dispatching a message to it raises
  `IncorrectUsageError`.
- Building a concrete element class that no domain holds raises
  `IncorrectUsageError`. The message lists the folders that live domains hold.
  A shared value object and an event mapped with `register_external_event()`
  build with no domain.
- An abstract class (`abstract=True`) registers in no domain. Use one as a base
  that subclasses share.

Domains share only value objects and events. A value object outside every
domain's folder with no `part_of` serves each domain whose elements name its
class in a field. Each of those domains registers it at `init()`. An event with
no `part_of` needs a mapping from `register_external_event()`, or `init()`
raises `IncorrectUsageError`. When a domain's traversal first imports a concrete
class of any other kind from outside every folder, `init()` raises
`ConfigurationError`.

## Explicit registration

You can also choose to register elements manually.

```python hl_lines="8-11 14"
--8<-- "guides/compose-a-domain/014.py:full"
```

Note that the `User` class has been subclassed from `BaseAggregate`. That is
how Protean understands the kind of domain element being registered. Each type
of element in Protean has a distinct base class of its own.

Also, additional options are now passed in the `register` call to the domain.

See the [object model](../../reference/domain-elements/object-model.md) for details on base classes and registration.
