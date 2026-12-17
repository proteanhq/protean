---
name: protean-overview
description: Orient a coding agent to a Protean domain before it writes code. Explains the core building blocks (aggregates, entities, value objects, events, commands, handlers) and the rules that hold across them. Use when starting work in a Protean project, when unsure which element to reach for, or when the user asks "how is a Protean domain put together".
license: Apache-2.0
compatibility: Requires Python 3.12+, protean framework
metadata:
  author: proteanhq
  version: "0.1"
  category: orientation
  diagnostic_codes:
    - AGGREGATE_NO_INVARIANTS
---

# Protean overview

Protean is a domain-driven framework. A domain is a registry of elements you
declare as class statements that subclass the bases in `protean`. Each element
below has its own skill of the same name (`aggregate`, `entity`, `value-object`, `event`,
`command`, `command-handler`, `event-handler`) with its full rules and examples.

## Building blocks

- **Aggregate** (subclasses `Aggregate`): the root entity of a consistency
  boundary. It owns its child entities and value objects and enforces the
  invariants that must hold whenever it changes.
- **Entity** (subclasses `Entity`): an object with identity that lives inside an
  aggregate and is reached through it.
- **Value object** (subclasses `ValueObject`): an immutable value with no
  identity, compared by its attributes.
- **Event** (subclasses `Event`): a record of something that happened. An
  aggregate raises one with `self.raise_(...)`.
- **Command** (subclasses `Command`): an intent to change state, processed by a
  command handler.
- **Handlers** (subclasses `CommandHandler`, `EventHandler`): load an
  aggregate, invoke a method on it, and persist the result.

## Rules that hold across elements

- One aggregate changes per transaction. Consistency between aggregates is
  eventual, carried by events.
- Business rules live in the domain layer: field constraints, value-object
  invariants, and aggregate invariants.
- An aggregate has a single identity. Composite keys have no place in the model.

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
