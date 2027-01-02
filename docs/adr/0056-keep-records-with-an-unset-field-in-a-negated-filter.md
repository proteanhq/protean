# ADR-0056: Keep records with an unset field in a negated filter

**Status:** Accepted

**Date:** January 2027

## Context

`exclude()` and `~Q` negate a filter condition. Take three people. Ann has
`country="US"`, Bob has `country="CA"`, and Cy has no country.

Before this decision, `exclude(country="US")` returned Bob on the memory adapter
and the SQL databases. On Elasticsearch it returned Bob and Cy.

The SQL databases compare with three-valued logic. A comparison with `NULL` is
unknown, and the negation of unknown is unknown, so the row matches neither the
filter nor its negation. The memory adapter copied that logic. Elasticsearch has
two values, and a document without the field does not match the condition, so it
matches the negation.

The author of a domain had to know which database ran a query to know what
`exclude` returned.

## Decision

1. A comparison with an unset field is false, so its negation is true. Every
   database adapter follows this rule. `exclude(country="US")` then returns every
   record that `filter(country="US")` leaves out.
2. The rule holds at every depth of a `Q`. `~(Q(country="US") & Q(age__gte=18))`
   keeps a person with no country, and `~~Q(country="US")` returns the same
   records as `Q(country="US")`. A rule that changed with depth would make the
   result depend on how the author grouped the conditions.
3. The rule covers every form of an unset value.

    - Either side of an `F` comparison can be unset. Elasticsearch has no `F`
      comparison, so there this case does not arise.
    - A value object can be unset, which leaves each of its attributes unset.
    - A `dict` or list field can hold `None`. The column can store it as SQL
      `NULL` or as JSON `null`.

4. The rule leaves out a filter whose value is `None`, and `isnull`. Both ask
   about the unset field itself. `exclude(country=None)` and
   `exclude(country__isnull=True)` return the records that have a country.
   Elasticsearch has no comparison with `None`, so there only `isnull` applies.
5. `None` inside an `in` list matches no record and has no effect on the
   negation. On the memory and SQL adapters, `exclude(country__in=["US", None])`
   returns Bob and Cy. When `any` looks for a value such as `"x"`, a `None` item
   in the stored list counts as no match.
6. The SQL adapters add a null check to a comparison only inside a negation, and
   only on a column that can hold SQL `NULL` or JSON `null`. A negated `any` with
   a value counts an unknown result as false on every array column, because an
   item can be `NULL` in a column that cannot. A comparison outside a negation
   gets no null check, so the rule adds nothing to the SQL of a plain filter. A
   lookup class that answers for an unset field itself declares `null_safe = True`
   and gets no check on that field. The other field of an `F` comparison still
   gets one.
7. An `Index(where=...)` predicate keeps SQL's own logic. The predicate is part
   of the schema, so the rule would change the schema of a deployed database.
8. The change has no flag and no warning period. Section 6 of
   [ADR-0004](0004-release-workflow-and-breaking-change-policy.md) lets a minor
   release before 1.0 change documented behavior, with an entry in the migration
   guide. A flag would keep two meanings of `exclude` in one framework.

## Consequences

**Positive:**

- A negated comparison with a value keeps a record whose field is unset on every
  database, so a test on the memory adapter shows that result.
- `exclude` on an aggregate's own field follows the rule that
  [ADR-0055](0055-filter-an-aggregate-by-its-childs-fields.md) sets for a child
  field. In both, `exclude` with a value keeps an aggregate that has nothing to
  compare.

**Negative:**

- `exclude(...).delete()` and `exclude(...).update(...)` reach records that SQL's
  logic left alone. The migration guide opens its entry with these two calls.
- An author who wants only the records with a value adds
  `.filter(country__isnull=False)`.
- `isnull` and a filter by `None` do not find JSON `null`. On a field that stores
  `None` as JSON `null`, `.filter(settings__isnull=False)` and
  `exclude(settings=None)` return the records with no value too.
- SQLite, MySQL and MariaDB find two JSON `null` values equal. On these
  databases, `filter(settings=F("defaults"))` returns a record in which both
  fields hold JSON `null`, and `exclude(settings=F("defaults"))` returns it too.
  Decision 6 adds no check to the filter.
- The author of a SQL lookup that matches `NULL` has to declare `null_safe`.
  Without it, a filter and its negation return the same record.
- A negated comparison on a nullable column has a longer SQL condition.
- A negated partial index predicate and the same negated query can select
  different rows, because only the query follows the rule.

## Alternatives Considered

- **Follow SQL's three-valued logic on every database.** Rejected: Elasticsearch
  would leave out documents without the field, and `exclude` on an aggregate's
  own field would differ from `exclude` on a child list, which keeps an aggregate
  with no children.
- **Keep the difference between databases and document it.** Rejected: moving an
  aggregate to another database would change what its queries return.
- **Add a configuration flag that picks the rule.** Rejected: the meaning of a
  query would depend on configuration that the reader of the query cannot see.
