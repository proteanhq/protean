---
name: audit-domain
description: >
  Run a comprehensive design-quality audit on a Protean domain codebase. Scans for anti-patterns,
  modeling smells, and convention violations, then produces a prioritized report with links to
  refactoring skills. Use when the user says "audit my domain", "check domain quality",
  "find anti-patterns", "review my code", "domain health check", "what should I refactor",
  "code review my domain", "find design issues", or when onboarding to an unfamiliar Protean codebase
  and wanting a quick quality assessment.
license: Apache-2.0
compatibility: "Requires Python 3.12+, protean framework"
metadata:
  author: proteanhq
  version: "0.1"
  category: workflow
  composes: [aggregate, command-handler, event-handler, value-object, repository]
  diagnostic_codes:
    - AGGREGATE_NO_INVARIANTS
    - AGGREGATE_TOO_LARGE
    - AGGREGATE_WITHOUT_COMMAND_HANDLER
    - COMMAND_HANDLER_CROSS_CLUSTER
    - EVENT_HANDLER_FOREIGN_EVENT
    - HANDLER_PERSISTS_AND_CALLS_OUT
    - HANDLER_TOO_BROAD
---

# Audit Domain

Scan a Protean domain codebase for design-quality issues, anti-patterns, and convention violations.
Produces a prioritized report linking each finding to the appropriate refactoring skill.

## What this produces

| Output | Purpose |
|--------|---------|
| **Finding list** | Each anti-pattern found, classified by severity and category |
| **Prioritized report** | Findings grouped by severity (CRITICAL > HIGH > MEDIUM > LOW) |
| **Refactoring links** | Each finding links to the skill that fixes it |
| **Summary statistics** | Aggregate counts, handler counts, issue breakdown |

## Start with `protean check`

`protean check` finds part of what this audit looks for. Run it first and record what it reports:

```bash
protean check --domain=<module>
```

If the module defines more than one domain, name the one to audit after a colon, for example `--domain=myapp.domain:billing`.

Through the MCP server, call the `check` tool instead. Do not pass `--level=warning` here. Several of the codes below are info level, and `--level=warning` would hide them.

| Code | Level | What it reports | Severity | Fix |
|------|-------|-----------------|----------|-----|
| `COMMAND_HANDLER_CROSS_CLUSTER` | warning | A command handler processes another cluster's command | HIGH | [command-handler](../command-handler/SKILL.md) |
| `EVENT_HANDLER_FOREIGN_EVENT` | warning | An event handler reacts to another cluster's event | MEDIUM | [event-handler](../event-handler/SKILL.md) |
| `AGGREGATE_TOO_LARGE` | info | The aggregate's cluster has more child entities than `[lint] aggregate_size_limit` (default 5) | MEDIUM, or HIGH with the category 4 signals | [split-aggregate](../split-aggregate/SKILL.md) |
| `HANDLER_PERSISTS_AND_CALLS_OUT` | info | A handler method persists and then calls an external system while the transaction is open | MEDIUM | [command-handler](../command-handler/SKILL.md) |
| `AGGREGATE_NO_INVARIANTS` | info | The aggregate declares no invariant | LOW | [add-validation](../add-validation/SKILL.md) |
| `HANDLER_TOO_BROAD` | info | A command or event handler handles more message types than `[lint] handler_breadth_limit` (default 5) | LOW | [command-handler](../command-handler/SKILL.md), [event-handler](../event-handler/SKILL.md) |

Report each of these codes at the severity in the table. `check` prints other diagnostics too, such as errors and naming and wiring codes. Report those at their level: an error as CRITICAL, a warning as MEDIUM, and an info diagnostic as LOW. The element skills cover their fixes.

## Detection categories

`check` has no rule for most of these categories, and it does not look at endpoints or tests, so they need a reading of the code. Scan for them in order. Each has a detection heuristic and a linked fix. Where a finding is one `check` already reported, record it once, with its code.

### 1. Logic leak: business logic outside aggregates

**Detect**: Handler methods (`@handle`) with more than ~5 lines of logic beyond load/persist.
Look for conditionals, calculations, state checks, or validation in handlers, services, or endpoints.

**Signals**:
- `if` statements in handler methods (beyond simple error checks)
- Arithmetic or string operations in handlers
- Multiple attribute assignments on an aggregate from inside a handler
- `raise ValidationError` or `raise ValueError` in handlers or endpoints

**Severity**: HIGH
**Fix**: [refactor-move-logic-to-aggregate](../refactor-move-logic-to-aggregate/SKILL.md)

### 2. Primitive obsession: missing value objects

**Detect**: Groups of fields that always appear together, or bare `str`/`float`/`int`
fields representing domain concepts that deserve their own type.

**Signals**:
- Field groups: `amount` + `currency`, `street` + `city` + `zip_code` + `state`
- Fields with `_email`, `_phone`, `_url` suffixes
- `float` fields representing money
- `str` fields with validators that could be a VO (email, phone, URL patterns)
- Same field group repeated across multiple aggregates/entities

**Severity**: MEDIUM
**Fix**: [refactor-extract-value-object](../refactor-extract-value-object/SKILL.md)

### 3. Transaction boundary violation: multiple aggregates per handler

**Detect**: Handler methods that call `repository.add()` or `domain.repository_for()` for
more than one aggregate class.

**Signals**:
- `current_domain.repository_for(X).add()` calls on more than one aggregate type
- Multiple `domain.repository_for(X)` calls in one handler
- Loading and mutating a second aggregate inside a handler

**Severity**: CRITICAL
**Fix**: [refactor-introduce-events](../refactor-introduce-events/SKILL.md)

### 4. God aggregate: oversized aggregate root

**Detect**: `check` reports `AGGREGATE_TOO_LARGE` when the aggregate's cluster holds more child entities than `[lint] aggregate_size_limit` (default 5). That is the only size rule the framework enforces.

**Signals this skill adds** (`check` does not count these, so judge them by reading the aggregate):
- More than 12-15 fields on a single aggregate
- More than 8-10 public methods
- More than 5 invariants
- Unrelated groups of fields (e.g., order fields + shipping fields + payment fields)
- Several lists of child entities whose entity types are unrelated

**Severity**: HIGH
**Fix**: [split-aggregate](../split-aggregate/SKILL.md)

### 5. Manual UoW wrapping

**Detect**: `with UnitOfWork()` or `from protean import UnitOfWork` inside handler code.

**Signals**:
- `UnitOfWork` import in handler files
- `with UnitOfWork():` blocks inside `@handle` methods

**Severity**: MEDIUM
**Fix**: Remove the wrapping. Handlers run in an implicit UoW automatically.

### 6. Direct handler invocation

**Detect**: Calling handler methods directly instead of using `domain.process()`.

**Signals**:
- `handler = SomeHandler()` followed by `handler.method(command)`
- Importing handler classes in API endpoints or other handlers
- Missing `domain.process()` or `current_domain.process()` calls

**Severity**: HIGH
**Fix**: Replace with `domain.process(command)`.

### 7. Scattered validation

**Detect**: Validation logic outside the domain layer: in handlers, endpoints, or services.

**Signals**:
- `raise ValidationError` in handler methods
- Input checking `if not field:` in API endpoints
- Duplicate validation (same check in endpoint AND aggregate)
- Missing `@invariant.post` decorators on aggregates with complex rules

**Severity**: MEDIUM
**Fix**: [add-validation](../add-validation/SKILL.md)

### 8. Circular import risk: class references in DTOs

**Detect**: Commands, events, entities, or value objects using class references for `part_of`
instead of string references.

**Signals**:
- `class MyCommand(Command, part_of=OrderAggregate)` (a class reference where a string would do)
- `class MyEvent(Event, part_of=Order)` where `Order` is imported at top of file
- `from .order import Order` in command/event files

**Severity**: LOW
**Fix**: Change to string references: `part_of="Order"`.

### 9. Mock overuse in tests

**Detect**: Tests using `Mock()`, `MagicMock()`, or `@patch` for domain elements.

**Signals**:
- `from unittest.mock import Mock, patch, MagicMock`
- `mock_repo = Mock()` or `@patch("...repository...")`
- Mocked domain objects instead of real in-memory ones

**Severity**: MEDIUM
**Fix**: Replace with Protean's in-memory adapters and real domain objects.

### 10. Missing event versioning

**Detect**: Events without `__version__` attribute, especially in production codebases.

**Signals**:
- `Event` subclasses without `__version__`
- Events that have been modified (fields added/removed) without version bump
- Missing upcasters for versioned events

**Severity**: LOW (new projects), HIGH (production with event store)
**Fix**: Add `__version__` to all events; create upcasters for schema changes.

### 11. Missing events: synchronous cross-aggregate calls

**Detect**: Aggregate methods or handlers that directly call into another aggregate's
logic without raising events.

**Signals**:
- Handler loading two different aggregate types and mutating both
- Aggregate method calling `domain.repository_for(OtherAggregate)`
- Service methods that orchestrate multiple aggregates without events

**Severity**: HIGH
**Fix**: [refactor-introduce-events](../refactor-introduce-events/SKILL.md)

### 12. Undeclared business rule

**Detect**: A business rule that the code keeps, or that a comment states, and that no invariant, field option, validator or handler option declares. Follow [Undeclared business rules](references/undeclared-rules.md).

**Severity**: HIGH when a request, a message, a scheduled job or a process that stops halfway can break the rule. MEDIUM when only code can break it, when two texts disagree, or when the rule holds today and a declaration can hold it. LOW when the rule holds today and only a test can name it
**Fix**: [add-validation](../add-validation/SKILL.md)

## Process

### Step 1: Run `protean check`

Run it as [Start with `protean check`](#start-with-protean-check) describes, and keep its output. Each code it reports is a finding, and the codes tell you which categories are already covered.

### Step 2: Discover domain files

Find all Python files that import from `protean`:

```
src/**/
├── **/aggregate*.py, **/model*.py
├── **/command*.py, **/event*.py
├── **/handler*.py, **/*_handler.py
├── **/service*.py
├── **/api*.py, **/*_api.py
└── **/test_*.py
```

For category 12, also read the helper functions and texts that [Undeclared business rules](references/undeclared-rules.md#find-the-rules) lists.

### Step 3: Scan each file

For every domain file, check all 12 detection categories. Skip a finding `check` already reported in Step 1. Record each finding with:
- **File and line number**
- **Category** (1-12 from above), and the `check` code if there is one
- **Severity** (CRITICAL / HIGH / MEDIUM / LOW)
- **Description**: What was found
- **Suggestion**: One-sentence fix

### Step 4: Produce the report

```markdown
## Domain Audit Report

### Summary
- Files scanned: N
- Aggregates found: N
- Handlers found: N
- Issues found: N (C critical, H high, M medium, L low)
- From `check`: N (list the codes)

### CRITICAL
1. **[Category]: [description]**: `file.py:line`
   Fix: [one-sentence suggestion] → [link to skill]

### HIGH
1. ...

### MEDIUM
1. ...

### LOW
1. ...

### Recommended refactoring order
1. [Most impactful fix first]
2. [Second most impactful]
3. ...
```

### Step 5: Suggest refactoring order

Prioritize fixes by:
1. **CRITICAL first**: Transaction boundary violations break data consistency
2. **HIGH next**: Logic leaks and god aggregates compound over time
3. **MEDIUM**: Primitive obsession and scattered validation are code smells
4. **LOW**: Import style and versioning are hygiene items

## Common mistakes

1. **Reporting framework internals as issues**: Protean's own attributes (`_version`, `_events`, `meta_`) are not findings
2. **Dropping a finding because it looks harmless**: Report every signal you find, with its severity and what you saw. An aggregate with 12 cohesive fields, or an 8-line handler that orchestrates one aggregate, is a LOW finding with that context in its description. The reader decides what to fix
3. **Reporting only file-level findings**: A codebase with 0 events and 20 handlers is a finding in its own right, and a bigger one than a single long handler

## Quick example

A domain with these elements:

```python
from decimal import Decimal
from typing import Any

from protean import Aggregate, Command, CommandHandler
from protean.exceptions import ValidationError


class Order(Aggregate):
    buyer_id: str
    total: Decimal | None = field(precision=19, scale=4, default=None)
    status: str = field(max_length=20, default="DRAFT")


class Inventory(Aggregate):
    quantity: int = 0


class PlaceOrder(Command, part_of=Order):
    buyer_id: str
    product_id: str
    quantity: int
    items: list[dict[str, Any]] = field(default_factory=list)
```

and this handler:

```python
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command):
        if len(command.items) == 0:
            raise ValidationError({"items": ["Order must have items"]})
        total = sum(i["price"] * i["qty"] for i in command.items)
        if total > 10000:
            raise ValidationError({"total": ["Order exceeds maximum"]})
        order = Order(buyer_id=command.buyer_id, total=total, status="PLACED")
        current_domain.repository_for(Order).add(order)
        inventory = current_domain.repository_for(Inventory).get(command.product_id)
        inventory.quantity -= command.quantity
        current_domain.repository_for(Inventory).add(inventory)
```

Would produce:

```
CRITICAL: Transaction boundary violation: handler modifies both Order and Inventory (lines 9-13)
HIGH: Logic leak: validation and calculation in handler, not aggregate (lines 4-8)
HIGH: Missing events: Inventory update should be event-driven, not direct (lines 11-13)
MEDIUM: AGGREGATE_WITHOUT_COMMAND_HANDLER on Inventory (from check)
LOW: AGGREGATE_NO_INVARIANTS on Order and Inventory (from check)
```

`AGGREGATE_WITHOUT_COMMAND_HANDLER` is a warning that the table above does not list, so it is reported as MEDIUM. The aggregate skill covers its fix.

## Examples

- [Sample codebase to audit](assets/audit_sample_codebase/domain.py) and [the refactored result](assets/audit_sample_refactored/domain.py)

## Detailed references

- [Detection heuristics](references/detection-heuristics.md): Detailed patterns for each category
- [Undeclared business rules](references/undeclared-rules.md): How to find, classify and report the rules of category 12
- [Report template](references/report-template.md): Full report template with examples
- [Anti-patterns catalog](references/anti-patterns.md): Comprehensive catalog of Protean anti-patterns

## Related skills

- [refactor-extract-value-object](../refactor-extract-value-object/SKILL.md): Fix primitive obsession
- [refactor-move-logic-to-aggregate](../refactor-move-logic-to-aggregate/SKILL.md): Fix logic leaks
- [refactor-introduce-events](../refactor-introduce-events/SKILL.md): Fix transaction boundary violations
- [extract-bounded-context](../extract-bounded-context/SKILL.md): split one domain into two when the cross-aggregate references run both ways
- [coverage-analysis](../coverage-analysis/SKILL.md): Complementary: find untested code paths

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
