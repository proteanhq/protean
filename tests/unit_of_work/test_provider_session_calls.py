"""A provider translates version conflicts and writes ``occ_trace`` records for a Unit of Work's sessions too."""

import pytest

from protean import Aggregate, UnitOfWork
from protean.adapters.database.memory import MemoryDatabase
from protean.fields import field


class Ledger(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Counter(Aggregate, database="secondary"):
    value: int = 0


@pytest.fixture
def calls(test_domain, monkeypatch):
    recorded: list[tuple[str, str, object]] = []

    def recording(method_name):
        real = getattr(MemoryDatabase, method_name)

        def wrapper(self, session):
            recorded.append((method_name, self.name, session))
            return real(self, session)

        return wrapper

    for method_name in ("flush", "commit", "rollback"):
        monkeypatch.setattr(MemoryDatabase, method_name, recording(method_name))
    return recorded


@pytest.fixture
def two_providers(test_domain):
    test_domain.config["databases"]["secondary"] = {"provider": "memory"}
    test_domain._initialize()
    test_domain.register(Ledger)
    test_domain.register(Counter)
    test_domain.init(traverse=False)
    return test_domain


def test_a_commit_flushes_then_commits_each_session_once_through_its_provider(
    two_providers, calls
):
    with UnitOfWork() as uow:
        two_providers.repository_for(Ledger).add(Ledger(name="Cash"))
        two_providers.repository_for(Counter).add(Counter(value=1))
        sessions = dict(uow._sessions)

    assert sorted(sessions) == ["default", "secondary"]
    uow_calls = [call for call in calls if call[2] in sessions.values()]
    assert [(method, name) for method, name, _ in uow_calls] == [
        ("flush", "default"),
        ("flush", "secondary"),
        ("commit", "default"),
        ("commit", "secondary"),
    ]
    for method, name, session in uow_calls:
        assert session is sessions[name], method


def test_a_rollback_rolls_back_each_session_once_through_its_provider(
    two_providers, calls
):
    with pytest.raises(RuntimeError, match="handler failed"):
        with UnitOfWork() as uow:
            two_providers.repository_for(Ledger).add(Ledger(name="Cash"))
            two_providers.repository_for(Counter).add(Counter(value=1))
            sessions = dict(uow._sessions)
            raise RuntimeError("handler failed")

    uow_calls = [call for call in calls if call[2] in sessions.values()]
    assert sorted((method, name) for method, name, _ in uow_calls) == [
        ("rollback", "default"),
        ("rollback", "secondary"),
    ]
    assert two_providers.repository_for(Ledger)._dao.query.all().items == []


def test_the_memory_provider_flush_reaches_the_session_flush(test_domain):
    test_domain.register(Ledger)
    test_domain.init(traverse=False)
    provider = test_domain.repository_for(Ledger)._dao.provider._adapter
    session = provider.get_session()

    provider.flush(session)
    try:
        assert session._db["flush_held"] is True
    finally:
        provider.rollback(session)
    assert session._db["flush_held"] is False
