# When to compose

DDD CQRS ES

Here is where to call `domain.init()` and push the domain context in a FastAPI app, a Flask app, a script and the Protean server. To learn why an application composes its domain once, at startup, see [Composition root](https://docs.proteanhq.com/dev/concepts/ports-and-adapters/#composition-root).

[Initialize the domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/initialize-domain/index.md) and [Activate the domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/activate-domain/index.md) describe the two calls.

## Compose in a FastAPI app

FastAPI is the recommended framework, because Protean provides its middleware and exception handlers.

Call `domain.init()` when the module loads, and add `DomainContextMiddleware` to the app. This example defines the domain in the same file. In a larger app, import it from its own module:

```
from fastapi import FastAPI

from protean import Aggregate, Domain
from protean.fields import field
from protean.integrations.fastapi import (
    DomainContextMiddleware,
    register_exception_handlers,
)

domain = Domain(name="Tasks")


class Task(Aggregate):
    title: str = field(max_length=200)


# Initialize the domain at module load time
domain.init()

app = FastAPI()

# Middleware pushes/pops domain context per request
app.add_middleware(
    DomainContextMiddleware,
    route_domain_map={"/": domain},
)

# Map domain exceptions to HTTP status codes
register_exception_handlers(app)
```

The middleware pushes a domain context for each request. It pops the context when the app returns the response, or when the request fails. The exception handlers turn exceptions such as `ValidationError` and `ObjectNotFoundError` into HTTP responses.

See [FastAPI Integration](https://docs.proteanhq.com/dev/guides/fastapi/index.md) for the full guide.

## Compose in a Flask app

Call `domain.init()` once in `create_app()`. Push the context in a `before_request` hook and pop it in a `teardown_request` hook. Keep the context you push on Flask's `g`, so the teardown hook pops that same context:

```
from flask import Flask, g

from protean import Aggregate, Domain
from protean.domain.context import has_domain_context
from protean.fields import field

domain = Domain()


class User(Aggregate):
    first_name: str | None = field(max_length=50, default=None)
    last_name: str | None = field(max_length=50, default=None)
    age: int | None = None


def create_app(config):
    app = Flask(__name__, static_folder=None)

    domain.config.from_object(config)

    domain.init()

    @app.before_request
    def push_context():
        if not has_domain_context():
            # Push up a Domain Context and keep it to pop later
            g.domain_context = domain.domain_context()
            g.domain_context.push()

    @app.teardown_request
    def pop_context(exc):
        # Pop the Domain Context this request pushed, even on an error
        context = g.pop("domain_context", None)
        if context is not None:
            context.pop(exc)

    return app
```

Flask runs the teardown hook when the request ends, even if the request fails.

## Compose in a script

Call `domain.init()` in a `main` function, and do the work in a `with` block:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Task(Aggregate):
    title: str = field(max_length=200)


def main():
    domain.init()

    with domain.domain_context():
        repo = domain.repository_for(Task)
        repo.add(Task(title="Write documentation"))


if __name__ == "__main__":
    main()
```

The block pops the context when it ends, even if the code inside it raises.

## Point the Protean server at your domain

Pass the module that holds your domain to `protean server`:

```
$ protean server --domain my_app.domain
```

The server initializes the domain and pushes a context for each message, so your module needs neither call. It pops the context when the handler finishes or fails.

See [Run the Server](https://docs.proteanhq.com/dev/guides/server/index.md) for the other ways to name the domain.
