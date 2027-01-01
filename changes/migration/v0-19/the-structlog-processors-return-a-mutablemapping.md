---
table: server
---
**The structlog processors return a `MutableMapping`**

mypy reports `[assignment]` or `[return-value]`, and pyright reports `reportAssignmentType` or `reportReturnType`, on code that uses the result of `protean_correlation_processor()`, `protean_otel_processor()` or `protean_redaction_processor()` as a `dict[str, Any]`.
Both report the same on code that types the result of `make_redaction_processor()` as a callable that returns a `dict[str, Any]`.

---fix---

Annotate the event dict as `MutableMapping[str, Any]`, from `collections.abc`, in the code that calls or wraps a processor.
[`Domain.configure_logging`](../../reference/logging.md#domainconfigure_logging) gives the processors' type.
