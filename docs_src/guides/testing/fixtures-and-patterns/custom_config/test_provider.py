# --8<-- [start:provider]
# tests/integration/test_provider.py
from myapp import domain
from myapp.models import User

from protean.adapters.broker.redis import RedisBroker


def test_the_folder_uses_its_own_adapters():
    assert domain.databases["default"].config["provider"] == "postgresql"
    assert isinstance(domain.brokers["default"]._adapter, RedisBroker)


def test_a_user_round_trips():
    repo = domain.repository_for(User)
    assert repo.query.all().total == 0
    user = User(name="Alice")
    repo.add(user)
    assert repo.get(user.user_id).name == "Alice"


# --8<-- [end:provider]


def test_another_user_round_trips():
    assert domain.repository_for(User).query.all().total == 0
