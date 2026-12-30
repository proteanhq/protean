# Expressing Relationships

DDD CQRS ES

Relationships live inside aggregate boundaries

In DDD, associations only connect objects *within the same aggregate cluster*. Aggregates never hold direct object references to other aggregates. They reference each other by identity. This rule keeps transaction boundaries clean and prevents hidden coupling between independently consistent clusters.

See [Cross-Aggregate References](#cross-aggregate-references) for the identity-based pattern.

Protean provides a relationship system for modeling associations between domain entities within an aggregate cluster. Relationships are expressed through the annotation of a field on the parent, which names the child entity. Protean adds the link from the child back to its parent.

## Relationship Types

### One-to-One

A field annotated with a child entity, such as `BlogSettings | None`, represents a one-to-one association between an aggregate and that entity. The aggregate can have at most one instance of the related entity. This guide calls it a single-child field.

```
class Blog(Aggregate):
    title: str | None = field(max_length=100, default=None)
    settings: "BlogSettings | None" = None


class BlogSettings(Entity, part_of=Blog):
    theme: str | None = field(max_length=50, default=None)
    allow_comments: bool = True
```

### One-to-Many

A field annotated with a list of a child entity, such as `list[Comment]`, represents a one-to-many association where an aggregate can contain multiple instances of the entity. This guide calls it a child list.

```
class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
    author: str | None = field(max_length=50, default=None)
```

### Child Entity Annotations

One aggregate can hold several child entity fields:

```
class OrderItem(Entity, part_of="Order"):
    sku: str
    quantity: int = 1


class Shipment(Entity, part_of="Order"):
    carrier: str


class Order(Aggregate):
    customer: str
    items: list[OrderItem]
    shipment: Shipment | None = None
    notes: list["Note"] = field(default_factory=list)


class Note(Entity, part_of=Order):
    text: str
```

The annotation and the default set whether the field is required:

- `items: list[OrderItem]` with no default is required. The constructor, an assignment and a list call such as `items.remove(item)` each raise `ValidationError` when the list would be empty.
- `field(default_factory=list)` makes the list optional, so it starts empty.
- `field(min_length=0)` keeps the list required and accepts an empty list.
- `shipment: Shipment` is required, and `shipment: Shipment | None = None` is optional. A single child with no default is required, with or without `| None`. `shipment: Shipment | None = field(init=False)` is optional.

Protean adds two fields to the child. One is named after the class that declares the field, such as `order` for `Order`, and holds the parent object. The other is the link, such as `order_id`, and stores the parent's identity. The link takes this name whatever the parent's identifier field is called. Pass `field(via="order_ref")` to give the link another name. When a child entity annotation holds the same child type as another field of the parent, each of the two fields needs its own link. One field may keep the default link, and the other names its link with `via`. The domain raises `IncorrectUsageError` at init when the two share a link.

```
# fragment
domain.init()

with domain.domain_context():
    order = Order(customer="Ana", items=[OrderItem(sku="A-1")])
    order.items.append(OrderItem(sku="B-2", quantity=2))

    # From child to parent
    item = order.items[0]
    parent = item.order  # The Order object
    parent_id = item.order_id  # The Order's ID value
```

A child declared later in the module goes in quotes, such as `list["Note"]`. Protean resolves the name when the domain initializes. The [association fields reference](https://docs.proteanhq.com/dev/reference/fields/association-fields/#child-entity-annotations) lists the `field()` options a child field takes and the declarations that raise.

### Value Object Embedding

A field annotated with a value object class embeds the value object. Unlike entity associations, value objects are stored inline with the parent. They don't have their own identity or separate table.

```
class Address(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)
    zip_code: str | None = field(max_length=10, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=100, default=None)
    billing_address: Address | None = None
```

See the [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) guide for details on embedding and initialization.

## Links to the Parent

The parent's field creates the link in the child entity that points back to the parent aggregate. This establishes the inverse relationship and provides access to the parent from the child.

### Automatic Reference Creation

Protean names the fields it adds after the class whose field holds the entity:

```
# fragment
# After registration, Comment automatically gets:
# post     # The parent Post object, named after the class that holds the comments
# post_id  # Shadow field that holds the Post's identity
```

### Explicit Reference Fields

A child declares no field for its parent. `Comment` below declares only its own data, and Protean adds `post` and `post_id`:

```
class Comment(Entity, part_of="Post"):
    content: str | None = field(max_length=500, default=None)
    author: str | None = field(max_length=50, default=None)


class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments: list[Comment] = field(default_factory=list)
```

A child that declares `post` or `post_id` itself raises `IncorrectUsageError`. Remove the declared field, or rename it when it holds other data. To give the link another name, set [`via`](#the-via-parameter) on the parent's field.

### Shadow Fields

Protean stores the parent's identifier in a foreign key attribute on the child. This attribute is a shadow field, because no class declares it:

- Parent object: `comment.post` → Contains the Post object
- Shadow field: `comment.post_id` → Contains the Post's ID value

## Customizing Relationships

### The `via` Parameter

The `via` parameter of `field()` names the foreign key that Protean adds to the child entity, instead of the default naming convention:

```
class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)
    sku: str = field(identifier=True, max_length=20)
    reviews: list["Review"] = field(via="reviewed_sku", default_factory=list)


class Review(Entity, part_of=Product):
    content: str | None = field(max_length=1000, default=None)
    rating: int | None = field(min_value=1, max_value=5, default=None)
```

Without `via`, the foreign key would be `product_id`: the aggregate name followed by `_id`. With `via="reviewed_sku"`, Protean stores the product's `sku` in `reviewed_sku` and loads a product's reviews by that field. Protean adds `reviewed_sku` to `Review`, which gets no `product_id` field. `review.product` reads `reviewed_sku`, so a new value in it links the review to another product.

Two fields of one aggregate can hold the same child type. Give one of them a `via`, so that each field has its own link. A new review stores the product's `sku` in the link of the field you add it to.

`via` can take any name that the child does not use. Here each `OrderItem` stores the order's identity in `order_number`:

```
class OrderItem(Entity, part_of="Order"):
    product_name: str | None = field(max_length=100, default=None)


class Order(Aggregate):
    # Adds the shadow field `order_number` to OrderItem, in place of `order_id`
    items: list[OrderItem] = field(via="order_number", default_factory=list)
```

## Adding, Removing and Finding Children

Add, remove and find children with list code. This example calls `append()`, `extend()` and `remove()` on `post.comments`, and filters it with a list comprehension:

```
domain.init()

with domain.domain_context():
    post = Post(title="New Post")

    # Add comments
    post.comments.append(Comment(content="First comment", author="alice"))
    post.comments.extend(
        [
            Comment(content="Second comment", author="bob"),
            Comment(content="Third comment", author="alice"),
        ]
    )

    # Query within the collection
    alice_comments = [comment for comment in post.comments if comment.author == "alice"]
    bob_comment = next(comment for comment in post.comments if comment.author == "bob")

    # Remove
    post.comments.remove(bob_comment)
```

A save that adds or removes a child in a child list advances the aggregate's version. When two callers load the same aggregate and each adds a child, the second save raises `ExpectedVersionError`. A command or event handler [retries the conflict](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry) by default.

Note

Assign a single child directly, as in `blog.settings = BlogSettings(...)`.

## Changing the List Directly

Reading a child list returns a list that records its changes. Each operation below that adds or removes an entity runs the aggregate's invariants once. The next save stores the result. An operation that breaks an invariant raises and leaves the list as it was.

| Operation                                                     | Behavior                                                              |
| ------------------------------------------------------------- | --------------------------------------------------------------------- |
| `post.comments.append(comment)`                               | Adds one entity                                                       |
| `post.comments.extend(comments)`, `post.comments += comments` | Adds each entity in the list                                          |
| `post.comments.remove(comment)`                               | Removes the entity with the same identity, or raises `ValueError`     |
| `post.comments.pop()`, `post.comments.pop(index)`             | Removes one entity and returns it, or raises `IndexError`             |
| `del post.comments[index]`                                    | Removes one entity, or each entity in a slice                         |
| `post.comments.clear()`                                       | Removes every entity                                                  |
| `post.comments = comments`                                    | Replaces the list: adds the new entities and removes the missing ones |

A database stores no order for the entities. `insert()`, `sort()`, `reverse()`, `*=` and an assignment to an index or a slice raise `NotSupportedError`. Add an entity with `append()`, and read the entities in order with `sorted(post.comments, key=...)`.

`append()`, `extend()` and `+=` raise `IncorrectUsageError` for an entity that the list holds. Those three and an assignment raise it for another object with the identity of an entity in the list. Change the entity in the list instead. They also raise it for an entity given twice.

Each list call changes the list in place. A loop that adds or removes entities reads a copy, as in `for comment in list(post.comments)`.

To make several changes and run the invariants once at the end, wrap the calls in [`atomic_change`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md).

## Bidirectional Navigation

Relationships in Protean are bidirectional, allowing navigation in both directions:

```
with domain.domain_context():
    # From parent to child
    post = Post(title="My Post")
    post.comments.append(Comment(content="Great post!", author="alice"))
    comments = post.comments  # List of Comment objects

    # From child to parent
    comment = post.comments[0]
    post = comment.post  # Post object
    post_id = comment.post_id  # Post's ID value
```

## Build a child entity from a dictionary

A child entity field takes entity objects, and a value object field takes a value object. Build one from a plain dictionary with `from_dict`:

```
# fragment
class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    stats: "Statistic | None" = None


class Statistic(Entity, part_of=Post):
    likes: int | None = None
    dislikes: int | None = None


domain.init()

with domain.domain_context():
    post = Post(title="My Post")
    post.stats = Statistic.from_dict({"likes": 10, "dislikes": 1})
```

An assigned dictionary raises `ValidationError`:

```
# fragment
post.stats = {"likes": 10, "dislikes": 1}
# ValidationError: {'stats': ['Expected a Statistic object and got a dict. Build it with Statistic.from_dict(...).']}
```

To build an aggregate and its children from one nested dictionary, call [`from_dict`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#from_dict) on the aggregate.

## Association Constraints

The annotation states whether a child is required. `items: list[OrderItem]` needs at least one item, and `shipment: Shipment` needs a shipment. `min_length` and `max_length` on a child list set the fewest and the most children it holds.

Write an aggregate invariant for a rule that the annotation and `field()` cannot state. This order refuses two items for the same product:

```
# fragment
class Order(Aggregate):
    items: list["OrderItem"]

    @invariant.post
    def each_product_appears_once(self):
        names = [item.product_name for item in self.items]
        if len(names) != len(set(names)):
            raise ValidationError({"items": ["Each product appears once"]})


class OrderItem(Entity, part_of=Order):
    product_name: str = field(max_length=100)
```

## Cross-Aggregate References

Aggregates are independent consistency boundaries. They should **never** hold direct object references to other aggregates. Doing so would create hidden transactional coupling. A field annotated with an aggregate class raises `IncorrectUsageError`.

Instead, reference another aggregate by storing its identity in a simple field, such as one annotated `str`:

```
# fragment
class Order(Aggregate):
    customer_id: str  # References Customer aggregate
    items: list["OrderItem"] = field(default_factory=list)


class Customer(Aggregate):
    name: str | None = field(max_length=100, default=None)
    email: "Email | None" = None


class Email(ValueObject):
    address: str = field(max_length=254)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
```

When you need to load the referenced aggregate, do so explicitly through its repository:

```
# fragment
domain.init()

with domain.domain_context():
    jane = Customer(name="Jane", email=Email(address="jane@example.com"))
    domain.repository_for(Customer).add(jane)
    order = Order(customer_id=jane.id)

    customer = domain.repository_for(Customer).get(order.customer_id)
```

This keeps each aggregate independently loadable, persistable, and deployable. For keeping aggregates in sync after state changes, use [domain events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md).

## Entities of Another Aggregate

An entity that has joined an aggregate belongs to that aggregate object, also after you remove it. Linking the entity under a parent outside that object raises `IncorrectUsageError`. The rule covers the constructor, an assignment to a child entity field and the list calls.

Protean compares aggregate objects and ignores their identities. These calls raise:

- Adding an entity to a shallow copy of its aggregate. Assigning the single child of the copy back to it, as in `copy_.note = copy_.note`, raises too. Assigning a child list of the copy back to it changes nothing.
- Adding a shallow copy of an entity to another aggregate, when the entity holds enclosed entities. The copy holds the same enclosed entities as the original.
- Adding a deep copy of an entity to another aggregate, from `copy.deepcopy(item)`, `item.model_copy(deep=True)` or `pickle`. The copy belongs to a copy of the original aggregate.
- Adding an entity of one loaded object to a second loaded object of the same aggregate. When a `UnitOfWork` rolls back, an entity added inside it still belongs to the object loaded inside it. Build a new entity for each attempt.
- Passing an entity to a new parent that has not joined the aggregate. Add the new parent to the aggregate first, and then [move the entity](#entities-saved-under-another-parent).

This rule does not cover an assignment to the entity's [parent field](#bidirectional-navigation). On an entity of a state-stored aggregate, assigning a parent from another aggregate there raises nothing, and after a save the entity loads under that parent. On an entity of an event-sourced aggregate, the assignment raises `IncorrectUsageError` outside an `@apply` method, as for any other field.

To give the data to another aggregate, remove the entity from the first one. Then build a new entity from its values, without its identity, and add that to the second. Build a new entity for each enclosed entity too.

## Cascade Behavior

When an aggregate is persisted, all enclosed entities are persisted together as part of the same transaction. When an aggregate is deleted, its enclosed entities are deleted with it. They cannot exist independently.

Removing a stored entity from a child list marks it for deletion during the next persistence operation, unless [another parent has already saved it](#entities-saved-under-another-parent). This holds for the list calls that remove an entity, and for an assigned list that leaves the entity out. Removing an entity that was never stored drops it from the pending changes, so the save writes nothing for it.

The save also deletes the entities enclosed in a removed entity, at every depth. This holds for an entity removed from a child list, and for a single child set to `None` or replaced. The save deletes each row after the rows enclosed in it.

The save keeps an enclosed entity that [another parent has already saved](#entities-saved-under-another-parent). It also keeps a stored enclosed entity that you assign to the single-child field that held the removed entity. The entities enclosed in a kept entity stay with it.

An entity removed from one field of its parent and added to another field keeps its row and the entities enclosed in it.

A stored entity removed from a child list and added back to the same field before the save also keeps its row and the entities enclosed in it. This holds for the removed object. It also holds for a copy that you load through the entity's own repository, when the same entities are stored under both. An entity from a second load of the aggregate [raises](#entities-of-another-aggregate). A copy loaded before an enclosed entity was stored or deleted replaces the stored entity, and the save stores what the copy holds.

A new object with the same identity replaces the stored entity. The save then deletes the entities enclosed in the stored entity, and stores the new object with the entities you gave it. Remove the new object before you add the stored entity back.

When a save has already deleted the entity, adding the removed object back stores it again, together with the entities it holds.

A new object assigned to a single-child field replaces the stored entity when it carries the same identity, also when you set the field to `None` first. The save deletes the stored entity and the entities enclosed in it, and then stores the new object with the entities you gave it. To keep an entity enclosed in the stored entity, assign the new object first. Then add the enclosed entity to its child list, or assign the enclosed entity to its single-child field.

A child entity field that you pass when you build the new object shows only what you passed. Until the save, a field that you leave out shows the entities of the stored entity. The save drops them, together with any edit you made to them. To keep one, pass it when you build the new object, or assign it to its single-child field. The save checks the invariants without the dropped entities, and raises `ValidationError` when an invariant fails.

Assigning the stored object back to a single-child field before the save keeps its row and the entities enclosed in it. Assigning a copy that you load through the entity's own repository also keeps the row. The save writes the field values of the copy only when you edited the copy. An unedited copy with older values leaves the row as it is, and the aggregate in memory shows the older values.

The save does not compare the entities in that copy with the stored ones. An entity stored after the copy was loaded stays stored, and the save does not restore an entity deleted since then. The save raises `ObjectNotFoundError` when you edited an entity in the copy and its row was deleted after the copy was loaded.

### Entities saved under another parent

You can take a stored entity out of one parent and assign it to a single-child field of another parent in the same aggregate. A parent in another aggregate [refuses the entity](#entities-of-another-aggregate). The save of the aggregate stores the entity under the new parent, with the entities enclosed in it.

The assignment replaces or clears the entity's link to the old parent, except when the new parent is of a different class and uses another link field. An entity that keeps the old link can lose its row in the save, or load under both parents. The result depends on which of the two parents the save reaches first. Set the old link to `None` before the save, and the entity keeps its row.

To move a stored entity into a child list of another parent in the same aggregate, save the aggregate between the two steps:

1. Remove the entity from its old parent.
1. Save the aggregate. The save deletes the row of the entity.
1. Add the entity to the new parent.
1. Save the aggregate again. The save stores the entity with the entities enclosed in it.

Without the save in step 2, the last save raises `ValidationError` when it reaches the new parent before the old one, because the row of the entity still exists. To store both changes together, run both saves in one `UnitOfWork`.

## Loading Behavior

Entity associations within an aggregate are loaded **eagerly**. When you retrieve an aggregate with `get`, `get_or_none` or `find_by`, the repository loads its enclosed entities in the same operation. An aggregate that `find()` or `query` returns loads its entities the first time code reads them.

This is by design: an aggregate is a consistency boundary, and partial loading would make it impossible to enforce invariants that span the root and its children.

The parent field of each loaded entity holds the loaded parent object. After `post = repository.get(post_id)`, `post.comments[0].post is post` is true, and the link shows the post's unsaved changes. A child invariant that reads its parent sees that object during the load. The invariant can read the parent's fields and its collections, such as `self.post.comments`. A child you load through its own repository has no loaded parent, so its link fetches the parent on first read.

## Event Sourcing Considerations

For **event-sourced aggregates** (`event_sourced=True`), associations behave differently because state is reconstructed from events rather than loaded from a database:

- Child entity fields start empty after event replay begins and are populated only by `@apply` handlers that process the relevant events.
- There are no database-level foreign keys or joins. Protean rebuilds the aggregate's entire state (including its entities) from its event stream.
- Cross-aggregate references by identity work the same way as in standard aggregates.

______________________________________________________________________

See also

**Concept overview:** [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md): How aggregates define consistency boundaries that contain entities and value objects.

**Related guides:**

- [Entities](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md): Define entities with identity within an aggregate.
- [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md): Embed immutable descriptive objects in aggregates.

**Reference:**

- [Association Fields](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md): Full API reference for child entity fields, their options and the link to the parent.

**Patterns:**

- [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md): Why smaller aggregates lead to better systems.
