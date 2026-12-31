---
table: server
order: 410
---
**Each `configure_logging()` call sets the access sampling filters**

A `TailSamplingFilter` that you attached to `protean.access` or `protean.access.http`, or declared in the call's `dict_config`, is gone after a `Domain.configure_logging()` call, or after a `domain.init()` that configures logging.
In 0.18 it stayed, and `protean.access` kept the filter of the first call that enabled sampling.

---fix---

Move the settings of a filter you attached to `[logging.sampling]`, or attach the filter after the last [`Domain.configure_logging()`](../../reference/logging.md#domainconfigure_logging) call.
When several domains share a process, give each one the same `[logging.sampling]` settings, or call `configure_logging()` last on the domain whose settings you want.
