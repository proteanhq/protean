# Protean agent instructions

## Working with Protean

- Declare each element with a class statement that subclasses its base from
  `protean`: `class Order(Aggregate)`, `class LineItem(Entity, part_of=Order)`.
  Pass options as class keywords. The domain registers each class at `init()`.
- A wrong class keyword raises `ConfigurationError` at class creation, with a
  message that names the fix. A Pydantic setting such as `frozen=True` or
  `extra="allow"` raises. An unknown or misspelled keyword raises, with "did you
  mean" when a close name exists. An inner class named `Meta` raises, and the
  message names the class keywords.
- Run `protean upgrade --check <path>` to list each old decorator form by file
  and line with its fix. `protean upgrade <path>` rewrites the forms it can and
  lists each form it leaves unchanged. Fix a listed form by hand.
- Keep one aggregate per transaction. Cross-aggregate consistency is eventual,
  carried by events.
- Put validation in the domain layer: field constraints, value-object invariants,
  and aggregate invariants. The database stores state; it does not enforce the
  business rules.
