import pytest
from sqlalchemy import types as sa_types
from sqlalchemy.dialects import postgresql as psql
from sqlalchemy.exc import ProgrammingError

from protean import Aggregate, ValueObject
from protean.fields import FieldSpec, field
from protean.utils.globals import current_domain


# The adapter unwraps the ``dict | list`` union to pick the ARRAY item type.
class DictListAggregate(Aggregate):
    label: str | None = field(max_length=50, default=None)
    payloads = FieldSpec(
        list[dict],
        content_type=FieldSpec(dict | list, default=dict),
        default=list,
    )


class Point(ValueObject):
    x: int


class PointListAggregate(Aggregate):
    label: str | None = field(max_length=50, default=None)
    payloads: list[Point] = field(default_factory=list)


class StringListAggregate(Aggregate):
    label: str | None = field(max_length=50, default=None)
    tags: list[str] = field(default_factory=list)


class IntListAggregate(Aggregate):
    label: str | None = field(max_length=50, default=None)
    scores: list[int] = field(default_factory=list)


class FloatListAggregate(Aggregate):
    label: str | None = field(max_length=50, default=None)
    weights: list[float] = field(default_factory=list)


@pytest.mark.postgresql
class TestFieldSpecArrayColumnType:
    def test_list_of_dict_maps_to_json_array(self, test_domain):
        test_domain.register(DictListAggregate)

        model_cls = test_domain.repository_for(DictListAggregate)._database_model
        col_type = model_cls.payloads.property.columns[0].type

        assert isinstance(col_type, psql.ARRAY)
        assert isinstance(col_type.item_type, sa_types.JSON)

    def test_list_of_string_maps_to_string_array(self, test_domain):
        test_domain.register(StringListAggregate)

        model_cls = test_domain.repository_for(StringListAggregate)._database_model
        col_type = model_cls.tags.property.columns[0].type

        assert isinstance(col_type, psql.ARRAY)
        assert isinstance(col_type.item_type, sa_types.String)

    def test_list_of_integer_maps_to_integer_array(self, test_domain):
        test_domain.register(IntListAggregate)

        model_cls = test_domain.repository_for(IntListAggregate)._database_model
        col_type = model_cls.scores.property.columns[0].type

        assert isinstance(col_type, psql.ARRAY)
        assert isinstance(col_type.item_type, sa_types.Integer)

    def test_list_of_float_maps_to_float_array(self, test_domain):
        test_domain.register(FloatListAggregate)

        model_cls = test_domain.repository_for(FloatListAggregate)._database_model
        col_type = model_cls.weights.property.columns[0].type

        assert isinstance(col_type, psql.ARRAY)
        assert isinstance(col_type.item_type, sa_types.Float)


@pytest.mark.postgresql
class TestFieldSpecArrayPersistence:
    def test_list_of_dict_roundtrip(self, test_domain):
        test_domain.register(DictListAggregate)

        model_cls = test_domain.repository_for(DictListAggregate)._database_model
        agg = DictListAggregate(
            label="test", payloads=[{"key": "val"}, {"key2": "val2"}]
        )
        model_obj = model_cls.from_entity(agg)
        copy = model_cls.to_entity(model_obj)

        assert copy.payloads == [{"key": "val"}, {"key2": "val2"}]

    def test_list_of_string_roundtrip(self, test_domain):
        test_domain.register(StringListAggregate)

        model_cls = test_domain.repository_for(StringListAggregate)._database_model
        agg = StringListAggregate(label="test", tags=["alpha", "beta"])
        model_obj = model_cls.from_entity(agg)
        copy = model_cls.to_entity(model_obj)

        assert copy.tags == ["alpha", "beta"]

    def test_list_of_integer_roundtrip(self, test_domain):
        test_domain.register(IntListAggregate)

        model_cls = test_domain.repository_for(IntListAggregate)._database_model
        agg = IntListAggregate(label="test", scores=[10, 20, 30])
        model_obj = model_cls.from_entity(agg)
        copy = model_cls.to_entity(model_obj)

        assert copy.scores == [10, 20, 30]

    def test_list_of_dict_full_persistence(self, test_domain):
        test_domain.register(DictListAggregate)

        agg = DictListAggregate(label="persisted", payloads=[{"a": 1}, {"b": 2}])
        current_domain.repository_for(DictListAggregate).add(agg)

        refreshed = current_domain.repository_for(DictListAggregate).get(agg.id)
        assert refreshed.payloads == [{"a": 1}, {"b": 2}]

    def test_list_of_string_full_persistence(self, test_domain):
        test_domain.register(StringListAggregate)

        agg = StringListAggregate(label="persisted", tags=["x", "y"])
        current_domain.repository_for(StringListAggregate).add(agg)

        refreshed = current_domain.repository_for(StringListAggregate).get(agg.id)
        assert refreshed.tags == ["x", "y"]

    def test_list_of_integer_full_persistence(self, test_domain):
        test_domain.register(IntListAggregate)

        agg = IntListAggregate(label="persisted", scores=[42, 99])
        current_domain.repository_for(IntListAggregate).add(agg)

        refreshed = current_domain.repository_for(IntListAggregate).get(agg.id)
        assert refreshed.scores == [42, 99]


@pytest.mark.postgresql
@pytest.mark.parametrize(
    "aggregate_cls, item",
    [(DictListAggregate, {"x": 1}), (PointListAggregate, Point(x=1))],
)
class TestLookupsOnAnArrayOfJSONItems:
    @pytest.fixture
    def repo(self, test_domain, aggregate_cls, item):
        test_domain.register(aggregate_cls)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(aggregate_cls)
        # PostgreSQL raises for most of these lookups only when it compares a row.
        repo.add(aggregate_cls(payloads=[item]))
        yield repo
        repo._dao.delete_all()

    @pytest.mark.parametrize("lookup", ["any", "overlap", "gt", "gte", "lt", "lte"])
    def test_a_comparison_raises_a_database_error(self, repo, item, lookup):
        value = item if lookup == "any" else [item]

        with pytest.raises(ProgrammingError, match="json"):
            repo.query.filter(**{f"payloads__{lookup}": value}).all()

    def test_contains_raises_a_database_error(self, repo, item):
        # ``contains`` refuses a dict item before the query runs.
        value = ["x"] if isinstance(item, dict) else [item]

        with pytest.raises(ProgrammingError, match="json"):
            repo.query.filter(payloads__contains=value).all()

    def test_order_by_raises_a_database_error(self, repo, item):
        with pytest.raises(ProgrammingError, match="json"):
            repo.query.order_by("payloads").all()

    def test_exact_and_in_raise_before_the_query_runs(self, repo, item):
        with pytest.raises(NotImplementedError, match="no equality operator"):
            repo.query.filter(payloads=[item]).all()
        with pytest.raises(NotImplementedError, match="no equality operator"):
            repo.query.filter(payloads__in=[[item]]).all()
