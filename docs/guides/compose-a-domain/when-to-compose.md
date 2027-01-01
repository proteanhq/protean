# When to compose

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is where to call `domain.init()` and push the domain context in a FastAPI app, a
Flask app, a script and the Protean server. To learn why an application composes its
domain once, at startup, see
[Composition root](../../concepts/ports-and-adapters/index.md#composition-root).

[Initialize the domain](./initialize-domain.md) and
[Activate the domain](./activate-domain.md) describe the two calls.

## Compose in a FastAPI app

FastAPI is the recommended framework, because Protean provides its middleware and
exception handlers.

Call `domain.init()` when the module loads, and add `DomainContextMiddleware` to the
app. This example defines the domain in the same file. In a larger app, import it
from its own module:

```python
--8<-- "guides/compose-a-domain/when-to-compose/001/domain.py:full"
```

The middleware pushes a domain context for each request. It pops the context when the
app returns the response, or when the request fails. The exception handlers turn
exceptions such as `ValidationError` and `ObjectNotFoundError` into HTTP responses.

See [FastAPI Integration](../fastapi/index.md) for the full guide.

## Compose in a Flask app

Call `domain.init()` once in `create_app()`. Push the context in a `before_request`
hook and pop it in a `teardown_request` hook. Keep the context you push on Flask's
`g`, so the teardown hook pops that same context:

```python hl_lines="23 28 30 35"
--8<-- "guides/compose-a-domain/019/domain.py:full"
```

Flask runs the teardown hook when the request ends, even if the request fails.

## Compose in a script

Call `domain.init()` in a `main` function, and do the work in a `with` block:

```python
--8<-- "guides/compose-a-domain/when-to-compose/002/domain.py:full"
```

The block pops the context when it ends, even if the code inside it raises.

## Point the Protean server at your domain

Pass the module that holds your domain to `protean server`:

```shell
$ protean server --domain my_app.domain
```

The server initializes the domain and pushes a context for each message, so your module
needs neither call. It pops the context when the handler finishes or fails.

See [Run the Server](../server/index.md) for the other ways to name the domain.
