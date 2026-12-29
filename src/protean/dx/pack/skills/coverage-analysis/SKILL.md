---
name: coverage-analysis
description: Analyze Protean domain code to identify untested code paths and generate missing tests. Catalogs all testable elements (aggregate methods, invariants, events, handlers, value object operations, entity management) from domain definitions, compares against existing tests, produces a gap report with severity classification, and generates missing tests using generate-test-scaffold patterns. Use when the user asks to "find untested code", "analyze test coverage", "check what's missing tests", "identify test gaps", "improve test coverage", "what code paths are untested", "audit my tests", "find missing tests", "review test completeness", or when they want to ensure comprehensive domain test coverage for their Protean application.
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: workflow
  composes: [generate-test-scaffold]
---

# Coverage Analysis

Analyze Protean domain code to identify untested business logic and generate missing tests in a single pass.

## What this produces

| Output | Purpose |
|--------|---------|
| **Testable element catalog** | Every aggregate method, invariant, event, handler, VO operation |
| **Existing test inventory** | What current tests already cover |
| **Gap report** | Untested code paths classified by severity |
| **Generated tests** | Missing tests following generate-test-scaffold patterns |

## Testable element categories

| Category | What to catalog | How to detect |
|----------|----------------|---------------|
| Aggregate factory methods | `@classmethod` that returns `cls(...)` | Look for classmethods on aggregates |
| State-change methods | Instance methods that mutate `self.field` | Assignments to `self.status`, `self.field`, etc. |
| Events raised | `self.raise_(EventClass(...))` calls | Grep for `raise_` in aggregate methods |
| User-defined invariants | `@invariant.pre` / `@invariant.post` | Decorator usage on aggregate methods |
| Business rules | Guard conditions that raise errors | `if ... raise ValueError/ValidationError` |
| Command handlers | `@handle(CommandClass)` methods | Handler methods on a `CommandHandler` subclass |
| Event handlers | `@handle(EventClass)` methods | Handler methods on an `EventHandler` subclass |
| Value object operations | Custom methods on VOs | Non-dunder instance methods on a `ValueObject` subclass |
| Entity management | `self.<entities>.append()` / `self.<entities>.remove()` | Aggregate methods managing child entities |

## Information to gather

Before analyzing, identify:

- [ ] All domain Python files (aggregate definitions, commands, events, handlers)
- [ ] All existing test files for those domain elements
- [ ] The domain instance (`domain = Domain(...)`)
- [ ] Which aggregate each element belongs to

## Process

### Step 1: Catalog testable elements

Read all domain files and build a structured inventory per aggregate:

```python
# For each aggregate, catalog:
{
    "Ticket": {
        "factory_methods": ["create"],
        "state_change_methods": ["assign", "close", "escalate_priority"],
        "events_raised": {
            "create": ["TicketCreated"],
            "assign": ["TicketAssigned"],
            "close": ["TicketClosed"],
        },
        "invariants": ["assigned_ticket_must_have_assignee"],
        "business_rules": {
            "assign": ["status must not be closed"],
            "close": ["status must not be open"],
        },
    },
    "Priority": {
        "vo_operations": ["escalate"],
        "business_rules": {"escalate": ["cannot escalate beyond critical"]},
    },
}
```

### Step 2: Inventory existing tests

Read all test files and map what is already tested:

```python
{
    "Ticket": {
        "factory_methods_tested": ["create"],       # covered
        "state_changes_tested": ["assign"],          # close NOT tested
        "events_verified": ["TicketCreated"],        # TicketClosed NOT verified
        "invariants_tested": [],                     # NONE tested
        "business_rules_tested": {},                 # NONE tested
    }
}
```

**What counts as "tested":**
1. **Factory method**: Test calls the method and asserts resulting state
2. **State-change method**: Test calls the method and asserts the state transition
3. **Event raised**: Test asserts `isinstance(aggregate._events[N], EventClass)` AND checks event field values
4. **Invariant**: Test triggers the invariant condition and uses `pytest.raises`
5. **Business rule**: Test for the happy path AND test for the rejection case
6. **Command handler**: Test calls `domain.process(Command(...))` and verifies persisted state. The test conftest sets `command_processing` to `"sync"`, as in [generate-test-scaffold](../generate-test-scaffold/SKILL.md) Step 7
7. **Event handler**: Test verifies the target aggregate state changed after the source aggregate was persisted. When the handler hands off to another aggregate with a command, also test that a repeated command changes nothing, because events are delivered at least once
8. **VO operation**: Test calls the custom method and asserts the result

### Step 3: Identify gaps

Compare catalog against inventory. Classify each gap:

| Severity | Criteria |
|----------|----------|
| **HIGH** | Core behavior untested: aggregate methods, invariants, handler orchestration, cross-aggregate side effects |
| **MEDIUM** | Partial coverage: missing negative tests, event data unverified, entity operations untested |
| **LOW** | Nice-to-have: VO operations, computed properties, lifecycle tests |

### Step 4: Generate missing tests

For each gap, generate tests following [generate-test-scaffold](../generate-test-scaffold/SKILL.md) patterns:

| Gap type | Test class pattern | Scaffold reference |
|----------|-------------------|-------------------|
| Aggregate method | `Test{Aggregate}Behavior` | generate-test-scaffold Step 2 |
| Invariant / business rule | `Test{Aggregate}BusinessRules` | generate-test-scaffold Step 3 |
| Command handler | `TestHandlerProcessing` | generate-test-scaffold Step 4 |
| Event handler side effect | `TestCrossAggregateFlow` | generate-test-scaffold Step 5 |
| End-to-end lifecycle | `TestLifecycle` | generate-test-scaffold Step 6 |

Use `_events.clear()` to isolate event assertions when testing a method after a factory that also raises events.

### Step 5: Present gap report with generated tests

```markdown
## Coverage Analysis Report

### Domain Elements Cataloged
- Aggregates: [list with method counts]
- Commands: [list]
- Events: [list]
- Handlers: [list]

### Coverage Summary
- Tested: X/Y testable elements (Z%)
- Gaps found: N (H high, M medium, L low)

### Gaps (by severity)

#### HIGH
1. [description]: generated test class: `TestXxx`

#### MEDIUM
1. [description]: generated test class: `TestXxx`

#### LOW
1. [description]: generated test class: `TestXxx`

### Generated Tests
[Complete test code for all gaps]
```

## What NOT to flag as gaps

Do not report missing tests for framework-guaranteed behavior:
- VO construction, equality, immutability: guaranteed by the `ValueObject` base class
- Command/event immutability: guaranteed by the base classes
- Field-level validation (`max_length`, `min_value`, `choices`, and a value for each field with no default): Protean Layer 1
- Element registration in `domain.registry`: guaranteed for each class the domain registers at `init()`
- `meta_.part_of` associations, `meta_.stream_category`: framework wiring
- Command `.payload` dict access: framework feature

## Common mistakes

- **Forgetting cross-aggregate handlers**: Event handlers that issue a command to another aggregate are often the most undertested

## Complete examples

- [Issue tracker domain](assets/coverage_domain_with_gaps/domain.py): Domain with every testable element category apart from entity management

## Detailed references

- [Analysis checklist](references/analysis-checklist.md): Step-by-step checklist for thorough analysis

## Related skills

- [generate-test-scaffold](../generate-test-scaffold/SKILL.md): Test generation patterns (used in Step 4)
- [aggregate](../aggregate/SKILL.md): Aggregate definition patterns
- [command-handler](../command-handler/SKILL.md): Command handler patterns
- [event-handler](../event-handler/SKILL.md): Event handler patterns
- [value-object](../value-object/SKILL.md): Value object patterns

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
