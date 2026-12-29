# Subscriber Anti-patterns

## 1. Using @handle Decorator Instead of __call__

**Wrong:**
```python
# fragment
from protean import Subscriber, handle

class PaymentSubscriber(Subscriber, stream="payment_gateway"):
    @handle(PaymentReceived)  # Wrong! Subscribers don't use @handle
    def on_payment(self, event):
        pass
```

**Correct:**
```python
class PaymentSubscriber(Subscriber, stream="payment_gateway"):
    def __call__(self, payload: dict) -> None:  # Single entry point
        pass
```

## 2. Expecting Typed Event Objects

**Wrong:**
```python
# fragment
class PaymentSubscriber(Subscriber, stream="payment_gateway"):
    def __call__(self, event: PaymentConfirmed) -> None:  # Wrong type!
        order_id = event.order_id  # Will fail - payload is a dict
```

**Correct:**
```python
class PaymentSubscriber(Subscriber, stream="payment_gateway"):
    def __call__(self, payload: dict) -> None:  # Always dict
        order_id = payload["order_id"]  # Access as dict
```

## 3. Using event_processing Instead of message_processing

**Wrong:**
```python
domain.config["event_processing"] = "sync"  # Wrong config key!
```

**Correct:**
```python
domain.config["message_processing"] = "sync"  # Correct for subscribers
```

## 4. Confusing Subscribers with Event Handlers

**Wrong approach:** Using a subscriber to consume internal domain events.

```python
# fragment
# Wrong: subscribing to internal event streams
class OrderSubscriber(Subscriber, stream="order"):
    def __call__(self, payload: dict) -> None:
        # This should be an event handler, not a subscriber!
        pass
```

**Correct approach:** Use an event handler, `class MyHandler(EventHandler, part_of=Order)`, for internal events, and a subscriber for external broker messages.

## 5. Business Logic in the Subscriber

The examples in this section use this aggregate:

```python
from decimal import Decimal


class Order(Aggregate):
    total_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    amount_paid: Decimal = field(precision=19, scale=4, default=Decimal(0))
    status: str = field(max_length=20, default="PENDING")

    def process_payment(self, amount: Decimal) -> None:
        self.amount_paid = amount
        if self.total_amount > 1000:
            self.status = "REQUIRES_REVIEW"
        else:
            self.status = "PAID"
```

**Wrong:**
```python
class PaymentSubscriber(Subscriber, stream="payment_gateway"):
    def __call__(self, payload: dict) -> None:
        order = domain.repository_for(Order).get(payload["order_id"])
        # Business logic leaking into subscriber!
        if order.total_amount > 1000:
            order.status = "REQUIRES_REVIEW"
        else:
            order.status = "PAID"
        domain.repository_for(Order).add(order)
```

**Correct:** Keep business logic in the aggregate. Subscriber only orchestrates.

```python
class PaymentSubscriber(Subscriber, stream="payment_gateway"):
    def __call__(self, payload: dict) -> None:
        order = domain.repository_for(Order).get(payload["order_id"])
        order.process_payment(payload["amount"])  # Logic in aggregate
        domain.repository_for(Order).add(order)
```

## 6. Letting External Schemas Leak into the Domain

The examples in this section use this aggregate and command:

```python
class Customer(Aggregate):
    name: str = field(max_length=100)
    email: str = field(max_length=254)

class RegisterCustomer(Command, part_of="Customer"):
    name: str = field(max_length=100)
    email: str = field(max_length=254)
```

**Wrong:**
```python
class ERPSubscriber(Subscriber, stream="erp_events"):
    def __call__(self, payload: dict) -> None:
        # Passing external field names directly into domain!
        customer = Customer(
            name=payload["firstName"],  # External schema leaked!
            email=payload["emailAddress"],
        )
```

**Correct:** Translate external schemas at the subscriber boundary.

```python
class ERPSubscriber(Subscriber, stream="erp_events"):
    def __call__(self, payload: dict) -> None:
        # Translate at the boundary
        name = f"{payload['firstName']} {payload['lastName']}"
        email = payload["emailAddress"]
        command = RegisterCustomer(name=name, email=email)
        domain.process(command)
```

## Related

- [Basic Subscriber](./basic-subscriber.md): Correct basic pattern
- [Anti-corruption Layer](./anti-corruption-layer.md): Correct translation pattern
- [Error Handling](./error-handling.md): Proper error handling
- `event-handler`: Internal event consumption (compare/contrast)
