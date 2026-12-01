"""Create a User through a command, its handler and a FastAPI POST endpoint.

Usage:
    curl -X POST http://localhost:8000/users/register \\
        -H "Content-Type: application/json" \\
        -d '{"user_id": "USR-001", "email": "alice@example.com", "name": "Alice"}'
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from protean import Domain, current_domain, handle
from protean.fields import Identifier, String

domain = Domain()


@domain.aggregate
class User:
    """A registered user."""

    user_id: Identifier(identifier=True)
    email: String(required=True, max_length=255)
    name: String(required=True, max_length=100)
    status: String(default="pending")

    def register(self):
        self.status = "registered"

    def activate(self):
        if self.status != "registered":
            raise ValueError(f"Cannot activate user in '{self.status}' status")
        self.status = "active"


@domain.command(part_of="User")
class RegisterUser:
    """A request to register a new user."""

    user_id: Identifier(required=True)
    email: String(required=True, max_length=255)
    name: String(required=True, max_length=100)


@domain.command_handler(part_of=User)
class UserCommandHandler:
    """Handles the commands that change a User."""

    @handle(RegisterUser)
    def handle_register_user(self, command: RegisterUser):
        user = User(
            user_id=command.user_id,
            email=command.email,
            name=command.name,
        )
        user.register()
        domain.repository_for(User).add(user)
        return user.user_id


app = FastAPI(title="User Registration API")


@app.middleware("http")
async def domain_context_middleware(request: Request, call_next):
    """Open a domain context so that endpoints can use `current_domain`."""
    with domain.domain_context():
        response = await call_next(request)
    return response


@app.post("/users/register", status_code=201)
async def register_user(request: Request):
    """Register a new user."""
    payload = await request.json()

    command = RegisterUser(
        user_id=payload["user_id"],
        email=payload["email"],
        name=payload["name"],
    )

    result = current_domain.process(command, asynchronous=False)

    return JSONResponse(
        status_code=201,
        content={"user_id": result, "status": "registered"},
    )


if __name__ == "__main__":
    import uvicorn

    domain.init(traverse=False)
    uvicorn.run(app, host="127.0.0.1", port=8000)
