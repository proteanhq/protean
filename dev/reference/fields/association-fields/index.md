# Association Fields

Applies to: DDD · CQRS · Event Sourcing

Association fields in Protean are designed to represent and manage relationships between different domain models. Association fields model complex relationships and hide the details of how Protean persists the related data.

Aggregates and Entities can hold associations, but they can never link to another Aggregate directly. Aggregates are transaction boundaries and no transaction should span across aggregates. Read more in [Aggregate concepts](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md).

For a comprehensive guide on relationships, see [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md).

## One child entity

A field annotated `Child` or `Child | None` holds one child entity. Use it when an aggregate is associated with at most one instance of the child entity.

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

The annotation of `author` is a string that names the child entity. This is the usual way to avoid circular references. Every part of Protean that links two entities accepts the entity name as a string. Protean resolves the string value to the class at runtime.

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

Protean adds a `book` field and a `book_id` link to the child entity, which keep the relationship from the child entity to the aggregate. They are visible if you introspect the fields of the Child Entity.

```
In [1]: from protean.utils.reflection import declared_fields, attributes

In [2]: list(declared_fields(Author))
Out[2]: ['name', 'id', 'book']

In [3]: list(attributes(Author))
Out[3]: ['name', 'id', 'book_id']
```

When a repository saves an aggregate, it saves the associated entities in the same transaction. See [how an aggregate saves its entities](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/#aggregates-save-their-entities-with-them).

## A list of child entities

A field annotated `list[Child]` holds many child entities of one type.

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

List methods add and remove child entities:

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

In [3]: post.comments.append(Comment(content="Qux"))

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

[List operations](#list-operations) describes each operation. An operation raises `IncorrectUsageError` for an entity that belongs to [another aggregate object](#entities-of-another-aggregate).

A list comprehension finds specific child entities:

```
In [1]: post = Post(
   ...:     title="Foo",
   ...:     comments=[
   ...:         Comment(content="Bar", rating=2.5),
   ...:         Comment(content="Baz", rating=5)
   ...:     ]
   ...: )

In [2]: comments = [comment for comment in post.comments if comment.rating == 2.5]

In [3]: comments[0].to_dict()
Out[3]: {'content': 'Bar', 'rating': 2.5, 'id': '3b7fd92e-be11-4b3b-96e9-1caf02779f14'}
```

## List operations

Reading a child list returns a list that records its changes. Each operation below that adds or removes an entity runs the aggregate's invariants once. The next save stores the result. An operation that breaks an invariant raises and leaves the list as it was. Inside an [`atomic_change`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes) block, the invariants run once at the end of the block instead.

| Operation                                                     | Behavior                                                              |
| ------------------------------------------------------------- | --------------------------------------------------------------------- |
| `post.comments.append(comment)`                               | Adds one entity                                                       |
| `post.comments.extend(comments)`, `post.comments += comments` | Adds each entity in the list                                          |
| `post.comments.remove(comment)`                               | Removes the entity with the same identity, or raises `ValueError`     |
| `post.comments.pop()`, `post.comments.pop(index)`             | Removes one entity and returns it, or raises `IndexError`             |
| `del post.comments[index]`                                    | Removes one entity, or each entity in a slice                         |
| `post.comments.clear()`                                       | Removes every loaded entity                                           |
| `post.comments = comments`                                    | Replaces the list: adds the new entities and removes the missing ones |

A child list loads at most as many rows as the `limit` of its child entity, 100 by default. The save deletes only loaded entities, so `clear()` and an assignment leave the rows over the limit in the database. Set `limit=None` on the child entity to load them all.

A database stores no order for the entities. `insert()`, `sort()`, `reverse()`, `*=` and an assignment to an index or a slice raise `NotSupportedError`. Add an entity with `append()`, and read the entities in order with `sorted(post.comments, key=...)`.

A loop that adds or removes entities reads a copy, such as `list(post.comments)`.

`append()`, `extend()` and `+=` raise `IncorrectUsageError` for an entity that the list holds. Those three and an assignment raise it for another object with the identity of an entity in the list. Change the entity in the list instead. They also raise it for an entity given twice.

## Entities of another aggregate

An entity that has joined an aggregate belongs to that aggregate object, also after you remove it. Linking the entity under a parent outside that object raises `IncorrectUsageError`. The rule covers the constructor, an assignment to a child entity field and the list calls.

Protean compares aggregate objects and ignores their identities. These calls raise:

- Adding an entity to a shallow copy of its aggregate. Assigning the single child of the copy back to it, as in `copy_.note = copy_.note`, raises too. Assigning a child list of the copy back to it changes nothing.
- Adding a shallow copy of an entity to another aggregate, when the entity holds enclosed entities. The copy holds the same enclosed entities as the original.
- Adding a deep copy of an entity to another aggregate, from `copy.deepcopy(item)`, `item.model_copy(deep=True)` or `pickle`. The copy belongs to a copy of the original aggregate.
- Adding an entity of one loaded object to a second loaded object of the same aggregate. When a `UnitOfWork` rolls back, an entity added inside it still belongs to the object loaded inside it. Build a new entity for each attempt.
- Passing an entity to a new parent that has not joined the aggregate. Add the new parent to the aggregate first, and then [move the entity](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#entities-saved-under-another-parent).

This rule does not cover an assignment to the entity's [parent field](#reference). On an entity of a state-stored aggregate, assigning a parent from another aggregate there raises nothing, and after a save the entity loads under that parent. On an entity of an event-sourced aggregate, the assignment raises `IncorrectUsageError` outside an `@apply` method, as for any other field.

## Child Entity Annotations

A type annotation that names a child entity declares a child entity field.

| Annotation                                             | Holds                      | Required                            |
| ------------------------------------------------------ | -------------------------- | ----------------------------------- |
| `items: list[OrderItem]`                               | A list of children         | Yes, and it holds at least one item |
| `items: list[OrderItem] = field(min_length=0)`         | A list of children         | Yes, and it accepts an empty list   |
| `items: list[OrderItem] = field(default_factory=list)` | A list of children         | No                                  |
| `shipment: Shipment`                                   | One child                  | Yes                                 |
| \`shipment: Shipment                                   | None\`                     | One child                           |
| \`shipment: Shipment                                   | None = None\`              | One child                           |
| \`shipment: Shipment                                   | None = field(init=False)\` | One child                           |

These declarations raise `IncorrectUsageError` when the class is created:

- `list[OrderItem] | None`. Write `field(default_factory=list)` for an optional list.
- `set[OrderItem]`, `dict[str, OrderItem]` and `list[OrderItem | None]`.
- A list default other than `field(default_factory=list)`, such as `= []`.
- A single child with a default other than `None`, or a `None` default without `| None`.
- An abstract entity, such as `list[BaseItem]` for an entity declared with `abstract=True`.

A quoted child, such as `list["OrderItem"]`, raises on these declarations too. Protean raises when it creates the class, or when the domain initializes for a name it resolves then.

### Options

A child entity field takes these `field()` options. Any other option set to a value other than its default raises `IncorrectUsageError` that names the field and the option. `unique=False` and `identifier=False` pass.

| Option                                      | Meaning on a child entity field                                                                                                                                                     |
| ------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `min_length`, `max_length`                  | Fewest and most children a list holds. A single child refuses both.                                                                                                                 |
| `validators`                                | Callables that take the list of children, or the single child when it is set. A `ValueError` or `ValidationError` they raise becomes an error under the field.                      |
| `frozen`                                    | Refuses an assignment and each list call that adds or removes a child after construction. The constructor, a repository load, an event replay and an `@apply` method set the field. |
| `init`                                      | `init=False` leaves the field out of the constructor. A list then needs `default_factory=list`, and a single child needs \`                                                         |
| `error_messages`                            | Replaces the text of a check the field has: `required`, `min_length`, `max_length` or `frozen`.                                                                                     |
| `description`, `deprecated`, `renamed_from` | Behave as on any field.                                                                                                                                                             |
| `via`                                       | Names the link on the child.                                                                                                                                                        |

The required check, `min_length`, `max_length` and `validators` run with the `@invariant.post` checks. They run in the constructor, on an assignment and on each list call that adds or removes a child. Inside an `atomic_change` block they run once at exit. A refused change leaves the field as it was. When a field check fails in the constructor, the error also names each required child entity field that the call omits.

Before an entity first joins an aggregate, a change to it runs these four checks and skips its `@invariant.post` checks. After you remove an entity from its aggregate, a change to the removed entity runs the checks of that aggregate and skips the entity's own.

Assigning a whole list replaces the children, so the checks count only the children in the assigned list. An `Order` with `max_length=2` that holds two items accepts `order.items = [item_c]` and removes the two.

A repository load builds the aggregate through its constructor, so a stored list that breaks a check raises `ValidationError` on load. A rebuild from events runs the checks once, after the last event. An entity that has not joined the aggregate during that rebuild runs them on each change. A rebuild from an event store snapshot runs them on the snapshot too. When the snapshot breaks a check, the event store discards the snapshot and replays the events.

An annotated field holds a child once, and no other field of the parent holds that child. When a list given to the constructor holds one child twice, the constructor raises `ValidationError` under the field. An assignment, `append`, `extend` or `+=` that would put a child in the list twice raises `IncorrectUsageError`. The checks raise `ValidationError` under the field when a child is in a second field of the parent. Moving a child from one field to another keeps its row and updates its link on save.

### Children given as dicts

A child entity field takes entity objects. A dict raises `ValidationError` under the field, on construction, on assignment and on `append`, `extend` and `+=`. Build one child with `OrderItem.from_dict(...)`. Build the parent and its children from one nested dict with [`from_dict`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#from_dict) on the parent.

Text, a number or an object of another class raises `ValidationError` keyed `_entity` in the same places.

### Link to the parent

Protean adds a field to the child that holds the parent object. The field is named after the class that declares the child entity field, such as `order` for `Order`. The link field on the child is `<parent>_id`, such as `order_id`, whatever the parent's identifier field is called. `via` replaces that name.

The parent raises `IncorrectUsageError` when the child declares any of these:

- A field named as the link, such as `order_id`. Remove the field, or rename it when it holds other data.
- A field named as the parent, such as `order`.
- A field under another name, such as `owner`, that refers to the parent's class.

For the first two, the parent raises when its class is created. For a child named by a string, and for a field such as `owner`, the domain raises at init.

The parent raises `IncorrectUsageError` when `via` names the parent, such as `order`, or another attribute of the child, such as `id` or `sku`. A name with `__` in it raises too, because a query reads `__` as a lookup. The parent raises when its class is created. For a child named by a string, the domain raises at init.

The domain raises `IncorrectUsageError` at init when a child entity annotation holds the same child type on one link as another field of the parent. Give one of the two fields its own `via`.

## Parent object on the child

Protean adds a field that holds the parent object to every entity an aggregate holds. This parent field takes the name of the class whose field holds the entity, such as `post` for `Post`, and enables navigation from child to parent. The child declares no field for the parent, as `Comment` shows:

```
class Comment(Entity, part_of="Post"):
    content: str | None = field(max_length=500, default=None)


class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments: list[Comment] = field(default_factory=list)
```

The parent field takes an object of the parent's class. Any other value raises `ValidationError` keyed `_entity`, in the constructor and on assignment. `None` and the empty values `""`, `[]`, `()` and `{}` set the field to `None`.

### Loaded parent

The parent field of a child that loads with its aggregate holds the loaded parent object. After `post = repository.get(post_id)`, `post.comments[0].post is post` is true, and the field shows the unsaved changes of `post`. A child invariant that reads its parent sees that object during the load. A child that you load through its own repository has no loaded parent, so its parent field fetches the parent on first read.

### Shadow Fields

The parent field stores the parent's identifier in its link, a foreign key attribute. Protean adds the link as a shadow field named `<parent>_id`, such as `post_id`.

When one field of the parent holds the child and sets `via`, the shadow field takes the `via` name. When several fields of the parent hold the child, the parent field has one link per link name.

```
In [1]: from protean.utils.reflection import attributes

In [2]: list(attributes(Comment))
Out[2]: ['content', 'id', 'post_id']
```

### Custom Shadow Field Names

The child declares no shadow field:

```
class OrderItem(Entity, part_of="Order"):
    quantity: int | None = None
```

The `via` option on the parent's field names the shadow field:

```
class Order(Aggregate):
    ordered_at: datetime.datetime | None = None
    # Adds the shadow field `order_number` to OrderItem, in place of `order_id`
    items: list[OrderItem] = field(via="order_number", default_factory=list)
```

## Customizing Foreign Keys with `via`

By default, a child entity field names the foreign key `<aggregate_name>_id`, whatever the identifier is called. The `via` parameter allows you to specify a custom field name for the foreign key relationship:

```
class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)
    reviews: list["Review"] = field(via="product_sku", default_factory=list)


class Review(Entity, part_of=Product):
    content: str | None = field(max_length=1000, default=None)
```

When the foreign key has to match a column name in an existing schema, use the `via` parameter. The `via` field stores the parent's identifier. When no other field of the parent holds the child, the child's parent field reads and writes the `via` field. The child gets no `<aggregate_name>_id` field (`product_id` here) unless another field of the same parent links through that name.

Protean adds the `via` field to the child. A child that also declares it raises `IncorrectUsageError`.

When two fields of one parent hold the same child type through different links:

- Adding a child to a field stores the parent's identifier in that field's link and clears the other link. When both fields are declared with `HasMany(...)` or `HasOne(...)` and the other field holds the child too, Protean keeps the other link.
- Removing the child from a field clears that field's link.
- Two fields declared with `HasMany(...)` or `HasOne(...)` can hold one child, and a save stores the child once. When you remove the child from one field, the other field keeps the child. When you set the second link by assignment, save the parent and load it again before you remove the child. Otherwise the save after the removal deletes the child.
- With `HasMany(...)` or `HasOne(...)`, the child can declare the link as a field. A declared link that is frozen or takes no `None` keeps its value after a removal, and the child loads in both fields again.
- Assigning a parent object to the child's parent field writes the link of the field declared first, even if that field sets `via`. A child held through the other link then holds two identifiers and loads under both parents. To move the child to another parent in the same aggregate, remove it from one parent and add it to the other. A move into a child list needs [a save between the two steps](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#entities-saved-under-another-parent).

Assigning `None` to the child's parent field, or deleting it with `del`, clears each link that holds an identifier.

When the child [declares the `via` field](#declared-link) and that field refuses the parent's identifier, passing the parent object to the child's constructor raises `ValidationError` keyed by the link.

### The name of a link in a query

A query and an `Index` name a link as follows:

| The link                                                                                                                                                                           | Name in a query or an `Index`                                                                                                      |
| ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| An annotated field names it with `via`, it is the only link of the child, and the child has no other field or attribute named `<parent>_<identifier>`                              | `<parent>_<identifier>`, such as `writer_id`. The `via` name raises `KeyError` in a query and `IncorrectUsageError` in an `Index`. |
| Any other link: one with no `via`, one that the child declares, one of several links, or a `via` link of a child that has its own field or attribute named `<parent>_<identifier>` | The name of the link itself                                                                                                        |

A name that is neither a link nor a field of the child raises the same errors.

### A link that the child declares

A field built with `HasMany` or `HasOne` differs from an annotated one in two ways. With no `via`, it links through `<parent>_<identifier>`, such as `writer_code` when the identifier of `Writer` is `code`. With `via`, the child must declare the link that `via` names, and the link keeps the options of that declaration. When the child does not declare it, passing children to the parent's constructor raises `ValidationError` for a `HasMany` field. For a `HasOne` field, the constructor and the save raise nothing, and loading the parent raises `KeyError`. With no `via`, leave the link out of the child. The child's constructor raises `ValidationError` for a required one even when you pass its value, and it stores an identifier longer than its `max_length`.

A declared link that is `frozen` or takes no `None` changes these results:

- Adding the child to another field of the parent, or removing the child from its field, leaves the declared link as it was.
- Assigning `None` to the child's parent field raises `ValidationError` when such a link holds an identifier, or when it is the link that assigning a parent object writes. Every link of the child then stays as it was.

A SQLAlchemy model can give a column type to the default link that `via` replaced, such as `writer_id = sa.Column(sa.String)`. When only `HasMany` or `HasOne` fields hold the child and the model registers before `domain.init()`, Protean can raise no error. The table then has a column that Protean never fills. When an annotated field sets `via`, such a column raises `IncorrectUsageError`, unless the child has another field or attribute named `writer_id`. When the child stores its own field under that name, the type applies to the field. When that field is a value object, the table gets a column that Protean never fills. The [validation rules of a database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#validation-rules) cover the annotated fields.

## Saving child entities

A save of a state-stored aggregate writes the row of the aggregate first, and then its child entities. A save with no change, no added or removed child and no raised event writes nothing and leaves `_version` as it is. Assigning a value to a field counts as a change, also when the field already holds an equal value.

A change to a child at any depth, or adding or removing one, also writes the row of the aggregate. That save advances `_version`, refreshes the `timestamp(on="save")` fields of the aggregate, and raises a fact event when the aggregate sets `fact_events=True`. Two callers that load one aggregate and each add a child therefore [conflict](https://docs.proteanhq.com/dev/reference/guarantees/#persistence-exceptions).

### Order of writes in a list

For each child list field of one parent object, a save makes its writes in this order:

1. It deletes the removed children, each after the entities stored under it.
1. It writes the edited children, in the order the field holds them.
1. It writes the added children.

A child that you edit and also assign again to its field is written once.

The order decides which child can take a value of a `unique=True` field that the same save frees:

| The value is freed by                                                                         | Result for the child that takes it                                               |
| --------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| A child removed from the same field of the same parent object                                 | The save stores it.                                                              |
| An edited child earlier in the field, or any edited child when an added child takes the value | The save stores it.                                                              |
| An edited child later in the field, on a SQL database                                         | The database raises its unique-constraint error.                                 |
| An edited child later in the field, on the memory or Elasticsearch database                   | The save stores both changes, because these databases have no unique constraint. |
| An edited child later in the field, when the unique field holds a value object                | The save raises `ValidationError` on every database.                             |

When the save raises, change the later child and save the aggregate, then change the other child and save again.

### Removed and replaced children

A save deletes a child that you remove from a list, and a single child that you replace or set to `None`. It deletes the entities enclosed in that child too, at every depth.

| Change before the save                                                                                      | Result of the save                                                                                                                                                                                                                                                                                                                                       |
| ----------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A stored child moves from one field of its parent to another                                                | The child keeps its row and its enclosed entities. A child that a single child field held before is deleted with its enclosed entities.                                                                                                                                                                                                                  |
| A removed child goes back to the same field                                                                 | The child keeps its row and its enclosed entities.                                                                                                                                                                                                                                                                                                       |
| A new object with the identity of the stored child goes into a single child field, directly or after `None` | The save deletes the stored child and its enclosed entities, and stores the new object with the entities you gave it. While another `HasOne(...)` field of the same parent holds the stored child, the save raises `ValidationError` and [writes nothing](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/#replaced-single-children). |
| A new object with the identity of a removed child goes into the same list field                             | The same.                                                                                                                                                                                                                                                                                                                                                |

Until the save, a child entity field that you leave out of the new object shows the entities of the stored child. The save deletes them. For a new object in a single child field, the save checks the invariants without them and raises `ValidationError` when one fails. For a new object in a list field of a stored parent, the save does not make this check. When an invariant fails without them, the save succeeds and the next `get()` raises `ValidationError`.

The [aggregates page](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/#aggregates-save-their-entities-with-them) covers copies, and the [relationships guide](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#entities-saved-under-another-parent) covers children saved under another parent.

### Child entities in a fact event

The repository raises the fact event of a state-stored aggregate after it saves the child entities, so the event holds the stored timestamps of each child. Event enrichers run on the fact event at that point. The save does not store a change that an enricher makes to a child entity.

When the save of a child or an enricher raises, the aggregate holds no fact event for that save. When the caller catches the error inside a `UnitOfWork` that commits, the children already saved stay stored. The next `add()` of the same object that succeeds raises the fact event.

### Foreign keys you add between children

Protean creates no foreign keys. You can add one from a child of a list field to another child of the same field, or to an entity stored under that child. A save can then remove a child and also change an edited child's link to it. The delete runs while the stored link still refers to the removed row, so the action of the constraint decides the result:

| Constraint                                                                | Result of the save                                                                               |
| ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| No `ON DELETE` action                                                     | The database raises its foreign key error.                                                       |
| `ON DELETE CASCADE`                                                       | The database deletes the row of the edited child too, and the save raises `ObjectNotFoundError`. |
| `ON DELETE SET NULL`                                                      | The save stores both changes.                                                                    |
| `DEFERRABLE INITIALLY DEFERRED` with no `ON DELETE` action, on PostgreSQL | The save stores both changes.                                                                    |

With the first two, change the link and save the aggregate, then remove the child and save again.

## Children passed to a constructor that raises

When the constructor of an aggregate or an entity raises, Protean restores each child entity passed to it as a field value, and each loaded child below it. The child gets back the root, owner, parent identifier and field values it had before the call. A child that another aggregate holds stays with that aggregate. Two things stay as the call left them:

- The identifier of a child that was saved during the call.
- A change that your own constructor code makes to the other aggregate: a new value in one of its fields, or a child added or removed.
