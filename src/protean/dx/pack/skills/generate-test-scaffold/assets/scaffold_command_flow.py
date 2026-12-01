"""Test a RegisterUser command flow through its handler and a FastAPI endpoint.

The endpoint tests need the `fastapi` and `httpx` packages. A project without
FastAPI keeps only the handler tests.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from protean import Domain, current_domain, handle
from protean.fields import Identifier, String

domain = Domain()


@domain.event(part_of="User")
class UserRegistered:
    """A new user registered."""

    user_id: Identifier(required=True)
    email: String(required=True)
    name: String(required=True)


@domain.aggregate
class User:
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


@domain.command(part_of="User")
class RegisterUser:
    """Register a new user."""

    email: String(required=True, max_length=255)
    name: String(required=True, max_length=100)


@domain.command_handler(part_of=User)
class UserCommandHandler:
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


# --- Tests ---

import pytest
from fastapi.testclient import TestClient


class TestUser:
    def test_register_raises_user_registered(self):
        user = User.register(email="a@test.com", name="Alice")
        assert user.status == "registered"
        assert len(user._events) == 1
        event = user._events[0]
        assert isinstance(event, UserRegistered)
        assert event.user_id == user.id
        assert event.email == "a@test.com"

    def test_activate_a_registered_user(self):
        user = User.register(email="a@test.com", name="Alice")
        user.activate()
        assert user.status == "active"

    def test_cannot_activate_a_pending_user(self):
        user = User(email="a@test.com", name="Alice")
        with pytest.raises(
            ValueError, match="Cannot activate user in 'pending' status"
        ):
            user.activate()


class TestHandlerProcessing:
    def test_register_user_creates_and_persists(self):
        result = domain.process(RegisterUser(email="a@test.com", name="Alice"))

        user = domain.repository_for(User).get(result)
        assert user.status == "registered"
        assert user.email == "a@test.com"

    def test_each_command_creates_its_own_user(self):
        first = domain.process(RegisterUser(email="a@test.com", name="A"))
        second = domain.process(RegisterUser(email="b@test.com", name="B"))

        assert first != second
        assert domain.repository_for(User).get(second).email == "b@test.com"


class TestRegisterEndpoint:
    @pytest.fixture
    def client(self):
        return TestClient(app)

    def test_register_returns_201_and_persists(self, client):
        response = client.post(
            "/users/register", json={"email": "a@test.com", "name": "Alice"}
        )

        assert response.status_code == 201
        data = response.json()
        assert data["status"] == "registered"
        user = domain.repository_for(User).get(data["user_id"])
        assert user.name == "Alice"
