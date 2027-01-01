# Use Optimistic Concurrency as a Design Tool

## The Problem

Protean tracks aggregate versions automatically. Every aggregate carries a `_version` field, and when the `UnitOfWork` commits, the framework checks that the version in the database matches what was loaded. If another transaction modified the aggregate in the meantime, the commit raises `ExpectedVersionError`.

Most teams treat `ExpectedVersionError` as a generic infrastructure failure and answer it with "something went wrong, try again":

```
# fragment
from protean import ApplicationService
from protean.exceptions import ExpectedVersionError


class OrderService(ApplicationService, part_of=Order):

    @use_case
    def update_order(self, order_id: str, data: dict) -> Order:
        repo = current_domain.repository_for(Order)
        order = repo.get(order_id)

        order.update_details(**data)
        repo.add(order)
        return order
```

When two users edit the same order concurrently, one of them gets an `ExpectedVersionError`. The API layer catches it and returns a generic HTTP 409:

```
# fragment
# In the API layer
try:
    order_service.update_order(order_id, data)
except ExpectedVersionError:
    return {"error": "Conflict. Please try again."}, 409
```

This is correct mechanically, the version check prevented data corruption. But as an architecture choice, the generic handler is weak. The user sees "try again" with no explanation of what happened, what they lost, or whether trying again will even work.

Worse, the same generic handler is used whether the conflict is:

- Two users changing display settings at the same time (harmless; either value is fine)
- Two users booking the same concert seat (critical; one of them must be told the seat is taken)
- Two users adding items to a shared shopping cart (mergeable; both additions can coexist)

These are fundamentally different situations that deserve fundamentally different responses. A version conflict is not a failure. It is a **signal** that tells you something meaningful about how your domain is being used under contention.

______________________________________________________________________

## The Pattern

Stop treating `ExpectedVersionError` as a generic infrastructure error. Instead, classify version conflicts by their **business meaning** and choose a deliberate response for each category.

There are three categories:

### 1. Last writer wins

The conflict does not matter. Either value is acceptable. Reload the aggregate, apply the change again, and persist.

**Examples:** user preferences, display settings, notification toggles, profile descriptions.

### 2. Conflict means a real problem

The conflict signals that the operation is no longer valid. Reload the aggregate and let its precondition raise a domain-specific exception that tells the user exactly what happened.

**Examples:** seat reservations, inventory allocation, one-time coupon redemption, unique username registration.

### 3. Merge if possible

The conflict does not invalidate the operation, but you cannot blindly overwrite. Load the latest version, check whether the specific change still makes sense, and either apply it or reject it with a clear explanation.

**Examples:** adding items to a shared cart, appending tags to a document, collaborative editing of independent fields.

For **event-sourced aggregates**, version conflicts carry even more weight. The event store uses `_version` to prevent contradictory event sequences from being appended. An `ExpectedVersionError` from the event store is the system working correctly. It prevents an impossible history from being recorded. Silencing it with a blind retry can introduce logical contradictions in the event stream.

______________________________________________________________________

## Applying the Pattern

### Category 1: Last writer wins (retry loop)

When concurrent changes are harmless and either outcome is acceptable, catch the version conflict, reload the aggregate with the latest version, reapply the operation, and commit.

```
class UserPreferences(Aggregate):
    user_id: str = auto(identifier=True)
    theme: str = "light"
    language: str = "en"
    notifications_enabled: bool = True
    sidebar_collapsed: bool = False

    def update_theme(self, theme: str) -> None:
        self.theme = theme
        self.raise_(
            ThemeUpdated(
                user_id=self.user_id,
                theme=theme,
            )
        )

    def toggle_notifications(self, enabled: bool) -> None:
        self.notifications_enabled = enabled
        self.raise_(
            NotificationsToggled(
                user_id=self.user_id,
                enabled=enabled,
            )
        )


class ThemeUpdated(Event, part_of=UserPreferences):
    user_id: str
    theme: str


class NotificationsToggled(Event, part_of=UserPreferences):
    user_id: str
    enabled: bool
```

The application service implements a retry loop. If a version conflict occurs, the operation is safe to retry because each change is independent and idempotent: setting the theme to "dark" produces the same result regardless of how many times it runs. Each attempt runs in its own `UnitOfWork`. A conflict with a concurrent write can surface when the unit of work commits, so the `except` clause sits outside the `with` block. Call the service outside any other unit of work. Inside one of the same domain, each attempt joins the outer unit of work, and the conflict surfaces at the outer commit with no retry. Inside one of another domain, the first attempt raises `TransactionError`.

```
from protean.exceptions import ExpectedVersionError

MAX_RETRIES = 3


class PreferencesService(ApplicationService, part_of=UserPreferences):
    def update_theme(self, user_id: str, theme: str) -> UserPreferences:
        attempt = 1
        while True:
            try:
                # Each attempt is its own transaction. A conflict can surface
                # when the unit of work commits, so the except clause must
                # sit outside the `with` block.
                with UnitOfWork():
                    repo = current_domain.repository_for(UserPreferences)
                    prefs = repo.get(user_id)
                    prefs.update_theme(theme)
                    repo.add(prefs)
                return prefs
            except ExpectedVersionError:
                if attempt == MAX_RETRIES:
                    raise
                attempt += 1
```

Why not retry everything?

A retry loop is appropriate here because `update_theme` is a **set-based operation**. The result depends only on the input, not on the previous state. For additive operations (incrementing a counter, appending to a list), blind retries can produce incorrect results. Always verify that the operation is safe to repeat before adding a retry loop.

### Category 2: Conflict means a real problem (business exception)

When a version conflict means the operation is no longer valid, the caller should get a domain-specific exception instead of a generic "try again." The aggregate's own precondition gives that answer. It raises `SeatAlreadyTaken` when the seat is no longer available.

```
class SeatAlreadyTaken(Exception):
    """Raised when a customer tries to reserve a seat
    that another customer has already reserved."""

    def __init__(self, seat_number: str):
        self.seat_number = seat_number
        super().__init__(f"Seat {seat_number} was just reserved by another customer")


type SeatReservationId = str


class SeatReservation(Aggregate):
    reservation_id: SeatReservationId = auto(identifier=True, max_length=255)
    event_id: str
    seat_number: str
    status: str = "available"
    reserved_by: str | None = None
    reserved_at: datetime.datetime | None = None

    def reserve(self, customer_id: str) -> None:
        """Reserve this seat for a customer."""
        if self.status != "available":
            raise SeatAlreadyTaken(self.seat_number)

        self.status = "reserved"
        self.reserved_by = customer_id
        self.reserved_at = datetime.datetime.now(datetime.UTC)

        self.raise_(
            SeatReserved(
                reservation_id=self.reservation_id,
                event_id=self.event_id,
                seat_number=self.seat_number,
                customer_id=customer_id,
            )
        )


class SeatReserved(Event, part_of=SeatReservation):
    reservation_id: SeatReservationId
    event_id: str
    seat_number: str
    customer_id: str
```

The command handler does not catch `ExpectedVersionError`. Depending on the adapter and the aggregate, the conflict surfaces inside `repo.add` or when the handler's unit of work commits, after the handler method has returned. An `except` clause in the handler either never runs or stops the retry that follows. Instead, the framework catches the conflict and runs the handler again in a fresh unit of work. On the reloaded aggregate, `reserve()` finds that the seat is reserved and raises `SeatAlreadyTaken`. If two customers try to reserve the same seat simultaneously, one succeeds and the other learns that the seat is taken.

```
class ReserveSeat(Command, part_of=SeatReservation):
    reservation_id: SeatReservationId
    customer_id: str


class ReservationCommandHandler(CommandHandler, part_of=SeatReservation):
    @handle(ReserveSeat)
    def reserve_seat(self, command: ReserveSeat):
        repo = current_domain.repository_for(SeatReservation)
        reservation = repo.get(command.reservation_id)
        # If another customer reserves the seat before this commit, the
        # commit raises ExpectedVersionError and the framework runs this
        # handler again. The reload sees the seat taken, and reserve()
        # raises SeatAlreadyTaken.
        reservation.reserve(command.customer_id)
        repo.add(reservation)
```

The API layer can now give the customer a meaningful response:

```
from fastapi import FastAPI
from fastapi.responses import JSONResponse

app = FastAPI()


@app.post("/events/{event_id}/seats/{seat_number}/reserve")
async def reserve_seat(event_id: str, seat_number: str, customer_id: str):
    try:
        domain.process(
            ReserveSeat(
                reservation_id=f"{event_id}-{seat_number}",
                customer_id=customer_id,
            )
        )
        return {"status": "reserved"}
    except SeatAlreadyTaken as exc:
        return JSONResponse(
            status_code=409,
            content={
                "error": (
                    f"Seat {exc.seat_number} was just reserved by another customer"
                ),
                "suggestion": "Please choose a different seat.",
            },
        )
```

The precondition must be complete

The framework's retry is safe here only because `reserve()` checks the seat's status on the reloaded aggregate. If the precondition has a gap, the retry succeeds and double-books the seat. The conflict *is* the answer: another customer reserved the seat first, and the precondition turns that conflict into `SeatAlreadyTaken`. If you turn auto-retry off, the caller gets the raw `ExpectedVersionError` and must translate it.

### Category 3: Merge if possible (conditional retry)

When the operation might still be valid despite the conflict, reload the aggregate, check whether the specific change is still applicable, and either apply it or reject it with a clear explanation.

```
from protean.exceptions import ValidationError


class CartItem(Entity, part_of="SharedCart"):
    product_id: str
    quantity: int = field(min_value=1)


type SharedCartId = str


class SharedCart(Aggregate):
    cart_id: SharedCartId = auto(identifier=True)
    team_id: str
    items: list[CartItem] = field(via="shared_cart_cart_id", default_factory=list)
    max_items: int = 50

    def add_item(self, product_id: str, quantity: int) -> None:
        """Add an item to the shared cart."""
        # Check if item already exists and update quantity
        for item in self.items:
            if item.product_id == product_id:
                item.quantity += quantity
                self.raise_(
                    CartItemUpdated(
                        cart_id=self.cart_id,
                        product_id=product_id,
                        new_quantity=item.quantity,
                    )
                )
                return

        if len(self.items) >= self.max_items:
            raise ValidationError(
                {"items": [f"Cart cannot exceed {self.max_items} items"]}
            )

        self.items.append(
            CartItem(
                product_id=product_id,
                quantity=quantity,
            )
        )
        self.raise_(
            CartItemAdded(
                cart_id=self.cart_id,
                product_id=product_id,
                quantity=quantity,
            )
        )


class CartItemAdded(Event, part_of=SharedCart):
    cart_id: SharedCartId
    product_id: str
    quantity: int


class CartItemUpdated(Event, part_of=SharedCart):
    cart_id: SharedCartId
    product_id: str
    new_quantity: int
```

The application service reloads and checks whether the add-item operation is still valid on the latest version. Two team members adding different items simultaneously should both succeed. Two members adding the same item need the quantities merged correctly.

```
from protean.exceptions import ExpectedVersionError


class SharedCartService(ApplicationService, part_of=SharedCart):
    def add_item(self, cart_id: str, product_id: str, quantity: int) -> SharedCart:
        attempt = 1
        while True:
            try:
                # Each attempt loads the latest version in a fresh
                # transaction. The conflict surfaces when it commits.
                with UnitOfWork():
                    repo = current_domain.repository_for(SharedCart)
                    cart = repo.get(cart_id)

                    # Check if the operation still makes sense
                    # on the latest version
                    is_new = all(i.product_id != product_id for i in cart.items)
                    if is_new and len(cart.items) >= cart.max_items:
                        raise ValidationError(
                            {"items": ["Cart is full. Remove items first."]}
                        )

                    cart.add_item(product_id, quantity)
                    repo.add(cart)
                return cart
            except ExpectedVersionError:
                if attempt == MAX_RETRIES:
                    raise
                # Reload and re-evaluate on the next attempt
                attempt += 1
```

The difference from a simple retry loop (category 1) is the **re-evaluation**. On each attempt, the latest version is loaded and the preconditions are checked again. If another team member's concurrent change pushed the cart past `max_items`, the operation is rejected with a clear reason instead of blindly retried.

______________________________________________________________________

## Framework auto-retry and when it is not enough

Protean automatically retries `ExpectedVersionError` at the `@handle` wrapper level. When a handler raises a version conflict, the framework catches it, waits with exponential backoff, and re-executes the handler in a **fresh `UnitOfWork`**, so the aggregate is re-read at the latest version. This happens transparently, before the error reaches the subscription retry pipeline. By default, the framework retries up to 3 times with 50 ms initial backoff (350 ms worst case).

The retry budget scales with contention, not with load

Under optimistic concurrency, only **one** writer can commit per version of an aggregate. When `k` writers race the *same* aggregate at the *same* moment, they serialise: the first commits immediately, the second needs one retry, the third needs two, and the `k`-th may need up to `k-1` retries. The retries a writer needs therefore scale with the number of **simultaneous contenders on one aggregate**, not with overall throughput.

So the default of 3 is tuned for ordinary contention (a handful of writers touching the same aggregate at once). It is deliberately *not* enough for a **hot aggregate** (a flash-sale SKU, a shared counter, one popular account) where many writers converge on a single item. There, some writers will exhaust the 3 retries and surface `ExpectedVersionError` even though the operation would eventually have succeeded. Exponential backoff spreads contenders out and usually keeps you well under the worst case, but it cannot remove the fundamental one-winner-per-round limit.

Raising `max_retries` treats the symptom. The durable fix is to **remove the hotspot**: serialise writes to the aggregate (single-writer / queue), split it into [smaller aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md) so unrelated changes stop colliding, or use an atomic conditional write for pure counters. Reach for a higher retry budget only when a brief, bounded burst on one aggregate is genuinely expected and unavoidable. Bounded retries are a feature: they fail fast instead of livelocking under sustained contention.

This auto-retry is the right behavior for **category 1** (last writer wins) conflicts. The handler re-reads the aggregate and reapplies the change. Which is safe because either value is acceptable. In many cases, you do not need to write manual retry loops for category 1 scenarios because the framework handles it.

Auto-retry also serves categories 2 and 3, but only when the handler re-checks its preconditions against the reloaded aggregate:

- **Category 2** (conflict means a real problem): The retry reloads the aggregate, and the aggregate's precondition raises a domain-specific exception (e.g., `SeatAlreadyTaken`). The handler does not need to catch anything. Without that precondition, the retry would apply the change again, which is exactly what category 2 conflicts should avoid.
- **Category 3** (merge if possible): The handler must reload the aggregate and re-evaluate preconditions. The framework's fresh `UnitOfWork` gives you the latest aggregate state, but your handler code must implement the merge logic. Simple re-execution works only when the operation is idempotent.

Why a handler should not catch `ExpectedVersionError` itself

Depending on the adapter and the aggregate, a conflict surfaces inside `repo.add` or when the handler's unit of work commits, after the method returns. A `try`/`except` inside the handler either never sees the conflict or catches it and stops the framework's retry. Put the decision in the aggregate's preconditions, which run again on every retry. Code that needs its own retry loop, like the application services in categories 1 and 3, opens a `UnitOfWork` for each attempt and catches the error outside the `with` block.

For auto-retry configuration, see [Version conflict auto-retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry). To disable auto-retry entirely, set `enabled = false` in `[server.version_retry]`.

______________________________________________________________________

## Atomicity guarantee across adapters

The pattern above assumes that `ExpectedVersionError` is raised reliably whenever two writers race on the same aggregate. Whether that assumption holds depends on the repository's adapter. Every first-party adapter checks the expected version **in the same atomic operation as the write**. There is no window in which two writers can both observe the same version and both commit.

| Adapter                  | Mechanism                                                                                                  |
| ------------------------ | ---------------------------------------------------------------------------------------------------------- |
| SQLAlchemy repository    | Conditional `UPDATE ... WHERE _version = :expected` with rowcount verification inside the same transaction |
| Memory repository        | `threading.Lock` serialises the version check and the write                                                |
| Elasticsearch repository | Native `if_seq_no` and `if_primary_term` on the index operation                                            |
| Memory event store       | `threading.Lock` guards the version check and the append in `write_message()`                              |
| MessageDB event store    | Stored-procedure API enforces expected version inside PostgreSQL                                           |

Earlier versions of the SQLAlchemy and memory adapters used a SELECT-then-UPDATE pattern with a time-of-check to time-of-use window. Two concurrent handlers could both pass the `SELECT _version` check and both issue their `UPDATE`. The slower writer would then silently overwrite the faster one without raising `ExpectedVersionError`. That window is now closed. With any first-party adapter, two concurrent writers on the same aggregate always produce one success and one `ExpectedVersionError`.

**What this means for the pattern.** Category 2 handlers (seat reservations, inventory allocation) can trust the version check as the single source of truth for "did someone else get there first?". Before 5.1, a hand-written defensive `SELECT FOR UPDATE` was sometimes needed; today, the adapter's conditional write is sufficient.

**What this means for custom adapters.** A third-party repository or event store implementation must preserve this invariant: the version check and the write must be one atomic step. Implement it using the database's native conditional-write primitive (row-level lock plus `WHERE _version = :expected`, `compare-and-swap`, or equivalent). A SELECT-then-UPDATE shortcut will reintroduce the race and silently discard writes.

______________________________________________________________________

## Anti-Patterns

### Generic catch-all handler

The most common anti-pattern: catching `ExpectedVersionError` at the API boundary and returning a generic message for all conflict types.

```
# fragment
# Anti-pattern: one handler for all conflicts
@app.exception_handler(ExpectedVersionError)
async def handle_version_conflict(request, exc):
    return JSONResponse(
        status_code=409,
        content={"error": "Conflict detected. Please try again."},
    )
```

This tells the user nothing useful. Was their seat taken? Did their cart change? Is their data lost? The caller cannot distinguish between a harmless race condition and a fundamental problem.

### Blind retry on all conflicts

Wrapping every operation in a retry loop without considering the semantics.

```
# fragment
# Anti-pattern: retry without considering the operation type
def with_retry(func, max_retries=3):
    for attempt in range(max_retries):
        try:
            return func()
        except ExpectedVersionError:
            if attempt == max_retries - 1:
                raise
```

This is dangerous for category 2 conflicts (seat booking, inventory reservation). Retrying a failed reservation might succeed on a different version of the aggregate, producing a double booking. It is also wrong for additive operations unless the handler explicitly re-evaluates preconditions on the reloaded aggregate.

How this differs from framework auto-retry

Protean's built-in auto-retry at the `@handle` level **also** retries blindly, which is correct for category 1 conflicts (the vast majority). For categories 2 and 3, the retry is safe only because each attempt reloads the aggregate and runs its preconditions again. Keep those checks in the aggregate, as `reserve()` does in category 2.

### Ignoring version conflicts entirely

Suppressing the error and returning success.

```
# fragment
# Anti-pattern: swallowing the error
def adjust_inventory(product_id, delta):
    try:
        with UnitOfWork():
            repo = current_domain.repository_for(Inventory)
            inv = repo.get(product_id)
            inv.adjust_quantity(delta)
            repo.add(inv)
    except ExpectedVersionError:
        pass  # "It'll sort itself out"
```

It will not sort itself out. The caller believes the operation succeeded. Downstream systems may act on that assumption. Inventory counts will drift from reality.

### Oversized aggregates that amplify contention

When an aggregate is too large, unrelated changes cause spurious version conflicts. If `Order` contains the customer profile, shipping address, payment details, and line items in a single aggregate, then updating the shipping address and adding a line item will conflict even though they have nothing to do with each other.

```
# fragment
# Anti-pattern: large aggregate creates false conflicts
class Order(Aggregate):
    order_id: str = auto(identifier=True)
    # Each field below changes independently
    customer_name: str | None = None
    customer_email: str | None = None
    shipping_address: str | None = None
    items: list[OrderItem] = field(default_factory=list)
    payment_status: str | None = None
    notes: str | None = None
```

Every field shares the same `_version`. Any change to any field increments the version and conflicts with any concurrent change to any other field. The solution is to design smaller aggregates, so that each aggregate's version protects only the data that genuinely must be consistent. See [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md).

______________________________________________________________________

## Summary

| Conflict category     | Business meaning             | Response                                           | Example                                |
| --------------------- | ---------------------------- | -------------------------------------------------- | -------------------------------------- |
| **Last writer wins**  | Either value is fine         | Reload, reapply, commit                            | User preferences, display settings     |
| **Real problem**      | Operation is no longer valid | Raise a domain-specific exception                  | Seat reservation, inventory allocation |
| **Merge if possible** | Operation may still be valid | Reload, re-evaluate preconditions, retry or reject | Shared cart, collaborative tagging     |

| Principle                                     | Practice                                                              |
| --------------------------------------------- | --------------------------------------------------------------------- |
| Version conflicts are signals, not errors     | Classify each conflict by business meaning                            |
| Small aggregates reduce contention            | Fewer fields per aggregate means fewer false conflicts                |
| One aggregate per transaction                 | Do not expand the conflict surface across aggregates                  |
| Event-sourced versions prevent contradictions | Never silently swallow `ExpectedVersionError` on event streams        |
| Handlers own the conflict strategy            | The handler (or application service) decides: retry, reject, or merge |

______________________________________________________________________

Related reading

**Patterns:**

- [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md): Smaller aggregates mean fewer version conflicts.
- [One Aggregate Per Transaction](https://docs.proteanhq.com/dev/patterns/one-aggregate-per-transaction/index.md): Single aggregate per handler reduces contention.
- [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md): Idempotency keys prevent duplicate operations.

**Guides:**

- [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md): Opening a Unit of Work and handling a version conflict.
- [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md): Repository persistence patterns.
- [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry): Framework auto-retry configuration for version conflicts.
