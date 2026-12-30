# Association Fields

Applies to: DDD · CQRS · Event Sourcing

Association fields in Protean are designed to represent and manage relationships between different domain models. Association fields model complex relationships and hide the details of how Protean persists the related data.

Aggregates and Entities can hold associations, but they can never link to another Aggregate directly. Aggregates are transaction boundaries and no transaction should span across aggregates. Read more in [Aggregate concepts](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md).

For a comprehensive guide on relationships, see [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md).

## `HasOne`

Represents an one-to-one association between an aggregate and its entities. This field is used to define a relationship where an aggregate is associated with at most one instance of a child entity.

```
from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class Book(Aggregate):
    title: str = field(max_length=100)
    author: "Author | None" = None


class Author(Entity, part_of="Book"):
    name: str = field(max_length=50)
```

Note

Protean builds a `HasOne` field from the annotation of `author`. The annotation is a string that names the child entity. This is the usual way to avoid circular references. Every part of Protean that links two entities accepts the entity name as a string. Protean resolves the string value to the class at runtime.

The `Author` entity can now be persisted along with the `Book` aggregate:

```
In [1]: book = Book(
   ...:     title="The Great Gatsby",
   ...:     author=Author(name="F. Scott Fitzgerald")
   ...: )

In [2]: domain.repository_for(Book).add(book)
Out[2]: <Book: Book object (id: a4a642d9-87ed-44de-9889-c687466f171b)>

In [3]: domain.repository_for(Book).query.all().items[0].to_dict()
Out[3]:
{'title': 'The Great Gatsby',
 'author': {'name': 'F. Scott Fitzgerald',
  'id': '1f275e92-9872-4d96-b999-4ef0fbe61013'},
 'id': 'a4a642d9-87ed-44de-9889-c687466f171b',
 '_version': 0}
```

Note

Protean adds a `Reference` field to child entities to preserve the inverse relationship - from child entity to aggregate - when persisted. This is visible if you introspect the fields of the Child Entity.

```
In [1]: from protean.utils.reflection import declared_fields, attributes

In [2]: list(declared_fields(Author))
Out[2]: ['name', 'id', 'book']

In [3]: list(attributes(Author))
Out[3]: ['name', 'id', 'book_id']
```

When a repository saves an aggregate, it saves the associated entities in the same transaction. See [Cascade Behavior](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#cascade-behavior).

## `HasMany`

Represents a one-to-many association between two entities. This field is used to define a relationship where an aggregate has multiple instances of a child entity.

```
from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class Post(Aggregate):
    title: str = field(max_length=100)
    body: str | None = None
    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    content: str = field(max_length=50)
    rating: float | None = field(max_value=5, default=None)
```

Protean provides helper methods that begin with `add_` and `remove_` to add and remove child entities from the `HasMany` relationship.

```
In [1]: post = Post(
   ...:     title="Foo",
   ...:     comments=[
   ...:         Comment(content="Bar"),
   ...:         Comment(content="Baz")
   ...:     ]
   ...: )

In [2]: post.to_dict()
Out[2]:
{'title': 'Foo',
 'body': None,
 'comments': [{'content': 'Bar', 'rating': None, 'id': '085ed011-15b3-48e3-9363-99a53bc9362a'},
  {'content': 'Baz', 'rating': None, 'id': '4790cf87-c234-42b6-bb03-1e0599bd6c0f'}],
 'id': '29943ac9-a9eb-497b-b6d2-466b30ecd5f5',
 '_version': -1}

In [3]: post.add_comments(Comment(content="Qux"))

In [4]: post.to_dict()
Out[4]:
{'title': 'Foo',
 'body': None,
 'comments': [{'content': 'Bar', 'rating': None, 'id': '085ed011-15b3-48e3-9363-99a53bc9362a'},
  {'content': 'Baz', 'rating': None, 'id': '4790cf87-c234-42b6-bb03-1e0599bd6c0f'},
  {'content': 'Qux', 'rating': None, 'id': 'b1a7aeda-81ca-4d0b-9d7e-6fe0c000b8af'}],
 'id': '29943ac9-a9eb-497b-b6d2-466b30ecd5f5',
 '_version': -1}
```

The field returns a list, and its `append`, `extend`, `+=`, `remove`, `pop`, `clear` and `del` add and remove child entities too. Assigning a list replaces the child entities. `insert`, `sort`, `reverse`, `*=` and an assignment to an index or a slice raise `NotSupportedError`. The [relationships guide](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#changing-the-list-directly) describes each operation.

You can also use helper methods that begin with `get_one_from_` and `filter_` to filter for specific child entities in the `HasMany` relationship.

`get_one_from_` returns a single entity. It raises `ObjectNotFoundError` if no matching entity for the criteria is found and `TooManyObjectsError` if more than one entity is found.

`filter_<field>` returns a `list` of zero or more matching entities.

```
In [1]: post = Post(
   ...:     title="Foo",
   ...:     comments=[
   ...:         Comment(content="Bar", rating=2.5),
   ...:         Comment(content="Baz", rating=5)
   ...:     ]
   ...: )

In [2]: post.filter_comments(content="Bar", rating=2.5)
Out[2]: [<Comment: Comment object (id: 3b7fd92e-be11-4b3b-96e9-1caf02779f14)>]

In [3]: comments = post.filter_comments(content="Bar", rating=2.5)

In [4]: comments[0].to_dict()
Out[4]: {'content': 'Bar', 'rating': 2.5, 'id': '3b7fd92e-be11-4b3b-96e9-1caf02779f14'}
```

## Child Entity Annotations

A type annotation that names a child entity declares a `HasOne` or `HasMany` field.

| Annotation                                             | Field         | Required                            |
| ------------------------------------------------------ | ------------- | ----------------------------------- |
| `items: list[OrderItem]`                               | `HasMany`     | Yes, and it holds at least one item |
| `items: list[OrderItem] = field(min_length=0)`         | `HasMany`     | Yes, and it accepts an empty list   |
| `items: list[OrderItem] = field(default_factory=list)` | `HasMany`     | No                                  |
| `shipment: Shipment`                                   | `HasOne`      | Yes                                 |
| \`shipment: Shipment                                   | None = None\` | `HasOne`                            |

These declarations raise `IncorrectUsageError` when the class is created:

- `list[OrderItem] | None`. Write `field(default_factory=list)` for an optional list.
- `set[OrderItem]`, `dict[str, OrderItem]` and `list[OrderItem | None]`.
- A list default other than `field(default_factory=list)`, such as `= []`.
- A single child with a default other than `None`, or a `None` default without `| None`.
- An abstract entity, such as `list[BaseItem]` for an entity declared with `abstract=True`.

A quoted child, such as `list["OrderItem"]`, raises on these declarations too. Protean raises when it creates the class, or when the domain initializes for a name it resolves then.

### Options

A child entity field takes these `field()` options. Any other option set to a value other than its default raises `IncorrectUsageError` that names the field and the option. `unique=False` and `identifier=False` pass.

| Option                                      | Meaning on a child entity field                                                                                                                                                                                    |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `min_length`, `max_length`                  | Fewest and most children a list holds. A single child refuses both.                                                                                                                                                |
| `validators`                                | Callables that take the list of children, or the single child when it is set. A `ValueError` or `ValidationError` they raise becomes an error under the field.                                                     |
| `frozen`                                    | Refuses an assignment, each `add_` or `remove_` call and each list call that adds or removes a child after construction. The constructor, a repository load, an event replay and an `@apply` method set the field. |
| `init`                                      | `init=False` leaves the field out of the constructor. A list then needs `default_factory=list`, and a single child needs \`                                                                                        |
| `error_messages`                            | Replaces the text of a check the field has: `required`, `min_length`, `max_length` or `frozen`.                                                                                                                    |
| `description`, `deprecated`, `renamed_from` | Behave as on any field.                                                                                                                                                                                            |
| `via`                                       | Names the link on the child.                                                                                                                                                                                       |

The required check, `min_length`, `max_length` and `validators` run with the `@invariant.post` checks. They run in the constructor, on an assignment, on each `add_` or `remove_` call and on each list call that adds or removes a child. Inside an `atomic_change` block they run once at exit. A refused change leaves the field as it was. When a field check fails in the constructor, the error also names each required child entity field that the call omits.

Before an entity first joins an aggregate, a change to it runs these four checks and skips its `@invariant.post` checks. After you remove an entity from its aggregate, a change to the removed entity runs the checks of that aggregate and skips the entity's own.

Assigning a whole list replaces the children, so the checks count only the children in the assigned list. An `Order` with `max_length=2` that holds two items accepts `order.items = [item_c]` and removes the two.

A repository load builds the aggregate through its constructor, so a stored list that breaks a check raises `ValidationError` on load. A rebuild from events runs the checks once, after the last event. A rebuild from an event store snapshot runs them on the snapshot too. When the snapshot breaks a check, the event store discards the snapshot and replays the events.

A child sits in one field of its parent, once. When a list given to the constructor holds one child twice, an annotated field raises `ValidationError` under the field. A `HasMany("Item")` field accepts that list. An assignment, `append`, `extend` or `+=` that would put a child in the list twice raises `IncorrectUsageError`. The checks raise `ValidationError` under the field when a child is in a second field of the parent. Moving a child from one field to another keeps its row and updates its link on save.

### Children given as dicts

A child entity field, a `HasOne` field and a `HasMany` field take entity objects. A dict raises `ValidationError` under the field, on construction, on assignment and on `append`, `extend`, `+=` and `add_<field>()`. Build one child with `OrderItem.from_dict(...)`. Build the parent and its children from one nested dict with [`from_dict`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#from_dict) on the parent.

### Link to the parent

Protean adds a `Reference` to the child named after the parent, such as `order`. The link field on the child is `<parent>_id`, such as `order_id`, whatever the parent's identifier field is called. `via` replaces that name. With no `via`, the `HasOne` and `HasMany` descriptors use the name `<parent>_<identifier>`, such as `book_isbn` for a `Book` whose identifier is `isbn`.

The parent raises `IncorrectUsageError` when the child declares any of these:

- A field named as the link, such as `order_id`. Pass `via` to name the link apart.
- A field named as the parent, such as `order`.
- Its own `Reference` to the parent.

The parent raises on the first two when its class is created. A `Reference` named as the parent, such as `order`, is a field named as the parent, so the parent raises on it then too. The domain raises at init on a `Reference` to the parent under another name. For a child named by a string, the domain raises on all three at init.

The parent raises `IncorrectUsageError` when `via` names the parent, such as `order`, or another attribute of the child, such as `id`, `sku` or `add_notes`. A name with `__` in it raises too, because a query reads `__` as a lookup. The parent raises when its class is created. For a child named by a string, the domain raises at init.

The domain raises `IncorrectUsageError` at init when a child entity annotation holds the same child type on one link as another field of the parent. The other field can be an annotation, a `HasMany` or a `HasOne`. Give the annotation its own `via`. Two `HasMany` or `HasOne` fields on one link do not raise.

A `HasMany` or `HasOne` field accepts a `Reference` that the child declares when the `Reference` is named after the parent and holds the field's link. The domain raises at init when the child declares a `Reference` to the parent under another name, or a field named after the parent that does not refer to it.

## `Reference`

A `Reference` field establishes the inverse relationship from child entities to their parent aggregate. While `HasOne` and `HasMany` define the forward relationship (parent to child), the `Reference` field enables navigation from child to parent.

Protean adds a `Reference` field to every entity an aggregate holds. The field takes the aggregate's name, such as `post` for `Post`. An entity that a `HasMany` or `HasOne` field holds may declare this `Reference` itself, under the same name. A child held by an annotated field declares none, as `Comment` shows:

```
class Comment(Entity, part_of="Post"):
    content: str | None = field(max_length=500, default=None)


class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments: list[Comment] = field(default_factory=list)
```

### Shadow Fields

A `Reference` field stores the identifier in its link, a foreign key attribute. Protean adds the link as a shadow field named `<field_name>_<id_field>`, such as `post_id`. For a child entity annotation with no `via`, the shadow field is `<parent>_id`.

When one field of the parent holds the child and sets `via`, the `via` field is the link. The `via` name is a shadow field when Protean adds it, and a declared field when the child declares it. When several fields of the parent hold the child, the `Reference` has one link per link name.

```
In [1]: from protean.utils.reflection import attributes

In [2]: list(attributes(Comment))
Out[2]: ['content', 'id', 'post_id']
```

### Custom Shadow Field Names

A `Reference` that the child declares takes a custom shadow field name in `referenced_as`. A child held by an annotated field declares no `Reference`:

```
class OrderItem(Entity, part_of="Order"):
    quantity: int | None = None
```

The `via` option on the parent's field names the shadow field. A `HasOne` or `HasMany` field has to state the same name in `via` as the `Reference` states in `referenced_as`.

```
class Order(Aggregate):
    ordered_at: datetime.datetime | None = None
    # Adds the shadow field `order_number` to OrderItem, in place of `order_id`
    items: list[OrderItem] = field(via="order_number", default_factory=list)
```

## Customizing Foreign Keys with `via`

By default, a `HasMany` or `HasOne` field names the foreign key `<aggregate_name>_<identifier_name>`, such as `customer_email` for a `Customer` whose identifier is `email`. A child entity annotation names it `<aggregate_name>_id`, whatever the identifier is called. The `via` parameter allows you to specify a custom field name for the foreign key relationship:

```
class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)
    reviews: list["Review"] = field(via="product_sku", default_factory=list)


class Review(Entity, part_of=Product):
    content: str | None = field(max_length=1000, default=None)
```

When the foreign key has to match a column name in an existing schema, use the `via` parameter. The `via` field stores the parent's identifier. When no other field of the parent holds the child, the child's `Reference` to its parent reads and writes the `via` field. The child gets no `<aggregate_name>_<identifier_name>` field (`product_id` here) unless another field of the same parent links through that name.

The child of a `HasMany` or `HasOne` field declares the `via` field, and the declared options apply to it. The child can instead declare a `Reference` named after the parent that sets [`referenced_as`](#custom-shadow-field-names) to the `via` name. For a child entity annotation, Protean adds the `via` field, and a child that also declares it raises `IncorrectUsageError`. A parent object given to the child's constructor passes its identifier through the checks of a declared `via` field.

When two fields of one parent hold the same child type through different links:

- Adding a child to a field stores the parent's identifier in that field's link and clears the other link. Protean keeps the other link while the other field holds the child too.
- Removing the child from a field clears that field's link.
- In both cases, a link that the child declares as a field keeps its value when that field is [frozen](https://docs.proteanhq.com/dev/reference/fields/arguments/#frozen) or takes no `None`. A child that keeps the identifier of its parent in both links loads in both fields.
- Assigning a parent object to the `Reference` writes one link. A child held through the other link then holds two identifiers and loads under both parents. To move the child, remove it from one parent and add it to the other.

When both fields are annotations, assigning a parent object writes the link of the field declared first, even if that field sets `via`. When at least one field is a `HasMany` or `HasOne`, the assignment writes the link of the first match in this order:

1. A `HasMany` or `HasOne` field with no `via`
1. An annotated field with no `via`
1. The `HasMany` or `HasOne` field declared first

Assigning `None` to the `Reference`, or deleting it with `del`, clears each link that holds an identifier. Both raise `ValidationError` when one of those links is a declared field that is frozen or takes no `None`. They also raise when the link that a parent assignment writes is such a field. On an event-sourced aggregate and its entities, clearing the last link of a required `Reference` raises too when `raise_()` runs the `@apply` method. A replay accepts `None` in the link field, because a later event can set the link again. A refused change leaves every link as it was.
