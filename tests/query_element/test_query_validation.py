from typing import Any

import pytest

from protean import Aggregate, Projection, Query
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import HasOne, Identifier, String


class BadQuery(Query):
    name = String()


class AbstractQuery(Query, abstract=True):
    keyword = String()


class User(Aggregate):
    name = String()


class GetUser(Query, part_of="User"):
    user_id = Identifier(required=True)


class FindItems(Query, part_of="NonExistentProjection"):
    keyword = String()


class UnregisteredProjection(Projection):
    item_id = Identifier(identifier=True)
    name = String()


class FindItemsOfUnregisteredProjection(Query, part_of=UnregisteredProjection):
    keyword = String()


class TestQueryPartOfValidation:
    def test_query_without_part_of_raises_error(self, test_domain):
        with pytest.raises(
            IncorrectUsageError,
            match="needs to be associated with a projection",
        ):
            test_domain.register(BadQuery)

    def test_abstract_query_without_part_of_is_allowed(self, test_domain):
        """An abstract query with no `part_of` registers and the domain initializes."""
        test_domain.register(AbstractQuery, abstract=True)
        test_domain.init(traverse=False)

        assert AbstractQuery.meta_.abstract is True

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
            match="Field `account` of `BadQuery` is a `HasOne` field of `Account`. A query holds no entity or aggregate.",
        ):
            from protean import Entity

            class Account(Entity):
                password_hash = String()

            class BadQuery(Query):
                name = String()
                account = HasOne(Account)
