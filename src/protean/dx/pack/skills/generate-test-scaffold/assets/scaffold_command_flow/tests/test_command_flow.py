import pytest
from fastapi.testclient import TestClient

from myapp.domain import RegisterUser, User, UserRegistered, app, domain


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
