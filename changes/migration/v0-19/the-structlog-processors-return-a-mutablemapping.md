---
table: server
---
**The structlog processors return a `MutableMapping`**

mypy and pyright report an error on code that uses the result of `protean_correlation_processor()`, `protean_otel_processor()` or `protean_redaction_processor()` as a `dict[str, Any]`, such as an assignment, a return value, an argument or a call to `.copy()`.
The mypy codes include `[assignment]`, `[return-value]`, `[arg-type]` and `[attr-defined]`.
The pyright rules include `reportAssignmentType`, `reportReturnType`, `reportArgumentType` and `reportAttributeAccessIssue`.
Both also report an error on code that types the result of `make_redaction_processor()` as a callable that returns a `dict[str, Any]`.

---fix---

Annotate the event dict as `MutableMapping[str, Any]`, from `collections.abc`, in the code that calls or wraps a processor.
Where the code needs a `dict`, such as for `.copy()`, pass the result to `dict()`.
[`Domain.configure_logging`](../../reference/logging.md#domainconfigure_logging) gives the processors' type.
