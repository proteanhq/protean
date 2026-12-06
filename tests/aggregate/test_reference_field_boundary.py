import inspect

import pytest

from protean.fields.association import Reference

from .elements import Account, Author


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Account)
    test_domain.register(Author, part_of=Account)
    test_domain.init(traverse=False)


class TestReferenceFetchUsesRepository:
    def test_fetch_objects_delegates_through_repository_not_dao(self):
        """The repository keeps a reference field's load within the aggregate boundary."""
        source = inspect.getsource(Reference._fetch_objects)
        assert ".find_by(" in source, (
            "Reference._fetch_objects should call repo.find_by()"
        )
        assert "._dao." not in source, (
            "Reference._fetch_objects should not bypass the repository "
            "by accessing ._dao directly"
        )

    def test_lazy_load_returns_correct_aggregate(self, test_domain):
        account = Account(
            email="jane.doe@gmail.com",
            password="x1y2z3",
            username="janedoe",
            author=Author(first_name="Jane", last_name="Doe"),
        )
        test_domain.repository_for(Account).add(account)

        # A child read on its own has no loaded parent, so its link fetches one.
        author = test_domain.repository_for(Author)._dao.get(account.author.id)
        assert "account" not in author.__dict__

        loaded = author.account
        assert loaded.email == "jane.doe@gmail.com"
        assert loaded.password == "x1y2z3"
        assert loaded.username == "janedoe"

    def test_lazy_load_caches_result(self, test_domain):
        account = Account(
            email="john.doe@gmail.com",
            password="a1b2c3",
            author=Author(first_name="John", last_name="Doe"),
        )
        test_domain.repository_for(Account).add(account)

        author = test_domain.repository_for(Author)._dao.get(account.author.id)
        assert "account" not in author.__dict__

        first_load = author.account
        assert "account" in author.__dict__

        second_load = author.account
        assert first_load.email == second_load.email
