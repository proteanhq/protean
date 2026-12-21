import pytest

from protean import Query
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import String

from .elements import GetOrdersByCustomer, GetOrdersPage, OrderSummary


class TestQueryCreation:
    def test_create_query_with_fields(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q = GetOrdersByCustomer(customer_id="C-123", status="pending")
        assert q.customer_id == "C-123"
        assert q.status == "pending"
        assert q.page == 1
        assert q.page_size == 20

    def test_defaults_applied(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q = GetOrdersByCustomer(customer_id="C-123")
        assert q.page == 1
        assert q.page_size == 20
        assert q.status is None

    def test_required_field_missing_raises(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError):
            GetOrdersByCustomer()

    def test_extra_fields_rejected(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError):
            GetOrdersByCustomer(customer_id="C-123", unknown_field="bad")


class TestQueryImmutability:
    def test_query_is_immutable(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q = GetOrdersByCustomer(customer_id="C-123")
        with pytest.raises(IncorrectUsageError, match="immutable"):
            q.customer_id = "C-456"

    def test_query_can_set_a_field_while_it_is_being_built(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersPage)
        test_domain.init(traverse=False)

        q = GetOrdersPage(customer_id="C-123", page=3)
        assert q.page_size == 30

        with pytest.raises(IncorrectUsageError, match="immutable"):
            q.page_size = 50


class TestQuerySerialization:
    def test_to_dict(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q = GetOrdersByCustomer(customer_id="C-123", status="pending")
        d = q.to_dict()
        assert d == {
            "customer_id": "C-123",
            "status": "pending",
            "page": 1,
            "page_size": 20,
        }

    def test_payload_property(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q = GetOrdersByCustomer(customer_id="C-123")
        assert q.payload["customer_id"] == "C-123"
        assert q.payload["page"] == 1

    def test_to_dict_returns_copy(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q = GetOrdersByCustomer(customer_id="C-123")
        d1 = q.to_dict()
        d2 = q.to_dict()
        assert d1 is not d2
        assert d1 == d2


class TestQueryEquality:
    def test_queries_with_same_data_are_equal(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q1 = GetOrdersByCustomer(customer_id="C-123", status="pending")
        q2 = GetOrdersByCustomer(customer_id="C-123", status="pending")
        assert q1 == q2

    def test_queries_with_different_data_are_not_equal(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q1 = GetOrdersByCustomer(customer_id="C-123")
        q2 = GetOrdersByCustomer(customer_id="C-456")
        assert q1 != q2

    def test_query_not_equal_to_different_type(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q = GetOrdersByCustomer(customer_id="C-123")
        assert q != "not a query"
        assert q != 42

    def test_query_is_hashable(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q = GetOrdersByCustomer(customer_id="C-123")
        assert hash(q) is not None

    def test_equal_queries_have_same_hash(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q1 = GetOrdersByCustomer(customer_id="C-123", status="pending")
        q2 = GetOrdersByCustomer(customer_id="C-123", status="pending")
        assert hash(q1) == hash(q2)

    def test_query_can_be_used_in_set(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q1 = GetOrdersByCustomer(customer_id="C-123")
        q2 = GetOrdersByCustomer(customer_id="C-123")
        q3 = GetOrdersByCustomer(customer_id="C-456")

        s = {q1, q2, q3}
        assert len(s) == 2


class TestQueryKeywordOnlyConstruction:
    def test_positional_dict_raises(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        with pytest.raises(TypeError) as exc:
            GetOrdersByCustomer(
                {"customer_id": "C-123", "status": "pending"},
                page=2,
            )
        assert str(exc.value) == (
            "GetOrdersByCustomer takes keyword arguments only. "
            "Build it from a dict of values as GetOrdersByCustomer(**(template | {...}))."
        )

    def test_merged_dict_unpacked_as_keywords(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        template = {"customer_id": "C-123", "status": "pending"}
        q = GetOrdersByCustomer(**(template | {"status": "shipped"}))
        assert q.customer_id == "C-123"
        assert q.status == "shipped"

    def test_non_dict_positional_arg_raises(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        with pytest.raises(TypeError) as exc:
            GetOrdersByCustomer("not a dict")
        assert str(exc.value) == (
            "GetOrdersByCustomer takes keyword arguments only. "
            "Build it from a dict of values as GetOrdersByCustomer(**(template | {...}))."
        )


class TestQueryHasNoMessageInfrastructure:
    def test_query_has_no_metadata(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        q = GetOrdersByCustomer(customer_id="C-123")
        assert not hasattr(q, "_metadata")

    def test_query_has_type_string_for_handler_routing(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        assert hasattr(GetOrdersByCustomer, "__type__")
        # Events and commands end their type string with a version such as ``.v1``.
        assert ".v" not in GetOrdersByCustomer.__type__

    def test_query_not_in_events_and_commands(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        for type_string in test_domain._events_and_commands:
            assert "GetOrdersByCustomer" not in type_string

    def test_query_has_no_aggregate_cluster(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(GetOrdersByCustomer)
        test_domain.init(traverse=False)

        assert not hasattr(GetOrdersByCustomer.meta_, "aggregate_cluster")


class FindByName(Query, part_of=OrderSummary):
    name: String(required=True)


class TestQueryFromDict:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(OrderSummary)
        test_domain.register(FindByName)
        test_domain.init(traverse=False)

    def test_builds_query(self):
        query = FindByName.from_dict({"name": "a"})

        assert isinstance(query, FindByName)
        assert query.name == "a"

    def test_reports_missing_required_field(self):
        with pytest.raises(ValidationError) as exc:
            FindByName.from_dict({})

        assert exc.value.messages == {"name": ["is required"]}

    def test_refuses_underscore_key(self):
        with pytest.raises(ValidationError) as exc:
            FindByName.from_dict({"name": "a", "_initialized": False})

        assert list(exc.value.messages) == ["_initialized"]

    @pytest.mark.parametrize("data", [[], "name", None])
    def test_refuses_input_that_is_not_a_dict(self, data):
        with pytest.raises(TypeError) as exc:
            FindByName.from_dict(data)

        assert str(exc.value) == (
            f"FindByName.from_dict() takes a dict, but received {type(data).__name__}."
        )
