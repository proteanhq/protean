"""The ``order_by`` option of a projection: the default sort of its queries, checked at ``Domain.init()``."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.projection import BaseProjection
from protean.core.value_object import BaseValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Dict, Identifier, Integer, List, String, ValueObject


class Score(BaseProjection):
    key = Identifier(identifier=True)
    n = Integer()
    group = Integer()


class Unordered(BaseProjection):
    key = Identifier(identifier=True)
    n = Integer()


class Numbered(BaseProjection):
    key = Identifier(identifier=True)
    n = Integer(referenced_as="num")


class Tagged(BaseProjection):
    key = Identifier(identifier=True)
    tags = List(String())
    data = Dict()


class Counter(BaseAggregate):
    n = Integer()


class Address(BaseValueObject):
    street = String()
    city = String()


class CustomerView(BaseProjection):
    customer_id = Identifier(identifier=True)
    address = ValueObject("Address")


class Profile(BaseValueObject):
    tags = List(String())
    data = Dict()


class ProfileView(BaseProjection):
    key = Identifier(identifier=True)
    profile = ValueObject(Profile)
    addresses = List(content_type=ValueObject(Address))


def _ns(queryset):
    return [item.n for item in queryset.all().items]


class TestDefaultSort:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(Score, order_by=("-n",), limit=2)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Score)
        # Storage order differs from either sort: (n, group).
        for key, (n, group) in enumerate([(1, 2), (3, 1), (2, 3)]):
            repo.add(Score(key=str(key), n=n, group=group))

    def test_a_plain_query_sorts_by_the_option(self, test_domain):
        assert _ns(test_domain.view_for(Score).query) == [3, 2]

    def test_an_explicit_sort_replaces_the_option(self, test_domain):
        assert _ns(test_domain.view_for(Score).query.order_by("n")) == [1, 2]

    def test_an_explicit_sort_does_not_append_to_the_option(self, test_domain):
        # Appended to `-n`, the sort would give [3, 2]. Alone, `group` gives
        # the rows with group 1 and 2: n 3 and 1.
        query = test_domain.view_for(Score).query.order_by("group")
        assert _ns(query) == [3, 1]

    def test_an_explicit_descending_sort(self, test_domain):
        assert _ns(test_domain.view_for(Score).query.order_by("-n")) == [3, 2]

    def test_filter_limit_and_offset_keep_the_option(self, test_domain):
        query = test_domain.view_for(Score).query
        assert _ns(query.filter(n__gte=1)) == [3, 2]
        assert _ns(query.limit(3)) == [3, 2, 1]
        assert _ns(query.offset(1)) == [2, 1]

    def test_the_repository_query_sorts_by_the_option(self, test_domain):
        query = test_domain.repository_for(Score)._dao.query
        assert _ns(query) == [3, 2]

    def test_iteration_sorts_by_the_option(self, test_domain):
        assert [s.n for s in test_domain.view_for(Score).query] == [3, 2]

    def test_an_empty_explicit_sort_keeps_the_option(self, test_domain):
        assert _ns(test_domain.view_for(Score).query.order_by([])) == [3, 2]

    def test_the_repr_shows_the_option(self, test_domain):
        assert "order_by: ['-n']" in repr(test_domain.view_for(Score).query)
        query = test_domain.view_for(Score).query.order_by("n")
        assert "order_by: ['n']" in repr(query)


class TestDefaultSortWithSeveralKeys:
    def test_every_key_of_the_option_sorts(self, test_domain):
        test_domain.register(Score, order_by=("group", "-n"), limit=10)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Score)
        for key, (n, group) in enumerate([(1, 1), (3, 2), (2, 1), (4, 2)]):
            repo.add(Score(key=str(key), n=n, group=group))

        # Sorted by `group` alone, the ties keep storage order: [1, 2, 3, 4].
        assert _ns(test_domain.view_for(Score).query) == [2, 1, 4, 3]


class TestReferencedAs:
    @pytest.mark.parametrize("option", [("-n",), ("-num",)])
    def test_a_field_name_and_its_attribute_name_both_sort(self, test_domain, option):
        test_domain.register(Numbered, order_by=option)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Numbered)
        for key, n in enumerate([1, 3, 2]):
            repo.add(Numbered(key=str(key), n=n))

        assert _ns(test_domain.view_for(Numbered).query) == [3, 2, 1]


class TestNoOption:
    def test_a_projection_without_the_option_keeps_storage_order(self, test_domain):
        test_domain.register(Unordered)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Unordered)
        for key, n in enumerate([1, 3, 2]):
            repo.add(Unordered(key=str(key), n=n))

        assert _ns(test_domain.view_for(Unordered).query) == [1, 3, 2]

    def test_an_aggregate_query_keeps_storage_order(self, test_domain):
        test_domain.register(Counter)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Counter)
        for n in [1, 3, 2]:
            repo.add(Counter(n=n))

        assert _ns(repo._dao.query) == [1, 3, 2]


class TestValueObjectAttribute:
    def test_a_string_named_value_object_attribute_sorts(self, test_domain):
        test_domain.register(Address)
        test_domain.register(CustomerView, order_by=("address_street",))
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(CustomerView)
        for key, street in enumerate(["b", "c", "a"]):
            repo.add(CustomerView(customer_id=str(key), address=Address(street=street)))

        items = test_domain.view_for(CustomerView).query.all().items
        assert [view.address.street for view in items] == ["a", "b", "c"]


class TestValidation:
    def test_an_unknown_name_raises_at_init_and_not_at_registration(self, test_domain):
        test_domain.register(Score, order_by=("nope",))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "'nope'" in str(exc.value)
        assert "Score" in str(exc.value)

    def test_an_unknown_descending_name_raises(self, test_domain):
        test_domain.register(Score, order_by=("-nope",))

        with pytest.raises(IncorrectUsageError, match="'-nope'"):
            test_domain.init(traverse=False)

    def test_a_double_dash_raises(self, test_domain):
        test_domain.register(Score, order_by=("--n",))

        with pytest.raises(IncorrectUsageError, match="'--n'"):
            test_domain.init(traverse=False)

    def test_a_value_object_field_raises_and_names_its_attributes(self, test_domain):
        test_domain.register(Address)
        test_domain.register(CustomerView, order_by=("address",))

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "'address', a value object field" in str(exc.value)
        assert "address_city, address_street" in str(exc.value)

    @pytest.mark.parametrize("option", [("tags",), ("-data",)])
    def test_a_list_or_dict_field_raises(self, test_domain, option):
        test_domain.register(Tagged, order_by=option)

        with pytest.raises(IncorrectUsageError, match="a list or dict field"):
            test_domain.init(traverse=False)

    @pytest.mark.parametrize(
        "option", [("profile_tags",), ("-profile_data",), ("addresses",)]
    )
    def test_a_value_object_list_or_dict_attribute_raises(self, test_domain, option):
        test_domain.register(Address)
        test_domain.register(Profile)
        test_domain.register(ProfileView, order_by=option)

        with pytest.raises(IncorrectUsageError, match="a list or dict field"):
            test_domain.init(traverse=False)

    def test_a_string_raises(self, test_domain):
        test_domain.register(Score, order_by="n")

        with pytest.raises(
            IncorrectUsageError, match="takes a tuple or list of field names"
        ):
            test_domain.init(traverse=False)

    def test_a_non_string_entry_raises(self, test_domain):
        test_domain.register(Score, order_by=(1,))

        with pytest.raises(IncorrectUsageError, match="takes field names, got int"):
            test_domain.init(traverse=False)

    def test_a_list_and_a_descending_name_are_accepted(self, test_domain):
        test_domain.register(Score, order_by=["-n", "group"])
        test_domain.init(traverse=False)

        assert Score.meta_.order_by == ["-n", "group"]

    def test_check_collects_the_error(self, test_domain):
        test_domain.register(Score, order_by=("nope",))
        report = test_domain.check(traverse=False)

        messages = [error["message"] for error in report["errors"]]
        assert any("'nope'" in message for message in messages)


class TestQuerySetClones:
    def test_a_clone_does_not_change_its_parent_sort(self, test_domain):
        test_domain.register(Score)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(Score)
        for key, (n, group) in enumerate([(2, 1), (1, 1), (3, 2)]):
            repo.add(Score(key=str(key), n=n, group=group))

        first = test_domain.view_for(Score).query.order_by("group")
        first.order_by("n")

        # Sorted by `group` then `n`, the result would be [1, 2, 3].
        assert _ns(first) == [2, 1, 3]
