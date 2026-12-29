# Chapter 2: Rich Fields and Value Objects

We enrich our `Book` aggregate with more field types and replace the plain
`float` price with a `Money` value object that captures both amount and
currency.

## Enriching the Book Aggregate

Our Book currently has just `title`, `author`, `isbn`, and `price`. A real
bookstore needs more fields, and a price needs a currency. Start with the
imports and a `Genre` enum:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch02/domain.py:field_imports"
```

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch02/domain.py:genre_enum"
```

### The Money Value Object

A `float` stores only a number, but a price also has a currency. Let's
create a `Money` value object to capture both. A value object is an
immutable object defined by its attributes, with no identity of its own
(see [Value Objects](../../../concepts/building-blocks/value-objects.md)
for more).

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch02/domain.py:money_vo"
```

### The New Book Fields

Now declare `Book` with the new fields, and embed `Money` by naming it in
the annotation of `price`:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch02/domain.py:aggregate"
```

We have added:

- **`Money`** for `price`, in place of `float`.
- **`str`** for `description`, with no `max_length`, so it holds long-form text.
- **`datetime.date`** for `publication_date`, a date without time.
- **`int`** for `page_count`, whole numbers.
- **`bool`** for `in_print`, true/false with a default of `True`.
- **`Genre`** for `genre`, which restricts values to the members of the `Enum`.
- **`list[str]`** for `tags`, a list of strings.

For the complete list of field types and options, see the
[Fields reference](../../../reference/fields/index.md).

When we create a book, we pass a `Money` instance:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch02/domain.py:money_price"
```

The currency defaults to `"USD"` because we set `default="USD"` on the
field. The `price` field now holds both the amount and the currency in one
`Money` value object.

### Constraining with Choices

The `genre` field uses a Python `Enum` to restrict valid values.
Attempting to create a book with an invalid genre raises a `ValidationError`:

```pycon
>>> Book(title="Test", author="Test", genre="ROMANCE")
ValidationError: {'genre': ["Input should be 'FICTION', 'NON_FICTION', ..."]}
```

Protean checks field values when you create or change the aggregate. It
raises an error on an invalid value, so your domain never holds an invalid
aggregate.

## Value Equality

Two value objects with the same attributes are considered equal. Identity does
not matter, only the values:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch02/domain.py:value_equality"
```

## The Address Value Object

Let's also create an `Address` value object for shipping addresses:

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch02/domain.py:address_vo"
```

We will use this in the next chapter when we build the `Order` aggregate.

## Putting It Together

```python
# fragment
--8<-- "guides/getting-started/tutorial/ch02/domain.py:usage"
```

Replace `bookshelf.py` with the Full Source at the end of this page, then run
it:

```shell
$ python bookshelf.py
Book: The Great Gatsby
Price: $12.99 USD
Genre: FICTION, Pages: 180
Tags: ['classic', 'american', 'jazz-age']

Money(12.99, USD) == Money(12.99, USD)? True
Money(12.99, USD) == Money(14.99, USD)? False

Address: 123 Main St, Springfield, IL
Country (default): US

Retrieved: The Great Gatsby, $12.99 USD

All checks passed!
```

The repository saved the `Money` value object and loaded it back unchanged. You
write no extra persistence code for a value object.

## What We Built

- **Rich field types**: `str`, `datetime.date`, `int`, `bool`, `list[str]`, and
  an `Enum` for constraining values.
- **`Money` value object**: An immutable object that groups amount and
  currency together.
- **`Address` value object**: Ready for use in orders.
- **`Money` annotation**: Embeds a value object inside an aggregate.

Our Book aggregate now has more field types and a price that carries its
currency. In the next chapter, we will build the `Order` aggregate with child
entities.

## Full Source

Each chapter's Full Source is a complete file. Replace `bookshelf.py` with it
before you run the chapter.

??? example "bookshelf.py after chapter 2"

    ```python
    --8<-- "guides/getting-started/tutorial/ch02/domain.py:full"
    ```

## Next

[Chapter 3: Entities and Associations →](03-entities-and-associations.md)
