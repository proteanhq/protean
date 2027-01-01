# `protean idempotency`

The `protean idempotency` command group manages the **consume-side idempotency markers** used by [`idempotent=True` projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/#opting-into-built-in-deduplication) and [`idempotent=True` subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/#idempotent-optional-default-false). Each processed message writes one `(message_id, handler)` marker (`ProcessedMessage`); this group prunes markers that are no longer needed.

All commands accept a `--domain` option to specify the domain module path (defaults to the current directory).

## Commands

| Command                       | Description                                   |
| ----------------------------- | --------------------------------------------- |
| `protean idempotency cleanup` | Prune markers older than the retention window |

## `protean idempotency cleanup`

Deletes idempotency markers older than the retention window, in bounded batches. A marker is only useful while its event can still be redelivered. The cleanup also deletes the broker messages a marker still holds, so a message whose send failed and whose event was not redelivered within the window is never sent. A marker's age is measured on the domain clock (`domain.clock`, real UTC by default). Run `protean idempotency cleanup` periodically from a cron job. Protean does not schedule the cleanup automatically today.

```
# Prune markers older than the configured retention window
protean idempotency cleanup --domain=my_domain

# Override the retention window and batch size for this run
protean idempotency cleanup --retention-hours=24 --batch-size=1000 --domain=my_domain
```

**Options**

| Option              | Description                              | Default                                                        |
| ------------------- | ---------------------------------------- | -------------------------------------------------------------- |
| `--domain`          | Domain module path                       | `.` (current directory)                                        |
| `--retention-hours` | Prune markers older than this many hours | `[consume_idempotency.cleanup].retention_hours` (168 = 7 days) |
| `--batch-size`      | Rows deleted per bounded batch           | `[consume_idempotency.cleanup].batch_size` (5000)              |

**Output**

```
Deleted 1240 idempotency marker(s).
```

When no projector or subscriber opts into idempotency, or nothing is old enough to prune:

```
No idempotency markers to clean up.
```

## Configuration

You can change the defaults in the `[consume_idempotency.cleanup]` section of `domain.toml`:

```
[consume_idempotency.cleanup]
retention_hours = 168   # Prune markers older than 7 days
batch_size = 5000       # Rows deleted per bounded batch
```

Deletes run in bounded batches of `batch_size` rows rather than one large `DELETE`, so a backlog of millions of markers clears without holding a long lock.

## Domain Discovery

The `protean idempotency` commands use the same domain discovery mechanism as other CLI commands. See [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) for the full resolution logic.

## See also

- [Projectors: Skip an event that was already applied](https://docs.proteanhq.com/dev/guides/consume-state/projectors/#opting-into-built-in-deduplication): Enabling `idempotent=True`.
- [ADR-0017](https://docs.proteanhq.com/dev/adr/0017-consume-side-idempotency-for-projectors/index.md): The consume-side idempotency design and its boundaries.
