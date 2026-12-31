from typing import Any

import pytest

from protean import Aggregate, Projection, Query
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import auto


class BadQuery(Query):
    name: str | None = None


class AbstractQuery(Query, abstract=True):
    keyword: str | None = None


class User(Aggregate):
    name: str | None = None


class GetUser(Query, part_of="User"):
    user_id: str


class FindItems(Query, part_of="NonExistentProjection"):
    keyword: str | None = None


class UnregisteredProjection(Projection):
    item_id: str = auto(identifier=True)
    name: str | None = None


class FindItemsOfUnregisteredProjection(Query, part_of=UnregisteredProjection):
    keyword: str | None = None


class TestQueryPartOfValidation:
    def test_query_without_part_of_raises_error(self, test_domain):
        with pytest.raises(
            IncorrectUsageError,
            match="needs to be associated with a projection",
        ):
            test_domain.register(BadQuery)

    def test_an_abstract_query_needs_no_part_of(self, test_domain):
        class ItemView(Projection):
            item_id: str = auto(identifier=True)

        class FindItemsByKeyword(AbstractQuery, part_of=ItemView):
            pass

        test_domain.register(ItemView)
        test_domain.register(FindItemsByKeyword)
        test_domain.init(traverse=False)

        assert AbstractQuery.meta_.abstract is True
        assert FindItemsByKeyword(keyword="pen").keyword == "pen"

    def test_part_of_must_reference_projection(self, test_domain):
        test_domain.register(User)
        test_domain.register(GetUser)

        with pytest.raises(ConfigurationError):
            test_domain.init(traverse=False)

    def test_part_of_unresolved_string_raises_error(self, test_domain):
        test_domain.register(FindItems)

        with pytest.raises(ConfigurationError):
            test_domain.init(traverse=False)

    def test_query_part_of_unregistered_projection(self, test_domain):
        test_domain.register(FindItemsOfUnregisteredProjection)

        with pytest.raises(IncorrectUsageError, match="is not a Projection"):
            test_domain.init(traverse=False)


class TestBaseQueryInstantiation:
    def test_base_query_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError, match="BaseQuery cannot be instantiated"):
            Query()

    def test_parametrized_base_query_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError, match="BaseQuery cannot be instantiated"):
            Query[Any]()


class TestQueryFieldTypeRestrictions:
    def test_association_fields_rejected(self):
        with pytest.raises(
            IncorrectUsageError,
            match="Field `account` of `BadQuery` names the entity `Account`. A query holds no entity or aggregate.",
        ):
            from protean import Entity

            class Account(Entity):
                password_hash: str | None = None

            class BadQuery(Query):
                name: str | None = None
                account: Account | None = None
