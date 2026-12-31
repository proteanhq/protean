# The Always-Valid Domain

What if your domain objects could never be invalid?

Most frameworks treat validation as something you do *to* an object: you call `validate()`, check `is_valid()`, and hope someone remembered to run it before saving. Between those explicit checks, the object can exist in any state: missing fields, broken business rules, impossible combinations. The longer it stays invalid, the further the corruption spreads.

Protean takes a different approach. **Domain objects are always valid, or they don't exist.** Every field assignment, every method call, every state transition on an aggregate is automatically checked against constraints and business rules. An entity that has not joined an aggregate yet is checked against its field constraints only, and its business rules run when it joins. If a change would violate a rule that is checked, it's rejected immediately. The object stays in its previous valid state, and a `ValidationError` tells you exactly what went wrong.

This isn't opt-in. It's the default. You don't write validation middleware, call `clean()` methods, or wire up check pipelines. You declare rules, and Protean enforces them continuously.

______________________________________________________________________

## Four layers of protection

Protean organizes validation into four distinct layers, each catching a different category of error at a different point in the processing pipeline.

```
Layer 1: Field Constraints        →  Type safety, format, range
    ↓
Layer 2: Value Object Invariants  →  Domain concept rules
    ↓
Layer 3: Aggregate Invariants     →  Business rules, cross-field consistency
    ↓
Layer 4: Handler/Service Guards   →  Contextual rules, authorization
```

Each layer checks a different kind of rule. A layer relies on the lower-numbered layers and adds the checks they don't cover.

______________________________________________________________________

## Layer 1: Field constraints

Declare types, ranges, required-ness, and allowed values on the field. Protean enforces them on construction and on every assignment. The pattern page shows [which rules belong in Layer 1](https://docs.proteanhq.com/dev/patterns/validation-layering/#layer-1-field-constraints).

______________________________________________________________________

## Layer 2: Value object invariants

When a concept such as an email address or a monetary amount has rules of its own, wrap it in a value object with invariants. The value object checks itself at construction, before the value reaches an aggregate, and every aggregate that uses it gets the same rules. The pattern page shows [which rules belong in Layer 2](https://docs.proteanhq.com/dev/patterns/validation-layering/#layer-2-value-object-invariants).

______________________________________________________________________

## Layer 3: Aggregate invariants

Business rules that span multiple fields or entities within the aggregate define what makes the aggregate valid as a business concept. Protean runs them on construction and on every assignment. The pattern page shows [which rules belong in Layer 3](https://docs.proteanhq.com/dev/patterns/validation-layering/#layer-3-aggregate-invariants).

### Batching changes with `atomic_change`

`atomic_change` holds the invariant checks until the end of a block, for changes that are valid only together. See [Change several fields together](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/#atomic-changes).

______________________________________________________________________

## Layer 4: Handler and service guards

Some rules depend on context: who is making the request, what time it is, what state other aggregates are in. You write these rules in command handlers, application services, or domain services, outside the aggregate. The pattern page shows [which rules belong in Layer 4](https://docs.proteanhq.com/dev/patterns/validation-layering/#layer-4-handler-and-service-guards).

______________________________________________________________________

## How it works

Protean enforces the always-valid guarantee by intercepting every field assignment. Two kinds of write [run no invariant](https://docs.proteanhq.com/dev/concepts/foundations/invariants/#writes-that-run-no-invariant).

When you write `order.status = "confirmed"`, Protean's `__setattr__` implementation does more than set a field:

1. **Pre-invariants** (`@invariant.pre`) run on the aggregate root: the guards that must hold *before* the change is allowed.
1. **Field validation** runs: type checking, constraints, custom validators.
1. **The field is set.**
1. **Post-invariants** (`@invariant.post`) run on the aggregate root: the rules that must hold *after* the change.
1. **An entity saved before is marked as changed**, so the next `add()` writes it.

If step 1 or 2 fails, the assignment never takes effect. If step 4 fails, the field goes back to its previous value. In each case Protean raises `ValidationError` and the aggregate stays in its previous valid state.

This enforcement is **recursive**. When invariants run on the aggregate root, Protean also walks all the child entities that it holds and runs their invariants too. A child entity deep within the cluster cannot silently violate its own rules.

An assignment on a child entity starts the same cycle on the aggregate root. A rule that spans several entities therefore holds after a change at any depth. Adding a child to a list, removing one and assigning a new list run the invariants of the root too.

```
order.status = "confirmed"
    │
    ├── Run @invariant.pre on Order
    ├── Validate "confirmed" against field constraints
    ├── Set the field
    ├── Run @invariant.post on Order
    │     ├── must_have_items_when_placed()
    │     └── total_must_match_items()
    └── Run @invariant.post on each OrderItem
          └── quantity_and_subtotal_consistent()
```

______________________________________________________________________

## What this means for your code

The always-valid guarantee changes how you write and think about domain code:

- **No `validate()` calls**: You never need to remember to validate before saving. The aggregate cannot accept invalid state.
- **Named methods are safe**: A method like `order.place()` can modify multiple fields. Invariants check each assignment for inconsistency, or you use `atomic_change` for coordinated mutations.
- **Handlers can't corrupt state**: Even if a command handler sets fields directly rather than using named methods, invariants still fire.
- **Tests are simpler**: Test business rules by directly setting fields and asserting that `ValidationError` is raised. No need to go through the full handler stack.
- **Invalid data is caught at the boundary**: Field constraints on commands catch bad data before handlers even run. Value object invariants catch format errors at construction. Aggregate invariants catch business rule violations immediately.

______________________________________________________________________

## Further reading

- [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Detailed pattern guide with anti-patterns and decision table for which layer to use.
- [Invariants (concept)](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md): Why invariants are fundamental to DDD and how they define aggregate boundaries.
- [Validations (guide)](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md): How-to for field constraints and custom validators.
- [Invariants (guide)](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): How-to for implementing pre/post invariants and using `atomic_change`.
