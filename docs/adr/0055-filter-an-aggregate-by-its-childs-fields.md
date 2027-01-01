# ADR-0055: Filter an aggregate by its child's fields

**Status:** Accepted

**Date:** January 2027

## Context

An aggregate is the only entry point to the entities inside it. `Person` and
`Order` are two aggregates with child entities:

```python
class Lead(Entity, part_of="Person"):
    name: str | None = None


class Worker(Entity, part_of="Person"):
    name: str | None = None
    role: str


class Person(Aggregate):
    name: str
    lead: Lead | None = None
    crew: list[Worker] = field(default_factory=list)


class Part(Entity, part_of="OrderItem"):
    code: str


class OrderItem(Entity, part_of="Order"):
    sku: str
    parts: list[Part] = field(default_factory=list)


class Order(Aggregate):
    number: str
    items: list[OrderItem] = field(default_factory=list)
```

Before this decision, a query on an aggregate could not name a field of a
child. `filter(crew__name="Bob")` and `filter(lead__name="Ann")` raised
`KeyError`, and the message told the author to "Query the associated entity by
its link".

An author who followed that message called `domain.repository_for(Worker)`,
which returned a repository for the child. Its `query` read workers outside
their aggregate. Its `add()` saved a worker that belonged to no person, and no
invariant of `Person` ran.

Refusing that repository removes a way to read children by their fields. Child
filters replace those reads, so the two decisions depend on each other.

An entity takes its aggregate's provider. A parent and its children are
therefore always in one database.

## Decision

1. A query reaches a child's field through the aggregate. The path starts at
   the aggregate's field name for the child, as in
   `filter(crew__name="Bob")`. It has no depth limit, so
   `filter(items__parts__code="X1")` finds orders by a child of a child. The
   aggregate is the entry point to its children at every level.
2. One child meets all the conditions on a child list that AND joins, apart
   from the negated ones. The rule holds within one call, across chained calls
   and across `&`. `filter(crew__name="Bob", crew__role="lead")` finds a person
   with one worker who is both Bob and a lead. Over several levels, the
   conditions follow one chain of children. Chained calls mean AND everywhere
   in Protean, so `filter(a).filter(b)` and `filter(a, b)` have one meaning.
3. An OR inside an AND distributes. `a & (b | c)` equals
   `(a & b) | (a & c)`, and one child meets each AND group. Both forms state the
   same condition, so they return the same aggregates.
4. Protean tests a negated condition on its own.
   `Q(crew__role="lead") & ~Q(crew__name="Bob")` finds a person who has a lead
   in the crew and no worker named Bob. Two conditions that are negated
   separately never merge into one group. A negation says that no child in the
   list matches, so it cannot describe the one child that meets the other
   conditions. Negating a group twice gives back the group.
5. Conditions group inside a `Q` before its negation applies.

    - `exclude(Q(crew__name="Bob", crew__role="lead"))` leaves out a person
      only when one worker is both Bob and a lead.
    - `exclude(crew__name="Bob", crew__role="lead")` negates each keyword on
      its own. It leaves out a person who has any worker named Bob or any
      lead.
    - `~(a & b)` and `~a | ~b` differ on a child list. On an ordinary field
      they are equal. Take `a` as `Q(crew__name="Bob")` and `b` as
      `Q(crew__role="lead")`, and a person with two workers: Bob, whose role is
      `dev`, and Cy, whose role is `lead`. `~(a & b)` matches the person,
      because no one worker is both Bob and a lead. `~a | ~b` does not match,
      because the crew has a Bob and has a lead.

    The difference follows from decisions 2 and 4. `exclude` keeps one rule for
    its keywords on every kind of field.

6. `exclude` on a child list keeps every aggregate with no matching child.
   `exclude(crew__name="Bob")` returns a person with no workers. A person with
   no workers has no worker named Bob.
7. `exclude` with a comparison to a value keeps an aggregate that does not have
   the single child, on every database. `exclude(lead__name="Ann")` returns a
   person with no `lead`. A comparison between an absent field and a value is
   false, so its negation is true. `None` is not a value here, and decision 8
   covers `isnull`.
8. `isnull=True` on a child list needs a child. `crew__name__isnull=True` finds
   a person with a worker whose name is unset, and it does not return a person
   with no workers. On a single child, `lead__name__isnull=True` also returns a
   person with no `lead`, so `exclude(lead__name__isnull=True)` leaves that
   person out. A condition on a list asks about some child in the list. An
   absent single child has no name.
9. Protean runs extra queries for a child path on a database whose adapter does
   not answer it in one query. Each group of conditions needs at least one
   extra query per level of the path.

    - Each extra query collects the identifiers of the matching parents, and
      the main query filters on them.
    - An absent child has no row to match. For `lead__name__isnull=True`, the
      extra query therefore collects the parents to leave out.
    - The layer that every adapter shares runs these queries, so an adapter
      with no support for child paths still answers them.
    - An adapter that can answer in one query declares a capability, and
      receives the child condition as one leaf of the criteria.
    - `claim` refuses a child path on a database that needs the extra queries.
      A claim promises that a row still meets the criteria when it is taken,
      and a separate earlier query cannot keep that promise.

    A child filter then works on every database, apart from the cases that this
    decision and decisions 10 and 11 refuse.

10. A filter that exceeds a database's limit raises an error that names the
    limit. The limit is the number of parent identifiers the database accepts
    in one filter. A partial result would look like a complete one.
11. An `F` comparison between a child's field and its parent's field needs a
    database that answers in one query, which SQL and memory do. On a database
    that needs the extra queries it raises `NotSupportedError`, because
    separate queries read the two values.

    - The child's field can be on either side. With the parent's field as the
      key, as in `filter(name=F("crew__name"))`, Protean turns the comparison
      around and tests it on the child's row. Only equality and the ordering
      lookups can be turned around. Any other lookup, such as
      `name__in=F("crew__name")`, raises `NotSupportedError` on SQL and memory
      too.
    - A comparison between two different children raises on every adapter.
      Protean tests a child condition on the row of one child and the rows
      above it, and the row of another child is not among them.

12. Sorting and `only` take the aggregate's own fields. A child path in
    `order_by` or `only` raises. A child list gives many values for one row. A
    single child gives one value, but the extra queries of decision 9 return
    only parent identifiers, so the main query has no child value to sort by or
    return.
13. `repository_for()` on a child entity raises `IncorrectUsageError`, with no
    deprecation period. A release that refuses the call also has child filters,
    so a reader of child rows has a replacement. Writes and reads skip the
    deprecation period for separate reasons:

    - **Writes:** ADR-0004 allows this under
      ["Exception: Silent Correctness Bug"](0004-release-workflow-and-breaking-change-policy.md#exception-silent-correctness-bug)
      in Section 2. The exception covers behavior that stores invalid state,
      and a write through a child's repository stores state that the aggregate
      never validated. The change meets the exception's four conditions:

        1. The [0.18 migration guide](../guides/migration/v0-18.md#single-aggregate)
           says that a child entity has no repository of its own. The
           [page on entities](../concepts/building-blocks/entities.md) tells
           authors not to update an entity directly, because that skips the
           aggregate's invariant checks. No correct program should have
           depended on such a write.
        2. The call raises at once, and the message names the fix.
        3. The fix is one known edit: load the aggregate, change the child
           through it, and `add()` the aggregate.
        4. A transition window would keep storing state that no invariant
           checked.

    - **Reads:** ADR-0004 allows this under Section 6,
      ["Pre-1.0 vs. Post-1.0"](0004-release-workflow-and-breaking-change-policy.md#6-pre-10-vs-post-10).
      A minor release before 1.0 may change a Stable name with no deprecation
      period, and Protean deprecates first where a shim is practical. A warning
      on reads is practical. Protean skips it for two reasons. The 0.18
      migration guide says that a child entity has no repository of its own.
      A call that reads but refuses to write would also keep teaching the wrong
      entry point.

## Consequences

**Positive:**

- The aggregate's repository is the one repository that reads and writes a
  child, so the aggregate's invariants run on every write made through a
  repository.
- A child filter that an adapter accepts has the same meaning on every adapter,
  with one exception. Whether `filter(lead__name=None)` returns a person with no
  `lead` depends on how the adapter treats an unset value object.
- An adapter with no support for child paths still answers them.

**Negative:**

- `~(a & b)` and `~a | ~b` differ on a child list, and an author has to learn
  the difference.
- A reader used to Django gets a different result from chained calls.
- A database that needs the extra queries pays at least one per level for each
  group of conditions, and Protean reads the parent identifiers into Python.
- On such a database, a child condition that matches too many parents raises,
  even when the filter as a whole matches few aggregates.
- On such a database, a child can change between an extra query and the main
  query. A read or a bulk write can then act on an aggregate that no longer
  matches.
- `claim` with a child path, and `F` between a child and its parent, do not
  work on such a database.
- Code that calls `repository_for()` on a child entity breaks with no release
  that warns first.
- Distributing each OR over an AND makes the query grow with every OR on one
  child list.

## Alternatives Considered

- **Let chained calls match different children, as Django does.** Rejected:
  `filter(a).filter(b)` and `filter(a, b)` would have two meanings.
- **Limit the depth of a path.** Rejected: code reaches an aggregate's children
  only through the aggregate, so no query could filter by the children below
  the limit.
- **Have the shared layer refuse child paths on a database that needs the extra
  queries.** Rejected: every child filter would work on one database and fail on
  another. `repository_for()` could not refuse a child entity on a database
  that had no replacement for its reads.
- **Warn for a period before `repository_for()` refuses a child entity.**
  Rejected: a write that skips the aggregate's invariants would stay possible
  for that period. A warning on reads alone would keep teaching the wrong entry
  point.
