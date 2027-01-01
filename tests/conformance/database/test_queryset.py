import pytest

from protean import Aggregate, Entity, Record
from protean.fields import field
from protean.port.database import DatabaseCapabilities


class OrderItem(Entity, part_of="Order"):
    product_id: str | None = field(max_length=50, default=None)
    quantity: int | None = None
    price: float | None = None


class Order(Aggregate):
    items: list[OrderItem] = field(default_factory=list)


class OrderItemWithoutLimit(Entity, part_of="OrderWithUnlimitedItems", limit=None):
    product_id: str | None = field(max_length=50, default=None)
    quantity: int | None = None
    price: float | None = None


class OrderWithUnlimitedItems(Aggregate):
    items: list[OrderItemWithoutLimit] = field(default_factory=list)


class OrderItemLimitedToTen(Entity, part_of="OrderWithTenItemLimit", limit=10):
    product_id: str | None = field(max_length=50, default=None)
    quantity: int | None = None
    price: float | None = None


class OrderWithTenItemLimit(Aggregate):
    items: list[OrderItemLimitedToTen] = field(default_factory=list)


class OrderItemWithNegativeLimit(
    Entity, part_of="OrderWithNegativeItemLimit", limit=-1
):
    product_id: str | None = field(max_length=50, default=None)
    quantity: int | None = None
    price: float | None = None


class OrderWithNegativeItemLimit(Aggregate):
    items: list[OrderItemWithNegativeLimit] = field(default_factory=list)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestQuerySetLimit:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.register(OrderWithUnlimitedItems)
        test_domain.register(OrderItemWithoutLimit)
        test_domain.register(OrderWithTenItemLimit)
        test_domain.register(OrderItemLimitedToTen)
        test_domain.register(OrderWithNegativeItemLimit)
        test_domain.register(OrderItemWithNegativeLimit)
        test_domain.init(traverse=False)

    def test_default_queryset_limit_is_applied(self, test_domain):
        order = Order(
            items=[
                OrderItem(product_id=f"PROD-{i}", quantity=1, price=9.99)
                for i in range(101)
            ]
        )
        test_domain.repository_for(Order).add(order)

        assert test_domain.repository_for(OrderItem).query._limit == 100

        order = test_domain.repository_for(Order).get(order.id)

        assert len(order.items) == 100

        assert len(test_domain.repository_for(OrderItem).query.limit(None).all()) == 101

    def test_no_queryset_limit_is_applied_if_limit_is_set_to_none(self, test_domain):
        order = OrderWithUnlimitedItems(
            items=[
                OrderItemWithoutLimit(product_id=f"PROD-{i}", quantity=1, price=9.99)
                for i in range(101)
            ]
        )
        test_domain.repository_for(OrderWithUnlimitedItems).add(order)

        assert test_domain.repository_for(OrderItemWithoutLimit).query._limit is None

        order = test_domain.repository_for(OrderWithUnlimitedItems).get(order.id)

        assert len(order.items) == 101

    def test_queryset_limit_is_applied_if_limit_is_set(self, test_domain):
        order = OrderWithTenItemLimit(
            items=[
                OrderItemLimitedToTen(product_id=f"PROD-{i}", quantity=1, price=9.99)
                for i in range(101)
            ]
        )
        test_domain.repository_for(OrderWithTenItemLimit).add(order)

        assert test_domain.repository_for(OrderItemLimitedToTen).query._limit == 10

        order = test_domain.repository_for(OrderWithTenItemLimit).get(order.id)

        assert len(order.items) == 10

    def test_no_queryset_limit_is_applied_if_limit_is_set_to_negative_value(
        self, test_domain
    ):
        order = OrderWithNegativeItemLimit(
            items=[
                OrderItemWithNegativeLimit(
                    product_id=f"PROD-{i}", quantity=1, price=9.99
                )
                for i in range(101)
            ]
        )
        test_domain.repository_for(OrderWithNegativeItemLimit).add(order)

        assert (
            test_domain.repository_for(OrderItemWithNegativeLimit).query._limit is None
        )

        order = test_domain.repository_for(OrderWithNegativeItemLimit).get(order.id)

        assert len(order.items) == 101


class Member(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21
    nickname: str | None = field(max_length=50, default=None)


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestQuerySetCount:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Member)
        test_domain.init(traverse=False)

    def _seed(self, test_domain):
        repo = test_domain.repository_for(Member)
        repo.add(Member(first_name="Alice", last_name="Wonder", age=30))
        repo.add(Member(first_name="Bob", last_name="Wonder", age=40))
        repo.add(Member(first_name="Carol", last_name="Other", age=25))

    def test_count_on_empty_repository_is_zero(self, test_domain):
        assert test_domain.repository_for(Member).query.count() == 0

    def test_count_returns_total(self, test_domain):
        self._seed(test_domain)
        assert test_domain.repository_for(Member).query.count() == 3

    def test_count_with_filter(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(Member)
        assert repo.query.filter(last_name="Wonder").count() == 2
        assert repo.query.filter(age__gte=30).count() == 2

    def test_count_with_combined_criteria(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(Member)
        assert repo.query.filter(last_name="Wonder", age__gte=35).count() == 1

    def test_all_with_total_false_returns_items_without_full_count(self, test_domain):
        self._seed(test_domain)
        repo = test_domain.repository_for(Member)

        full = repo.query.filter(last_name="Wonder").all()
        lite = repo.query.filter(last_name="Wonder").all(with_total=False)

        assert {m.first_name for m in lite.items} == {m.first_name for m in full.items}
        assert len(lite.items) == 2
        # The SQL adapter skips its ``COUNT`` query, so ``total`` counts only the page.
        assert lite.total == len(lite.items)

    @pytest.mark.requires(DatabaseCapabilities.ORDERING)
    def test_total_of_a_page_without_the_full_count(self, test_domain):
        self._seed(test_domain)
        page = (
            test_domain.repository_for(Member)
            .query.filter(last_name="Wonder")
            .order_by("first_name")
            .limit(1)
        )
        provider = test_domain.config["databases"]["default"]["provider"]

        lite = page.all(with_total=False)

        assert [m.first_name for m in lite.items] == ["Alice"]
        assert page.all().total == 2
        # Elasticsearch returns the number of matches with every response.
        assert lite.total == (2 if provider == "elasticsearch" else 1)

    def test_count_ignores_an_only_selection(self, test_domain):
        self._seed(test_domain)
        query = test_domain.repository_for(Member).query.limit(1)
        assert query.only("first_name").count() == 3


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.ORDERING,
)
class TestQuerySetDeleteLimit:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Member)
        test_domain.init(traverse=False)

    @pytest.fixture
    def query(self, test_domain, db):
        """Take ``db`` so that SQL adapters create tables and indexes before the inserts."""
        repo = test_domain.repository_for(Member)
        for name in ("Alice", "Bob", "Carol"):
            repo.add(Member(first_name=name, last_name="Wonder", age=30))
        return repo.query

    def test_delete_stops_at_the_limit(self, query):
        assert query.order_by("first_name").limit(2).delete() == 2
        assert [m.first_name for m in query.all().items] == ["Carol"]

    def test_limit_none_deletes_every_match(self, query):
        assert query.limit(2).limit(None).delete() == 3
        assert query.count() == 0


class Article(Aggregate):
    title: str = field(max_length=50)
    status: str = field(max_length=20, default="draft")
    body: str | None = field(max_length=5000, default=None)
    views: int = 0


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.ORDERING,
)
class TestOnlyProjection:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Article)
        test_domain.init(traverse=False)

    @pytest.fixture
    def seeded_repo(self, test_domain, db):
        """Take ``db`` so that SQL adapters create tables and indexes before the inserts."""
        repo = test_domain.repository_for(Article)
        repo.add(Article(title="Alpha", status="published", body="a" * 200, views=10))
        repo.add(Article(title="Beta", status="draft", body="b" * 200, views=5))
        return repo

    def test_only_selects_requested_fields(self, seeded_repo):
        records = (
            seeded_repo.query.order_by("title").only("status", "views").all().items
        )

        assert len(records) == 2
        assert all(isinstance(record, Record) for record in records)
        assert records[0].status == "published"
        assert records[0].views == 10

    def test_identifier_included_without_request(self, seeded_repo):
        record = seeded_repo.query.only("status").all().first

        assert record.id is not None

    def test_non_selected_field_absent(self, seeded_repo):
        record = seeded_repo.query.only("status").all().first

        assert "body" not in record
        with pytest.raises(AttributeError):
            _ = record.body

    def test_filter_combines_with_only(self, seeded_repo):
        records = seeded_repo.query.filter(status="published").only("title").all().items

        assert len(records) == 1
        assert records[0].title == "Alpha"
