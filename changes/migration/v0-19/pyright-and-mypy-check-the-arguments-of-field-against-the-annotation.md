---
table: domain-model
order: 320
---
**pyright and mypy check the arguments of `field()` against the annotation**

pyright and mypy, with or without `protean.ext.mypy_plugin`, report a `default`, `default_factory` or `choices` value that does not match the field's annotation, such as `code: str = field(default=1)`.
They also report an unknown key in the `error_messages` of `field()` and `timestamp()`, and a variable of type `dict[str, str]` passed as `error_messages` to either. pyright reports the same two errors in `auto()`.

---fix---

Write each value in the annotated type, such as `price: Decimal = field(default=Decimal("0"))`.
Annotate a field that has `default=None` with an optional type, such as <code>str &#124; None</code>.
Correct each `error_messages` key the error names.
Annotate a dictionary that several fields share with `ErrorMessages`, from `from protean.fields.spec import ErrorMessages`.
The [type-checking reference](../../reference/type-checking/index.md) names the calls that the checkers skip and the constructor type of a field with a `converter`.
