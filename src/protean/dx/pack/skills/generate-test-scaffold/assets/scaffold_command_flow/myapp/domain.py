"""A RegisterUser command flow through its handler and a FastAPI endpoint.

The endpoint tests in `tests/` need the `fastapi` and `httpx` packages. A
project without FastAPI keeps only the handler tests.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    current_domain,
    handle,
)
from protean.fields import Identifier, String

domain = Domain()


class UserRegistered(Event, part_of="User"):
    """A new user registered."""

    user_id: Identifier(required=True)
    email: String(required=True)
    name: String(required=True)


class User(Aggregate):
    """A person who signs up for the system."""

    email: String(required=True, max_length=255)
    name: String(required=True, max_length=100)
    status: String(default="pending")

    @classmethod
    def register(cls, email, name):
        user = cls(email=email, name=name, status="registered")
        user.raise_(
            UserRegistered(
                user_id=user.id,
                email=user.email,
                name=user.name,
            )
        )
        return user

    def activate(self):
        if self.status != "registered":
            raise ValueError(f"Cannot activate user in '{self.status}' status")
        self.status = "active"


class RegisterUser(Command, part_of="User"):
    """Register a new user."""

    email: String(required=True, max_length=255)
    name: String(required=True, max_length=100)


class UserCommandHandler(CommandHandler, part_of=User):
    """Handles the commands that target a User."""

    @handle(RegisterUser)
    def handle_register(self, command: RegisterUser):
        user = User.register(email=command.email, name=command.name)
        domain.repository_for(User).add(user)
        return user.id


app = FastAPI(title="User Registration API")


@app.middleware("http")
async def domain_context_middleware(request: Request, call_next):
    with domain.domain_context():
        response = await call_next(request)
    return response


@app.post("/users/register", status_code=201)
async def register_user(request: Request):
    """Register a new user."""
    payload = await request.json()
    command = RegisterUser(
        email=payload["email"],
        name=payload["name"],
    )
    result = current_domain.process(command)
    return JSONResponse(
        status_code=201,
        content={"user_id": str(result), "status": "registered"},
    )
