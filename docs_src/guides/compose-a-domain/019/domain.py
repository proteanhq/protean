# --8<-- [start:full]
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


# --8<-- [end:full]

domain.init()
