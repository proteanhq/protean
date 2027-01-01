# Detection Heuristics

Detailed patterns for identifying each anti-pattern category during a domain audit. Run `protean check --domain=<module>` first. The codes it reports cover part of categories 3, 4 and 7, so the patterns below are for what it cannot see.

## 1. Logic Leak Detection

**What to grep for in handler files:**

```text
# Calculations in handlers
total = ...
price = ... * ...
discount = ...

# Conditionals beyond simple null/existence checks
if len(items) > ...
if status == ...
if amount > ...

# State transitions in handlers
order.status = "PLACED"  # Should be inside aggregate method

# Direct attribute assignment from handler
aggregate.field = command.value  # Multiple of these = logic leak
```

**Threshold**: A handler method with more than ~5 statements beyond `repo.get()`, `aggregate.method()`, `repo.add()` is suspect.

**Not a logic leak**:
- Simple mapping: `order = Order(customer_id=command.customer_id)`
- Logging statements

A single conditional for command routing (`if command.type == "express":`) is a LOW finding. Report it, and say in the description that it only routes.

## 2. Primitive Obsession Detection

**Field group patterns to look for:**

| Pattern | Should be | VO name |
|---------|-----------|---------|
| `amount` + `currency` | a field annotated `Money` | Money |
| `street` + `city` + `state` + `zip_code` | a field annotated `Address` | Address |
| `latitude` + `longitude` | a field annotated `Coordinates` | Coordinates |
| `first_name` + `last_name` | a field annotated `PersonName` | PersonName |
| `start_date` + `end_date` | a field annotated `DateRange` | DateRange |
| `quantity` + `unit` | a field annotated `Measurement` | Measurement |

**Single-field patterns:**

| Pattern | Should be |
|---------|-----------|
| `email: str` with email validator | a field annotated `Email` |
| `phone: str` with phone validator | a field annotated `PhoneNumber` |
| `price: float` without currency | a field annotated `Money` |
| `url: str` with URL validator | a field annotated `Url` |

**Cross-aggregate repetition**: A field group that appears in two or more aggregates is a strong VO candidate.

## 3. Transaction Boundary Violation Detection

**What to grep for:**

```text
# Multiple repository accesses
current_domain.repository_for(AggregateA)
current_domain.repository_for(AggregateB)  # Second aggregate = violation

# Repositories for different types used together
current_domain.repository_for(Order).add(order)
other_repo.add(inventory)  # Different aggregate type
```

**How to confirm**: Check if both repositories are used within the same `@handle` method. A handler file that imports two repository types but uses them in different methods is fine.

`check` reports `COMMAND_HANDLER_CROSS_CLUSTER` when a command handler processes another cluster's command. No `check` rule reports a handler method that loads two aggregate types, so find those by reading the handlers.

## 4. God Aggregate Detection

**What `check` reports**: `AGGREGATE_TOO_LARGE`, when the aggregate's cluster holds more child entities than `[lint] aggregate_size_limit` in the domain config (default 5). Change the limit there if your domain needs a different one.

**Signals this skill adds** (`check` does not count them, so read the aggregate):

| Metric | Warning threshold | Critical threshold |
|--------|------------------|--------------------|
| Field count | 12 | 20 |
| Public method count | 8 | 15 |
| Invariant count | 5 | 10 |
| Lists of child entities | 3 | 5 |
| Lines of code | 100 | 200 |

**Qualitative signals:**
- Fields that could be grouped into unrelated "zones" (order info vs. shipping info vs. billing info)
- Methods that only touch a subset of fields (shipping methods don't touch payment fields)
- Entity types under the same aggregate that don't interact with each other

## 5-11. Remaining Categories

Categories 5 (manual UoW), 6 (direct handler calls), 10 (missing versioning) and 11 (missing events) need nothing beyond the signals in SKILL.md.

**Scattered validation (7)**: Grep for `ValidationError` or `ValueError` in handler and endpoint files. Check if the same validation exists as an `@invariant`. An aggregate with no invariant at all is a separate finding: `check` reports it as `AGGREGATE_NO_INVARIANTS`.

**Circular import risk (8)**: Grep for `part_of=` (without quotes around the value) in command, event, entity, and value object files.

**Mock overuse (9)**: Grep for `Mock`, `MagicMock`, `@patch` in test files. Count the ratio of mocked vs. real domain tests.

## 12. Undeclared Business Rule

Follow [Undeclared business rules](undeclared-rules.md). Do not grep for this category. Read each aggregate and the code that changes it, and compare the rules you find with the declarations that `protean ir show --domain=<module>` lists. Read `idempotent` on each subscriber and projector class, because `ir show` omits it.

## Severity Calibration

When the same code triggers multiple categories, report all of them but group them in the recommendation. For example, a handler that validates, calculates, and modifies two aggregates should be reported as three findings but recommended as one refactoring unit.
