# Deciding Between Elements

Applies to: DDD · CQRS · Event Sourcing

One of the most critical decisions in Domain-Driven Design is choosing the right domain element type for your concepts. Use the checklists, examples, and decision flows below when you decide whether to model a domain concept as an **Aggregate**, an **Entity**, or a **Value Object**.

## Understanding the Core Differences

### Aggregates

- **Purpose**: Act as consistency boundaries and transaction roots
- **Identity**: Have unique identity (like entities)
- **Mutability**: Mutable - can change state over time
- **Persistence**: Directly persisted and retrieved from storage
- **Access**: Accessed directly from outside the domain
- **Lifecycle**: Manage the lifecycle of contained entities and value objects

### Entities

- **Purpose**: Represent domain concepts with unique identity
- **Identity**: Have unique identity that persists through state changes
- **Mutability**: Mutable - can change state over time
- **Persistence**: Persisted through their parent aggregate
- **Access**: Only accessible through their containing aggregate
- **Lifecycle**: Managed by their containing aggregate

### Value Objects

- **Purpose**: Represent descriptive aspects without identity
- **Identity**: No unique identity - defined by their attributes
- **Mutability**: Immutable - cannot be changed once created
- **Persistence**: Persisted as part of their containing entity/aggregate
- **Access**: Embedded within entities or aggregates
- **Lifecycle**: Managed by their containing entity/aggregate

## Decision Checklists

### Choose an Aggregate when:

- **It's a core business concept**: The concept is central to your domain and represents a significant business entity
- **It needs direct access**: External systems or application services need to interact with it directly
- **It manages a consistency boundary**: Business rules require that certain data changes happen together atomically
- **It controls other entities**: The concept needs to manage the lifecycle of related entities
- **It's a transaction root**: Operations on this concept and its related data should be transactional
- **It has complex business behavior**: The concept encapsulates significant business logic and rules
- **It generates domain events**: Changes to this concept trigger events that other parts of the system react to

### Choose an Entity when:

- **It has unique identity**: The concept has a distinct identity that remains the same throughout its lifecycle
- **Identity matters more than attributes**: Two instances with the same attributes but different identities are considered different
- **It belongs to an aggregate**: The concept is part of a larger aggregate's consistency boundary
- **It needs to change over time**: The concept's attributes can be modified while maintaining its identity
- **It has entity-specific behavior**: The concept has methods that operate on its own state
- **It's accessed through an aggregate**: The concept doesn't need direct external access

### Choose a Value Object when:

- **Identity doesn't matter**: Two instances with the same attributes are considered identical
- **It's descriptive**: The concept describes or measures something (e.g., money, address, email)
- **It should be immutable**: Once created, the concept's values shouldn't change
- **It encapsulates validation rules**: The concept has specific rules about what constitutes valid values
- **It's frequently shared**: Multiple entities might use the same value object instance
- **It represents a atomic concept**: The concept is meaningful only when all its attributes are considered together
- **It simplifies the domain model**: Using this concept as a value object reduces complexity

## Practical Examples

### E-commerce Domain Examples

#### Order (Aggregate)

```
import decimal
from datetime import UTC, datetime


class Order(Aggregate):
    order_number: str = field(max_length=20)
    customer_id: str
    status: str = field(choices=["pending", "confirmed", "shipped"], default="pending")
    total_amount: "Money | None" = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
```

**Why Aggregate?**

- ✅ Core business concept that needs direct access
- ✅ Controls consistency boundary (order items, payments, shipping)
- ✅ Transaction root for order-related operations
- ✅ Generates domain events (OrderCreated, OrderShipped, etc.)

#### OrderItem (Entity)

```
class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1)
    unit_price: "Money | None" = None
    line_total: "Money | None" = None
```

**Why Entity?**

- ✅ Has unique identity (different from other order items)
- ✅ Belongs to Order aggregate's consistency boundary
- ✅ Mutable (quantity, price can change)
- ✅ Accessed through Order aggregate

#### Money (Value Object)

```
class Money(ValueObject):
    amount: decimal.Decimal = field(precision=19, scale=4, min_value=0)
    currency: str = field(max_length=3)

    def add(self, other):
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(amount=self.amount + other.amount, currency=self.currency)
```

**Why Value Object?**

- ✅ Identity doesn't matter (two $10 USD are identical)
- ✅ Immutable by design
- ✅ Encapsulates validation rules (currency matching)
- ✅ Frequently shared across entities
- ✅ Atomic concept (amount + currency together)

### Blog Domain Examples

#### Post (Aggregate)

```
class Post(Aggregate):
    title: str = field(max_length=200)
    content: str | None = None
    author_id: str
    published_at: datetime | None = None
    status: str = field(choices=["draft", "published"], default="draft")
```

#### Comment (Entity)

```
class Comment(Entity, part_of=Post):
    content: str = field(max_length=500)
    author_id: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
```

#### Email (Value Object)

```
from protean import invariant
from protean.exceptions import ValidationError


class Email(ValueObject):
    address: str = field(max_length=255)

    @invariant.post
    def must_contain_an_at_sign(self):
        if "@" not in self.address:
            raise ValidationError({"address": ["Invalid email format"]})
```

## Common Code Smells and Anti-Patterns

### 🚩 Aggregate Red Flags

**Too Many Aggregates**

```
# ❌ Bad: Making every entity an aggregate
class User(Aggregate): ...


class Address(Aggregate): ...  # Should be Value Object


class Phone(Aggregate): ...  # Should be Value Object
```

**God Aggregate**

```
# fragment
# ❌ Bad: Aggregate trying to manage too much
class Order(Aggregate):
    # ... order fields ...
    customer_details: Customer | None = None  # Should reference by ID
    inventory_items: list[InventoryItem] = field(default_factory=list)  # Wrong aggregate boundary
    payment_processor: PaymentGateway | None = None  # Infrastructure concern
```

**Missing Aggregate**

```
# fragment
# ❌ Bad: Entity without an aggregate
class Comment(Entity):
    content: str | None = field(max_length=500, default=None)


# Error: Entity needs to be associated with an Aggregate
```

### 🚩 Entity Red Flags

**Entity as Value Object**

```
# ❌ Bad: Treating entities like value objects
def process_order(order_item_data):
    # Creating new entity instead of referencing existing one
    item = OrderItem(**order_item_data)
    # Should retrieve existing entity by ID
    return item
```

**Direct Entity Access**

```
# fragment
# ❌ Bad: Accessing entity directly instead of through aggregate
item = repository.get_order_item(item_id)  # Wrong!
# Should be: order.get_item(item_id)
```

### 🚩 Value Object Red Flags

**Mutable Value Object**

```
# fragment
# ❌ Bad: Trying to modify value object
address = Address(street="123 Main St", city="NYC")
address.street = "456 Oak Ave"  # Will raise IncorrectUsageError
```

**Value Object with Identity**

```
# fragment
# ❌ Bad: Adding identity to value object
class Money(ValueObject):
    id: str = field(identifier=True, max_length=36)  # Will raise IncorrectUsageError
    amount: decimal.Decimal | None = None
    currency: str | None = None
```

**Primitive Obsession**

```
# ❌ Bad: Using primitives instead of value objects
class User(Aggregate):
    email: str | None = None  # Should be a value object: Email
    phone: str | None = None  # Should be a value object: Phone
    address_line1: str | None = None  # Should be a value object: Address
    address_line2: str | None = None
    city: str | None = None
    postal_code: str | None = None
```

## Team Decision Flow

Use this lightweight process for team discussions about domain element choices:

### Quick Reference

For rapid decisions, use this simplified flowchart:

### Step-by-Step Process

#### Step 1: Identity Check

Does this concept have a unique identity that matters to the business?

*If no → Consider Value Object (go to Step 4)*

*If yes → Continue to Step 2*

#### Step 2: Aggregate Boundary Check

Does this concept need to be accessed directly from outside the domain?

*If yes → Consider Aggregate (go to Step 3)*

*If no → Consider Entity (go to Step 5)*

#### Step 3: Aggregate Validation

- Is this a core business concept?
- Does it need to control a consistency boundary?
- Will it manage other entities/value objects?
- Does it generate important domain events?

*If 3+ yes → Aggregate. Otherwise, reconsider Entity.*

#### Step 4: Value Object Validation

- Can this be immutable?
- Is identity truly irrelevant?
- Does it describe or measure something?
- Are instances with same values identical?

*If 3+ yes → Value Object. Otherwise, reconsider Entity.*

#### Step 5: Entity Validation

- Does it belong to a clear aggregate?
- Does it need to change over time?
- Is identity more important than attributes?
- Does it have entity-specific behavior?

*If 3+ yes → Entity. Otherwise, reconsider the design.*

## When in Doubt

### Default Guidelines

1. **Start with Value Object**: If you're unsure, try modeling as a value object first. It's easier to promote to entity/aggregate later than to demote.
1. **Favor composition**: Prefer value objects embedded in entities over creating new entities.
1. **Question aggregates**: Only create aggregates when you have a clear business justification for direct access and consistency boundaries.
1. **Context matters**: The same concept might be different element types in different bounded contexts.

### Common Patterns

- **Person**: Usually Entity (has identity that matters)
- **Address**: Usually Value Object (descriptive, no identity)
- **Money/Price**: Always Value Object (amount + currency)
- **Email/Phone**: Usually Value Object (format validation)
- **Order/Invoice**: Usually Aggregate (transaction boundary)
- **Line Items**: Usually Entity (part of order/invoice)

Note

Remember: These decisions aren't permanent. As your understanding of the domain evolves, you can refactor elements to better reflect the business reality. Base each decision on the business requirements and what you know about the domain. Technical convenience is not a reason to choose an element type.
