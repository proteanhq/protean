"""Tests for the ``UnitOfWork`` that ``@use_case`` runs a method in."""

import asyncio

import pytest

from protean import Aggregate, ApplicationService, Domain, UnitOfWork, use_case
from protean.exceptions import TransactionError
from protean.utils.globals import current_domain, current_uow


class User(Aggregate):
    name: str


class UserService(ApplicationService, part_of=User):
    @use_case
    def register(self, name: str) -> bool:
        current_domain.repository_for(User).add(User(name=name))
        return bool(current_uow)

    @use_case
    async def register_async(self) -> bool:
        return bool(current_uow)

    @use_case
    def register_each(self):
        yield bool(current_uow)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(UserService)
    test_domain.init(traverse=False)


def stored_names(domain) -> list[str]:
    """Return the names a query outside the active ``UnitOfWork`` finds."""
    repository = domain.repository_for(User)
    return [user.name for user in repository._dao.outside_uow().query.all().items]


def test_a_use_case_commits_when_it_returns(test_domain):
    assert UserService().register("Ann") is True
    assert stored_names(test_domain) == ["Ann"]


def test_a_use_case_joins_the_outer_unit_of_work(test_domain):
    with UnitOfWork():
        UserService().register("Ann")
        assert stored_names(test_domain) == []

    assert stored_names(test_domain) == ["Ann"]


def test_an_outer_rollback_discards_the_work_of_a_use_case(test_domain):
    uow = UnitOfWork()
    uow.start()
    UserService().register("Ann")
    uow.rollback()

    assert stored_names(test_domain) == []


def test_an_async_method_body_runs_outside_the_unit_of_work():
    assert asyncio.run(UserService().register_async()) is False


def test_a_generator_method_body_runs_outside_the_unit_of_work():
    assert list(UserService().register_each()) == [False]


def test_a_use_case_inside_the_unit_of_work_of_another_domain_raises(test_domain):
    other = Domain(name="Other")
    other.init(traverse=False)

    with other.domain_context():
        uow = UnitOfWork()
        uow.start()
        try:
            with test_domain.domain_context():
                with pytest.raises(TransactionError):
                    UserService().register("Ann")
        finally:
            uow.rollback()

    assert stored_names(test_domain) == []
