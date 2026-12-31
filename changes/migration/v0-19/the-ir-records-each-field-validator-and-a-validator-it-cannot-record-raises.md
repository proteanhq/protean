---
table: ir-and-schemas
order: 200
---
**The IR records each field validator, and a validator it cannot record raises**

`domain.to_ir()` raises `IncorrectUsageError` for a validator whose arguments it cannot record.
The message names the validator, the field and the argument.
For a `functools.partial` whose arguments do not fit its function, it gives Python's error in place of the argument.
The `protean ir` commands print the error and exit with a non-zero code, and `protean check` reports the failed IR build as an error.

---fix---

Store each `__init__` argument as an attribute of the same name, such as `self.limit = limit`.
Replace `*args` in `__init__` with named arguments.
Pass the validator a value of a type a field annotation accepts in place of a callable.
See [Validator Entries](../../reference/ir-specification.md#validator-entries) for each case that raises.
