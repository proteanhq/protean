# Message Enrichment Anti-Patterns

## Wrong enricher signature

Command and event enrichers have different signatures. An event enricher that
leaves out the `aggregate` parameter raises `TypeError` (`add_ctx() takes 1
positional argument but 2 were given`) inside `aggregate.raise_()`, so the
event is never appended.

```python
# fragment
# WRONG: event enricher missing the aggregate parameter
@domain.event_enricher
def add_ctx(event):
    return {...}
```

```python
# RIGHT
@domain.event_enricher
def add_ctx(event, aggregate):
    return {...}

# Command enrichers take only the command
@domain.command_enricher
def add_ctx(command):
    return {...}
```

## Mutating the message

Enrichers return data; they must not reach into the message and mutate it.
The metadata's `extensions` dict refuses in-place changes, so the WRONG
version raises `IncorrectUsageError`.

```python
# fragment
# WRONG
@domain.command_enricher
def add_ctx(command):
    command._metadata.extensions["request_id"] = g.request_id
    return None
```

```python
# RIGHT
@domain.command_enricher
def add_ctx(command):
    return {"request_id": getattr(g, "request_id", None)}
```

## Unsafe context access aborts the message

An enricher that raises stops the command from being processed (or the event from
being appended). Reading a missing attribute off `g` is the usual culprit.

```python
# fragment
# WRONG: raises AttributeError when request_id isn't set
@domain.command_enricher
def add_ctx(command):
    return {"request_id": g.request_id}
```

```python
# RIGHT: degrade gracefully
@domain.command_enricher
def add_ctx(command):
    return {"request_id": getattr(g, "request_id", None)}
```

## Doing work in an enricher

Enrichers run on the hot path of every command/event. They should read context and
return a dict. It should not load aggregates, hit the database, or call services.

```python
# fragment
# WRONG: I/O in an enricher
@domain.event_enricher
def add_ctx(event, aggregate):
    user = current_domain.repository_for(User).get(aggregate.created_by)  # NO
    return {"user_email": user.email}
```

Capture what you need into `g` earlier (e.g. in middleware) and read it here.

## Non-callable enricher

An enricher is invoked to build a message's metadata, so it must be callable: a
plain function or a callable object (a class with `__call__`). Registering a
non-callable value raises `IncorrectUsageError` (`USAGE_ENRICHER_NOT_CALLABLE`).

```python
# fragment
# WRONG: a dict is not callable
domain.register_command_enricher({"request_id": "static"})
```

```python
# RIGHT: a function
@domain.command_enricher
def add_ctx(command):
    return {"request_id": getattr(g, "request_id", None)}

# RIGHT: a callable object
class TenantEnricher:
    def __call__(self, command):
        return {"tenant_id": current_tenant()}

domain.register_command_enricher(TenantEnricher())
```
