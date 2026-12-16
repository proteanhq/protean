"""Attach request and tenant context to every command.

Usage:
    g.request_id = "req-1"
    domain.process(RegisterUser(...), asynchronous=False)
    # the enricher merges request context into the command's metadata.extensions
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    current_domain,
    g,
    handle,
)
from protean.fields import Identifier, String

domain = Domain()


class User(Aggregate):
    user_id: Identifier(identifier=True)
    email: String(required=True)


class RegisterUser(Command, part_of="User"):
    user_id: Identifier(required=True)
    email: String(required=True)


class UserCommandHandler(CommandHandler, part_of=User):
    @handle(RegisterUser)
    def register(self, command: RegisterUser):
        user = User(user_id=command.user_id, email=command.email)
        current_domain.repository_for(User).add(user)


@domain.command_enricher
def add_request_context(command):
    return {
        "request_id": getattr(g, "request_id", None),
        "tenant_id": getattr(g, "tenant_id", None),
    }


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        g.request_id = "req-1"
        g.tenant_id = "acme"
        domain.process(
            RegisterUser(user_id="U-1", email="user@example.com"),
            asynchronous=False,
        )
        print("command processed; request/tenant context merged into extensions")
