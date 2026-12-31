"""The ``order_by`` option of a projection: the default sort of its queries, checked at ``Domain.init()``."""

from typing import Any

import pytest
from pydantic import BaseModel

from protean import Aggregate, DatabaseModel, Projection, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field


class ScoreWithoutOrderBy(Projection):
    key: str = auto(identifier=True)
    n: int | None = None
    group: int | None = None


class ScoreOrderedByDescendingNWithLimitTwo(
    ScoreWithoutOrderBy, order_by=("-n",), limit=2
):
    pass


class ScoreOrderedByGroupThenDescendingN(
    ScoreWithoutOrderBy, order_by=("group", "-n"), limit=10
):
    pass


class Score(ScoreWithoutOrderBy, order_by=("nope",)):
    pass


class ScoreOrderedByUnknownDescendingName(ScoreWithoutOrderBy, order_by=("-nope",)):
    pass


class ScoreOrderedByDoubleDash(ScoreWithoutOrderBy, order_by=("--n",)):
    pass


class ScoreOrderedByString(ScoreWithoutOrderBy, order_by="n"):
    pass


class ScoreOrderedByNonString(ScoreWithoutOrderBy, order_by=(1,)):
    pass


class ScoreOrderedByList(ScoreWithoutOrderBy, order_by=["-n", "group"]):
    pass


class Unordered(Projection):
    key: str = auto(identifier=True)
    n: int | None = None


class Numbered(Projection):
    key: str = auto(identifier=True)
    n: int | None = None


class NumberedOrderedByFieldName(Numbered, order_by=("-n",)):
    pass


class NumberedOrderedByFieldNameModel(
    DatabaseModel, part_of=NumberedOrderedByFieldName, database_type="memory"
):
    n = "num"


class Tagged(Projection):
    key: str = auto(identifier=True)
    tags: list[str] = field(default_factory=list)
    data: dict[str, Any] | list[Any] = field(default_factory=dict)
    counts: dict[str, int] | None = None


class TaggedOrderedByList(Tagged, order_by=("tags",)):
    pass


class TaggedOrderedByDict(Tagged, order_by=("-data",)):
    pass


class TaggedOrderedByTypedDict(Tagged, order_by=("counts",)):
    pass


class Counter(Aggregate):
    n: int | None = None


class Address(ValueObject):
    street: str | None = None
    city: str | None = None


class CustomerView(Projection):
    customer_id: str = auto(identifier=True)
    address: "Address | None" = None


class Profile(ValueObject):
    tags: list[str] = field(default_factory=list)
    data: dict[str, Any] | list[Any] = field(default_factory=dict)


class CustomerViewOrderedByStreet(CustomerView, order_by=("address__street",)):
    pass


class CustomerViewOrderedByStoredName(CustomerView, order_by=("-address_street",)):
    pass


class CustomerViewOrderedByAddress(CustomerView, order_by=("address",)):
    pass


class ProfileView(Projection):
    key: str = auto(identifier=True)
    profile: Profile | None = None
    addresses: list[Address] = field(default_factory=list)


class ProfileViewOrderedByProfileTags(ProfileView, order_by=("profile__tags",)):
    pass


class ProfileViewOrderedByProfileData(ProfileView, order_by=("-profile__data",)):
    pass


class ProfileViewOrderedByAddresses(ProfileView, order_by=("addresses",)):
    pass


def _ns(queryset):
    return [item.n for item in queryset.all().items]


class TestDefaultSort:
    @pytest.fixture(autouse=True)
    def register(self, test_domain):
        test_domain.register(ScoreOrderedByDescendingNWithLimitTwo)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(ScoreOrderedByDescendingNWithLimitTwo)
        # Storage order differs from either sort: (n, group).
        for key, (n, group) in enumerate([(1, 2), (3, 1), (2, 3)]):
            repo.add(
                ScoreOrderedByDescendingNWithLimitTwo(key=str(key), n=n, group=group)
            )

    def test_a_plain_query_sorts_by_the_option(self, test_domain):
        assert _ns(
            test_domain.view_for(ScoreOrderedByDescendingNWithLimitTwo).query
        ) == [3, 2]

    def test_an_explicit_sort_replaces_the_option(self, test_domain):
        assert _ns(
            test_domain.view_for(ScoreOrderedByDescendingNWithLimitTwo).query.order_by(
                "n"
            )
        ) == [1, 2]

    def test_an_explicit_sort_does_not_append_to_the_option(self, test_domain):
        # Appended to `-n`, the sort would give [3, 2]. Alone, `group` gives
        # the rows with group 1 and 2: n 3 and 1.
        query = test_domain.view_for(
            ScoreOrderedByDescendingNWithLimitTwo
        ).query.order_by("group")
        assert _ns(query) == [3, 1]

    def test_an_explicit_descending_sort(self, test_domain):
        assert _ns(
            test_domain.view_for(ScoreOrderedByDescendingNWithLimitTwo).query.order_by(
                "-n"
            )
        ) == [3, 2]

    def test_filter_limit_and_offset_keep_the_option(self, test_domain):
        query = test_domain.view_for(ScoreOrderedByDescendingNWithLimitTwo).query
        assert _ns(query.filter(n__gte=1)) == [3, 2]
        assert _ns(query.limit(3)) == [3, 2, 1]
        assert _ns(query.offset(1)) == [2, 1]

    def test_the_repository_query_sorts_by_the_option(self, test_domain):
        query = test_domain.repository_for(
            ScoreOrderedByDescendingNWithLimitTwo
        )._dao.query
        assert _ns(query) == [3, 2]

    def test_iteration_sorts_by_the_option(self, test_domain):
        assert [
            s.n
            for s in test_domain.view_for(ScoreOrderedByDescendingNWithLimitTwo).query
        ] == [3, 2]

    def test_an_empty_explicit_sort_keeps_the_option(self, test_domain):
        assert _ns(
            test_domain.view_for(ScoreOrderedByDescendingNWithLimitTwo).query.order_by(
                []
            )
        ) == [3, 2]

    def test_the_repr_shows_the_option(self, test_domain):
        assert "order_by: ['-n']" in repr(
            test_domain.view_for(ScoreOrderedByDescendingNWithLimitTwo).query
        )
        query = test_domain.view_for(
            ScoreOrderedByDescendingNWithLimitTwo
        ).query.order_by("n")
        assert "order_by: ['n']" in repr(query)


class TestDefaultSortWithSeveralKeys:
    def test_every_key_of_the_option_sorts(self, test_domain):
        test_domain.register(ScoreOrderedByGroupThenDescendingN)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(ScoreOrderedByGroupThenDescendingN)
        for key, (n, group) in enumerate([(1, 1), (3, 2), (2, 1), (4, 2)]):
            repo.add(ScoreOrderedByGroupThenDescendingN(key=str(key), n=n, group=group))

        # Sorted by `group` alone, the ties keep storage order: [1, 2, 3, 4].
        assert _ns(test_domain.view_for(ScoreOrderedByGroupThenDescendingN).query) == [
            2,
            1,
            4,
            3,
        ]


class TestAFieldThatItsModelRenames:
    def test_a_field_name_sorts(self, test_domain):
        test_domain.register(NumberedOrderedByFieldName)
        test_domain.register(NumberedOrderedByFieldNameModel)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(NumberedOrderedByFieldName)
        for key, n in enumerate([1, 3, 2]):
            repo.add(NumberedOrderedByFieldName(key=str(key), n=n))

        assert _ns(test_domain.view_for(NumberedOrderedByFieldName).query) == [3, 2, 1]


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
        test_domain.register(CustomerViewOrderedByStreet)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(CustomerViewOrderedByStreet)
        for key, street in enumerate(["b", "c", "a"]):
            repo.add(
                CustomerViewOrderedByStreet(
                    customer_id=str(key), address=Address(street=street)
                )
            )

        items = test_domain.view_for(CustomerViewOrderedByStreet).query.all().items
        assert [view.address.street for view in items] == ["a", "b", "c"]


class TestValidation:
    def test_an_unknown_name_raises_at_init_and_not_at_registration(self, test_domain):
        test_domain.register(Score)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "'nope'" in str(exc.value)
        assert "Score" in str(exc.value)

    def test_an_unknown_descending_name_raises(self, test_domain):
        test_domain.register(ScoreOrderedByUnknownDescendingName)

        with pytest.raises(IncorrectUsageError, match="'-nope'"):
            test_domain.init(traverse=False)

    def test_a_double_dash_raises(self, test_domain):
        test_domain.register(ScoreOrderedByDoubleDash)

        with pytest.raises(IncorrectUsageError, match="'--n'"):
            test_domain.init(traverse=False)

    def test_a_value_object_field_raises_and_names_its_attributes(self, test_domain):
        test_domain.register(Address)
        test_domain.register(CustomerViewOrderedByAddress)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "names 'address': `address`" in str(exc.value)
        assert "`address__street`, `address__city`" in str(exc.value)

    def test_a_stored_name_raises_and_names_the_attribute(self, test_domain):
        test_domain.register(Address)
        test_domain.register(CustomerViewOrderedByStoredName)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert (
            "`address_street` on `CustomerViewOrderedByStoredName` is a stored name"
            in str(exc.value)
        )
        assert "domain name: `address__street`" in str(exc.value)

    @pytest.mark.parametrize(
        "projection",
        [TaggedOrderedByList, TaggedOrderedByDict, TaggedOrderedByTypedDict],
    )
    def test_a_list_or_dict_field_raises(self, test_domain, projection):
        test_domain.register(projection)

        with pytest.raises(IncorrectUsageError, match="a list or dict field"):
            test_domain.init(traverse=False)

    def test_a_list_typed_by_a_type_statement_on_a_pydantic_model_raises(
        self, test_domain
    ):
        type Members = list[str]

        class Roster(BaseModel):
            members: Members

        class Team(Roster, Projection, order_by=("members",)):
            key: str = auto(identifier=True)

        test_domain.register(Team)

        with pytest.raises(IncorrectUsageError, match="a list or dict field"):
            test_domain.init(traverse=False)

    @pytest.mark.parametrize(
        "projection",
        [
            ProfileViewOrderedByProfileTags,
            ProfileViewOrderedByProfileData,
            ProfileViewOrderedByAddresses,
        ],
    )
    def test_a_value_object_list_or_dict_attribute_raises(
        self, test_domain, projection
    ):
        test_domain.register(Address)
        test_domain.register(Profile)
        test_domain.register(projection)

        with pytest.raises(IncorrectUsageError, match="a list or dict field"):
            test_domain.init(traverse=False)

    def test_a_string_raises(self, test_domain):
        test_domain.register(ScoreOrderedByString)

        with pytest.raises(
            IncorrectUsageError, match="takes a tuple or list of field names"
        ):
            test_domain.init(traverse=False)

    def test_a_non_string_entry_raises(self, test_domain):
        test_domain.register(ScoreOrderedByNonString)

        with pytest.raises(IncorrectUsageError, match="takes field names, got int"):
            test_domain.init(traverse=False)

    def test_a_list_and_a_descending_name_are_accepted(self, test_domain):
        test_domain.register(ScoreOrderedByList)
        test_domain.init(traverse=False)

        assert ScoreOrderedByList.meta_.order_by == ["-n", "group"]

    def test_check_collects_the_error(self, test_domain):
        test_domain.register(Score)
        report = test_domain.check(traverse=False)

        messages = [error["message"] for error in report["errors"]]
        assert any("'nope'" in message for message in messages)


class TestQuerySetClones:
    def test_a_clone_does_not_change_its_parent_sort(self, test_domain):
        test_domain.register(ScoreWithoutOrderBy)
        test_domain.init(traverse=False)

        repo = test_domain.repository_for(ScoreWithoutOrderBy)
        for key, (n, group) in enumerate([(2, 1), (1, 1), (3, 2)]):
            repo.add(ScoreWithoutOrderBy(key=str(key), n=n, group=group))

        first = test_domain.view_for(ScoreWithoutOrderBy).query.order_by("group")
        first.order_by("n")

        # Sorted by `group` then `n`, the result would be [1, 2, 3].
        assert _ns(first) == [2, 1, 3]
