import pytest

from protean import Query
from protean.fields import (
    Boolean,
    Float,
    Identifier,
    Integer,
    List,
    String,
    ValueObject,
)

from .elements import Money, OrderSummary, ProductSearch


class TestBasicFieldTypes:
    def test_string_field(self, test_domain):
        class SearchByName(Query, part_of=ProductSearch):
            name = String(max_length=100)

        test_domain.register(ProductSearch)
        test_domain.register(SearchByName)
        test_domain.init(traverse=False)

        q = SearchByName(name="laptop")
        assert q.name == "laptop"

    def test_integer_field(self, test_domain):
        class GetPaged(Query, part_of=OrderSummary):
            page = Integer(default=1)
            size = Integer(default=10)

        test_domain.register(OrderSummary)
        test_domain.register(GetPaged)
        test_domain.init(traverse=False)

        q = GetPaged(page=3, size=50)
        assert q.page == 3
        assert q.size == 50

    def test_float_field(self, test_domain):
        class FilterByPrice(Query, part_of=ProductSearch):
            min_price = Float(default=0.0)
            max_price = Float()

        test_domain.register(ProductSearch)
        test_domain.register(FilterByPrice)
        test_domain.init(traverse=False)

        q = FilterByPrice(max_price=99.99)
        assert q.min_price == 0.0
        assert q.max_price == 99.99

    def test_identifier_field(self, test_domain):
        class GetById(Query, part_of=ProductSearch):
            item_id = Identifier(required=True)

        test_domain.register(ProductSearch)
        test_domain.register(GetById)
        test_domain.init(traverse=False)

        q = GetById(item_id="abc-123")
        assert q.item_id == "abc-123"

    def test_boolean_field(self, test_domain):
        class FilterActive(Query, part_of=OrderSummary):
            active_only = Boolean(default=True)

        test_domain.register(OrderSummary)
        test_domain.register(FilterActive)
        test_domain.init(traverse=False)

        q = FilterActive()
        assert q.active_only is True

        q2 = FilterActive(active_only=False)
        assert q2.active_only is False

    def test_list_field(self, test_domain):
        class FilterByStatuses(Query, part_of=OrderSummary):
            statuses = List(content_type=String, default=list)

        test_domain.register(OrderSummary)
        test_domain.register(FilterByStatuses)
        test_domain.init(traverse=False)

        q = FilterByStatuses(statuses=["pending", "shipped"])
        assert q.statuses == ["pending", "shipped"]


class TestValueObjectFields:
    def test_optional_value_object(self, test_domain):
        class SearchWithBudget(Query, part_of=ProductSearch):
            keyword = String()
            budget = ValueObject(Money)

        test_domain.register(ProductSearch)
        test_domain.register(SearchWithBudget)
        test_domain.init(traverse=False)

        q = SearchWithBudget(keyword="laptop")
        assert q.budget is None

        q2 = SearchWithBudget(
            keyword="laptop",
            budget=Money(amount=99.99, currency="USD"),
        )
        assert q2.budget.amount == 99.99
        assert q2.budget.currency == "USD"

    def test_required_value_object(self, test_domain):
        class SearchWithPrice(Query, part_of=ProductSearch):
            min_price = ValueObject(Money, required=True)

        test_domain.register(ProductSearch)
        test_domain.register(SearchWithPrice)
        test_domain.init(traverse=False)

        from protean.exceptions import ValidationError

        with pytest.raises(ValidationError):
            SearchWithPrice()

        q = SearchWithPrice(min_price=Money(amount=50.0, currency="EUR"))
        assert q.min_price.amount == 50.0

    def test_annotation_style_optional_vo(self, test_domain):
        class SearchAnnotated(Query, part_of=ProductSearch):
            keyword: String(required=True)
            budget: ValueObject(Money)

        test_domain.register(ProductSearch)
        test_domain.register(SearchAnnotated)
        test_domain.init(traverse=False)

        q = SearchAnnotated(keyword="tablet")
        assert q.budget is None

        q2 = SearchAnnotated(
            keyword="tablet",
            budget=Money(amount=200.0, currency="GBP"),
        )
        assert q2.budget.amount == 200.0
        assert q2.budget.currency == "GBP"

    def test_annotation_style_required_vo(self, test_domain):
        class SearchAnnotatedRequired(Query, part_of=ProductSearch):
            budget: ValueObject(Money, required=True)

        test_domain.register(ProductSearch)
        test_domain.register(SearchAnnotatedRequired)
        test_domain.init(traverse=False)

        q = SearchAnnotatedRequired(budget=Money(amount=10.0))
        assert q.budget.amount == 10.0

    def test_vo_serialization_in_to_dict(self, test_domain):
        class SearchWithBudget(Query, part_of=ProductSearch):
            keyword = String(required=True)
            budget = ValueObject(Money, required=True)

        test_domain.register(ProductSearch)
        test_domain.register(SearchWithBudget)
        test_domain.init(traverse=False)

        q = SearchWithBudget(
            keyword="laptop",
            budget=Money(amount=50.0, currency="EUR"),
        )
        d = q.to_dict()
        assert d["keyword"] == "laptop"
        assert d["budget"] == {"amount": 50.0, "currency": "EUR"}
