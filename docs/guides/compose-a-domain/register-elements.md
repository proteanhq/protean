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
