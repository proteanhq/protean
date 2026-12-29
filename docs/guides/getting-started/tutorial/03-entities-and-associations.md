# Chapter 3: Entities and Associations

We build the `Order` aggregate with child entities and associations, giving our
bookstore the ability to take orders.

## The Order Aggregate

A bookstore doesn't just sell books. It takes orders. An order contains
multiple items, has a shipping address, and tracks its status. Let's model it:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch03/domain.py:imports"
```

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch03/domain.py:order_with_status"
```

Notice that:

- `shipping_address` uses the `Address` value object we created in the
  previous chapter.
- `status` uses a Python `Enum` with a default of `PENDING`.
- `items` is a `HasMany` association, built from the `list[...]` annotation. It holds a collection of `OrderItem`
  entities.

## Child Entities

Each order item is an **entity**. An object with its own identity that belongs
to the Order aggregate. Unlike value objects, entities can be individually
tracked:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch03/domain.py:order_item_entity"
```

The `part_of=Order` parameter tells Protean this entity belongs to the Order
aggregate. It cannot exist independently. It is always accessed through its
parent.

## Creating an Order

Let's create an order with items and a shipping address:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch03/domain.py:create_order"
```

Replace `bookshelf.py` with the Full Source at the end of this page, then run
it:

```shell
$ python bookshelf.py
Order for: Alice Johnson
Status: PENDING
Ship to: Portland, OR
Items (2):
  - The Great Gatsby x1 @ $12.99
    Item ID: a1b2c3d4-...
  - Brave New World x2 @ $14.99
    Item ID: e5f6g7h8-...
```

Notice that each `OrderItem` has its own unique ID. That is what makes it an
entity rather than a value object. The entire cluster (Order + OrderItems +
Address) is persisted as a single unit.

## Adding Items After Creation

We can also add items to an existing order:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch03/domain.py:add_items"
```

The output should show:

```
Retrieved order: Alice Johnson
Items: 2
After adding item: 3 items
All checks passed!
```

## What We Built

- An **Order aggregate** with status tracking and a shipping address.
- **OrderItem entities**: Child objects with their own identity, linked
  to the parent Order via `HasMany`.
- An **aggregate cluster**: Order + OrderItems + Address persisted as
  one unit.

Our domain now has two aggregates: `Book` and `Order`. In the next
chapter, we will add business rules that keep these aggregates in a
valid state.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it
before you run the chapter.

??? example "bookshelf.py after chapter 3"

    ```python
    --8<-- "guides/getting-started/tutorial/ch03/domain.py:full"
    ```

## Next

[Chapter 4: Business Rules →](04-business-rules.md)
