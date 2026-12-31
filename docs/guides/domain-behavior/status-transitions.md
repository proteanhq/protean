# Status Transitions

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to declare which states a status field can move between, and how to
change the status under that rule. To learn why an aggregate has a lifecycle, see
[Aggregates move through a lifecycle](../../concepts/building-blocks/aggregates.md#aggregates-move-through-a-lifecycle).

## Declare the allowed moves

Define the states as an `Enum`, and annotate the field with it:

```python
--8<-- "guides/domain-behavior/status-transitions/001/domain.py:status"
```

Pass a `transitions` map to `field()`. It names the states that each state can move
to next:

```python
--8<-- "guides/domain-behavior/status-transitions/002/domain.py:transitions"
```

Leave a final state out of the map's keys. `DELIVERED` and `CANCELLED` are final
here, so the field refuses every move out of them. Write each state in the map as
a member of the Enum.

A new order can start in any state, because the first value is not a move:

```python
--8<-- "guides/domain-behavior/status-transitions/002/domain.py:initialization"
```

## Change the status

Assign the new state. A move that the map does not list raises `ValidationError`:

```python
--8<-- "guides/domain-behavior/status-transitions/006/domain.py:field_form_usage"
```

The error names the moves that are allowed:

```
ValidationError: {'status': ["Invalid status transition from 'PLACED' to 'SHIPPED'. Allowed transitions: CONFIRMED, CANCELLED"]}
```

To require more than a legal move, such as a received payment before `CONFIRMED`,
add an [`@invariant.post`](invariants.md#declare-an-invariant) that raises when the
order is `CONFIRMED` and unpaid. A `pre` invariant sees only the state before the
move, so it cannot check the new status.

## Allow a state to be set twice

An assignment of the current state is refused by default, outside an
[`atomic_change`](#change-the-status-with-other-fields) block:

```python
--8<-- "guides/domain-behavior/status-transitions/002/domain.py:reentry"
```

To accept it, list the state among its own targets. An order that is already
`CANCELLED` then accepts `CANCELLED` again:

```python
--8<-- "guides/domain-behavior/status-transitions/003/domain.py:idempotent"
```

## Change the status with other fields

Change the fields in an [`atomic_change`](invariants.md#atomic-changes) block:

```python
--8<-- "guides/domain-behavior/status-transitions/002/domain.py:atomic_valid"
```

Make one move in each block. Protean compares the state at the start of the block
with the state at its end, so two legal steps can add up to a refused move:

```python
--8<-- "guides/domain-behavior/status-transitions/002/domain.py:atomic_invalid"
```

A block that ends in the state it started with passes, even when the state is final.
To refuse a repeat, call [`can_transition_to()`](#check-a-move-before-you-make-it)
before the block.

On an event-sourced aggregate, Protean also checks the move of each `raise_()` call
inside the block. An illegal move fails at its own `raise_()` call. Two legal moves can
still add up to a refused move for the whole block.

## Change the status of an event-sourced aggregate

Assign the state in the event's `@apply` method. `raise_()` checks the move after
the method runs:

```python
--8<-- "guides/domain-behavior/status-transitions/004/domain.py:es_order"
```

An event that sets the current state again passes this check. To refuse a repeat, call
[`can_transition_to()`](#check-a-move-before-you-make-it) in the business method
before `raise_()`.

The first event of a new aggregate can set the field's default, or a state that the
default can move to.

## Check a move before you make it

Call `can_transition_to()` to learn whether a move is legal, for example to show a
client the actions it can take. For an order in `DRAFT`:

```python
--8<-- "guides/domain-behavior/status-transitions/002/domain.py:can_transition"
```

## Declare several status fields

Give each status field its own Enum and its own map. Protean checks each field by
itself:

```python
--8<-- "guides/domain-behavior/status-transitions/005/domain.py:multiple"
```

[Enum fields and `transitions`](../../reference/fields/simple-fields.md#status) lists
the rules for a map, the error messages and the elements that refuse a map.

---

!!! seealso "See also"
    **Reference:** [Fields with status transitions](../../reference/fields/simple-fields.md#status): Field options and argument details.

    **Related guides:**

    - [Invariants](invariants.md): Business rules that complement transition enforcement.
    - [Aggregate Mutation](aggregate-mutation.md): The `__setattr__` mechanism that triggers validation.
    - [Raising Events](raising-events.md): How `raise_()` and `@apply` interact with `atomic_change`.
