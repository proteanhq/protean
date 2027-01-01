# Expressing Relationships

DDD CQRS ES

Here is how to hold child entities in an aggregate, change and find them, and refer to another aggregate. To learn how an aggregate loads, saves and deletes the objects it holds, see [Object Graphs](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/#object-graphs).

## Hold one child entity

Annotate a field with the child entity, such as `BlogSettings | None`. The aggregate then holds at most one instance of that entity. This guide calls the field a single-child field:

```
class Blog(Aggregate):
    title: str | None = field(max_length=100, default=None)
    settings: "BlogSettings | None" = None


class BlogSettings(Entity, part_of=Blog):
    theme: str | None = field(max_length=50, default=None)
    allow_comments: bool = True
```

Assign the child directly, as in `blog.settings = BlogSettings(...)`.

A child declared later in the module goes in quotes. Protean resolves the name when the domain initializes.

## Hold a list of child entities

Annotate a field with a list of the child entity, such as `list[Comment]`. This guide calls the field a child list:

```
class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
    author: str | None = field(max_length=50, default=None)
```

## Require a child or make it optional

The annotation and the default set whether a child is required. This order needs at least one item, and its shipment and notes are optional:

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

- To require at least one child in a list, declare the field with no default. The constructor, an assignment and a list call such as `items.remove(item)` each raise `ValidationError` when the list would be empty.
- To make a list optional, set `field(default_factory=list)`.
- To make a single child optional, write `Shipment | None = None`.

Pass the required children when you create the order:

```
# fragment
domain.init()

with domain.domain_context():
    order = Order(customer="Ana", items=[OrderItem(sku="A-1")])
    order.items.append(OrderItem(sku="B-2", quantity=2))

    # From child to parent
    item = order.items[0]
    # The Order object
    parent = item.order  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
    # The Order's ID value
    parent_id = item.order_id  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
```

The [association fields reference](https://docs.proteanhq.com/dev/reference/fields/association-fields/#child-entity-annotations) lists every form of the annotation, the `field()` options a child field takes and the declarations that raise.

## Embed a value object

Annotate a field with the value object class. Protean stores the value object inline with the parent, with no identity or table of its own:

```
class Address(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)
    zip_code: str | None = field(max_length=10, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=100, default=None)
    billing_address: Address | None = None
```

The [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) guide shows how to define a value object and assign it.

## Name the link to the parent

Protean adds the link to the child and names it after the parent. `Comment` declares only its own data, and gets a `post_id` field:

```
class Comment(Entity, part_of="Post"):
    content: str | None = field(max_length=500, default=None)
    author: str | None = field(max_length=50, default=None)


class Post(Aggregate):
    title: str | None = field(max_length=100, default=None)
    comments: list[Comment] = field(default_factory=list)
```

To give the link another name, pass `via` to `field()` on the parent:

```
class Product(Aggregate):
    name: str | None = field(max_length=100, default=None)
    sku: str = field(identifier=True, max_length=20)
    reviews: list["Review"] = field(via="reviewed_sku", default_factory=list)


class Review(Entity, part_of=Product):
    content: str | None = field(max_length=1000, default=None)
    rating: int | None = field(min_value=1, max_value=5, default=None)
```

Protean stores the product's `sku` in `reviewed_sku` and loads a product's reviews by that field. `Review` gets no `product_id` field. `review.product` reads `reviewed_sku`, so a new value in it links the review to another product.

`via` can take any name that the child does not use. Here each `OrderItem` stores the order's identity in `order_number`:

```
class OrderItem(Entity, part_of="Order"):
    product_name: str | None = field(max_length=100, default=None)


class Order(Aggregate):
    # Adds the shadow field `order_number` to OrderItem, in place of `order_id`
    items: list[OrderItem] = field(via="order_number", default_factory=list)
```

When two fields of one aggregate hold the same child type, give one of them a `via`, so that each field has its own link. The domain raises `IncorrectUsageError` at init when the two share a link. A new child stores the parent's identity in the link of the field you add it to.

## Add, remove and find children

Use list code. This example calls `append()`, `extend()` and `remove()` on `post.comments`, and filters it with a list comprehension:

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

The [list operations table](https://docs.proteanhq.com/dev/reference/fields/association-fields/#list-operations) gives the effect of each operation and the errors it raises.

- To add or remove children inside a loop, loop over a copy, as in `for comment in list(post.comments)`. Each list call changes the list in place.
- To make several changes and run the invariants once at the end, wrap the calls in [`atomic_change`](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes).
- To read the children in order, call `sorted(post.comments, key=...)`. A database stores no order for them.

A save that adds or removes a child in a child list advances the aggregate's version. When two callers load the same aggregate and each adds a child, the second save raises `ExpectedVersionError`. A command or event handler [retries the conflict](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry) by default.

## Read the parent from a child

Protean adds two fields to each child entity:

- `comment.post` holds the parent object. Protean names it after the class whose field holds the entity.
- `comment.post_id` holds the parent's identity. It is a shadow field, because no class declares it.

Read the children from the parent, and the parent from a child:

```
with domain.domain_context():
    # From parent to child
    post = Post(title="My Post")
    post.comments.append(Comment(content="Great post!", author="alice"))
    comments = post.comments  # List of Comment objects

    # From child to parent
    comment = post.comments[0]
    # The Post object
    post = comment.post  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
    # The Post's ID value
    post_id = comment.post_id  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
```

A child that declares `post` or `post_id` itself raises `IncorrectUsageError`. Remove the declared field, or rename it when it holds other data.

## Build a child entity from a dictionary

A child entity field takes entity objects. Build one from a plain dictionary with `from_dict`:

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

## Limit the children

Set `min_length` and `max_length` on a child list to state the fewest and the most children it holds.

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

## Refer to another aggregate

Store the identity of the other aggregate in a simple field, such as one annotated `str`. A field annotated with an aggregate class raises `IncorrectUsageError`:

```
# fragment
type CustomerId = str


class Order(Aggregate):
    customer_id: CustomerId  # References Customer aggregate
    items: list["OrderItem"] = field(default_factory=list)


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)
    name: str | None = field(max_length=100, default=None)
    email: "Email | None" = None


class Email(ValueObject):
    address: str = field(max_length=254)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
```

Load the other aggregate through its repository when you need it:

```
# fragment
domain.init()

with domain.domain_context():
    jane = Customer(name="Jane", email=Email(address="jane@example.com"))
    domain.repository_for(Customer).add(jane)
    order = Order(customer_id=jane.customer_id)

    customer = domain.repository_for(Customer).get(order.customer_id)
```

To update one aggregate after another changes, raise a [domain event](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md).

## Give an entity's data to another aggregate

An entity that has joined an aggregate [belongs to that aggregate object](https://docs.proteanhq.com/dev/reference/fields/association-fields/#entities-of-another-aggregate), and another aggregate refuses it. Build a new entity for the second aggregate:

1. Remove the entity from the first aggregate.
1. Build a new entity from its values, without its identity. Build a new entity for each enclosed entity too.
1. Add the new entity to the second aggregate.

## Move an entity to another parent

You can take a stored entity out of one parent and assign it to a single-child field of another parent in the same aggregate. A parent in another aggregate [refuses the entity](https://docs.proteanhq.com/dev/reference/fields/association-fields/#entities-of-another-aggregate). The save of the aggregate stores the entity under the new parent, with the entities enclosed in it.

The assignment replaces or clears the entity's link to the old parent, except when the new parent is of a different class and uses another link field. An entity that keeps the old link can lose its row in the save, or load under both parents. The result depends on which of the two parents the save reaches first. Set the old link to `None` before the save, and the entity keeps its row.

To move a stored entity into a child list of another parent in the same aggregate, save the aggregate between the two steps:

1. Remove the entity from its old parent.
1. Save the aggregate. The save deletes the row of the entity.
1. Add the entity to the new parent.
1. Save the aggregate again. The save stores the entity with the entities enclosed in it.

Without the save in step 2, the last save raises `ValidationError` when it reaches the new parent before the old one, because the row of the entity still exists. To store both changes together, run both saves in one `UnitOfWork`.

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
