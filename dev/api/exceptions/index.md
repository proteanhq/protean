# Exceptions

`ValidationError` is the exception that fields, validators and invariants raise. [Exceptions](https://docs.proteanhq.com/dev/reference/exceptions/index.md) lists every public exception, what raises it and what to do about it.

Bases: `ProteanExceptionWithMessage`

Raised when validation fails on a field. Validators and custom fields raise it.

When an element's field validation fails, `messages` is a plain `dict[str, list[str]]` keyed by field name. When a field validator raises a dict, Protean joins each key to the field name with a dot, and nested keys the same way. For example, `{"code": {"inner": ["m"]}}` raised on field `b` gives `{"b.code.inner": ["m"]}`. `codes` holds the codes the validators raised, each once.

Source code in `src/protean/exceptions.py`

```
def __init__(
    self,
    messages: dict[str, list[str]] | list[str] | str,
    traceback: str | None = None,
    **kwargs: Any,
) -> None:
    self.messages = messages
    self.traceback = traceback

    super().__init__(**kwargs)
```
