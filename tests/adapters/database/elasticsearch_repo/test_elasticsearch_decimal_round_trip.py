"""A ``Decimal`` keeps every digit on Elasticsearch, and equal values match in a filter."""

from collections import Counter
from decimal import Decimal

import pytest
from elasticsearch.dsl import Double, Keyword, Text
from elasticsearch.helpers import scan

from protean import Aggregate, DatabaseModel, Entity, Projection, ValueObject
from protean.exceptions import DatabaseError, IncorrectUsageError, ObjectNotFoundError
from protean.fields import FieldSpec, field
from protean.fields.association import _Reference
from protean.utils.query import Q
from tests.shared import provider_adapter

pytestmark = pytest.mark.elasticsearch

LONG = Decimal("1234567890123456789012345678901234567.891")
LONG_NEIGHBOUR = Decimal("1234567890123456789012345678901234567.892")
TIER_ID = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
OTHER_TIER_ID = "3f2504e0-4f89-41d3-9a0c-0305e82c3302"


class LedgerDiscount(ValueObject):
    rate: Decimal


class LedgerInvoice(Aggregate):
    customer: str | None = field(max_length=50, default=None)
    amount: Decimal | None = None
    charges: list[Decimal] = field(default_factory=list)
    refunds: set[Decimal] = field(default_factory=set)
    taxes: dict[str, Decimal] = field(default_factory=dict)
    credits: list[Decimal] = field(default_factory=list)
    vat: Decimal | None = field(choices=[Decimal("1.50"), Decimal(20)], default=None)
    discount: LedgerDiscount | None = None


class LedgerInvoiceModel(
    DatabaseModel, part_of=LedgerInvoice, database_type="elasticsearch"
):
    credits = "credit_list"


class LedgerRate(Aggregate):
    value = FieldSpec(Decimal, identifier=True)
    label: str | None = field(max_length=50, default=None)
    tiers: list["LedgerTier"] = field(via="ledger_rate_value", default_factory=list)


class LedgerTier(Entity, part_of=LedgerRate):
    floor: Decimal


class LedgerQuote(Aggregate):
    customer: str | None = field(max_length=50, default=None)
    rate = _Reference(LedgerRate)


class LedgerBalance(Projection):
    account_number: str = field(identifier=True, max_length=50)
    amount: Decimal


class LedgerCounter(Projection):
    number: int = field(identifier=True)
    amount: Decimal


class LedgerRanking(Projection, order_by=("-amount",)):
    account_number: str = field(identifier=True, max_length=50)
    amount: Decimal


class LedgerPrice(Aggregate):
    amount: Decimal
    history: list[Decimal] = field(default_factory=list)


class LedgerPriceModel(DatabaseModel, part_of=LedgerPrice, schema_name="ledger_prices"):
    amount = Double()
    history = Keyword()


class LedgerGauge(Aggregate):
    readings: list[Decimal] = field(default_factory=list)
    offsets: list[Decimal] = field(default_factory=list)


class LedgerGaugeModel(DatabaseModel, part_of=LedgerGauge, schema_name="ledger_gauges"):
    readings = Text(fields={"keyword": Keyword()})
    offsets = Text()


@pytest.fixture
def domain(test_domain):
    test_domain.register(LedgerDiscount)
    test_domain.register(LedgerInvoice)
    test_domain.register(LedgerInvoiceModel)
    test_domain.register(LedgerRate)
    test_domain.register(LedgerTier)
    test_domain.register(LedgerQuote)
    test_domain.register(LedgerBalance)
    test_domain.register(LedgerCounter)
    test_domain.register(LedgerRanking)
    test_domain.register(LedgerPrice)
    test_domain.register(LedgerPriceModel)
    test_domain.register(LedgerGauge)
    test_domain.register(LedgerGaugeModel)
    test_domain.init(traverse=False)

    adapter = provider_adapter(test_domain)
    adapter.create_schema()
    try:
        yield test_domain
    finally:
        adapter.drop_schema()


@pytest.fixture
def repo(domain):
    return domain.repository_for(LedgerInvoice)


@pytest.fixture
def client(domain):
    return domain.databases["default"].get_connection()


def _index(repository) -> str:
    return repository._dao.database_model_cls._index._name


def _source(client, repository, identifier) -> dict:
    return client.get(index=_index(repository), id=str(identifier))["_source"]


def _customers(repo, *args, **criteria) -> list[str]:
    results = repo.query.filter(*args, **criteria).all()
    return sorted(invoice.customer for invoice in results)


class TestEveryDigitIsKept:
    def test_a_long_value_loads_equal(self, repo):
        invoice = LedgerInvoice(
            amount=LONG,
            charges=[LONG, LONG_NEIGHBOUR],
            refunds={LONG, LONG_NEIGHBOUR},
            taxes={"state": LONG, "city": LONG_NEIGHBOUR},
            credits=[LONG],
            discount=LedgerDiscount(rate=LONG),
        )
        repo.add(invoice)

        loaded = repo.get(invoice.id)
        assert loaded.amount == LONG
        assert loaded.charges == [LONG, LONG_NEIGHBOUR]
        assert loaded.refunds == {LONG, LONG_NEIGHBOUR}
        assert loaded.taxes == {"state": LONG, "city": LONG_NEIGHBOUR}
        assert loaded.credits == [LONG]
        assert loaded.discount.rate == LONG

    def test_update_all_stores_a_long_value(self, repo):
        invoice = LedgerInvoice(amount=Decimal(1), charges=[Decimal(1)])
        repo.add(invoice)

        updated = repo._dao.update_all(
            Q(id=invoice.id), {"amount": LONG, "charges": [LONG]}
        )

        assert updated == 1
        loaded = repo.get(invoice.id)
        assert loaded.amount == LONG
        assert loaded.charges == [LONG]

    @pytest.mark.parametrize(
        "value",
        [Decimal("NaN"), Decimal("Infinity"), float("nan"), Decimal("1E+40000")],
    )
    def test_update_all_refuses_a_value_no_entity_loads(self, repo, value):
        invoice = LedgerInvoice(amount=Decimal("1.5"))
        repo.add(invoice)

        with pytest.raises(DatabaseError):
            repo._dao.update_all(Q(id=invoice.id), {"amount": value})

        assert repo.get(invoice.id).amount == Decimal("1.5")
        assert [found.id for found in repo.query.all().items] == [invoice.id]

    def test_a_save_refuses_a_huge_exponent(self, repo):
        with pytest.raises(DatabaseError, match="cannot hold a Decimal"):
            repo.add(LedgerInvoice(amount=Decimal("1E+500000000")))

        assert repo.query.all().total == 0


class TestStoredText:
    @pytest.mark.parametrize(
        ("value", "text"),
        [
            ("1.10", "1.1"),
            ("2.0", "2"),
            ("-3.10", "-3.1"),
            ("1E+25", "10000000000000000000000000"),
            ("-0", "0"),
        ],
    )
    def test_equal_values_have_one_text(self, repo, client, value, text):
        number = Decimal(value)
        invoice = LedgerInvoice(
            amount=number,
            charges=[number],
            refunds={number},
            taxes={"state": number},
            discount=LedgerDiscount(rate=number),
        )
        repo.add(invoice)

        source = _source(client, repo, invoice.id)
        assert source["amount"] == text
        assert source["charges"] == [text]
        assert source["refunds"] == [text]
        assert source["taxes"] == {"state": text}
        assert source["discount_rate"] == text

    def test_a_loaded_value_has_no_trailing_zeros(self, repo):
        invoice = LedgerInvoice(amount=Decimal("2.0"))
        repo.add(invoice)

        assert str(repo.get(invoice.id).amount) == "2"

    def test_a_choice_loads_as_the_declared_choice(self, repo):
        invoice = LedgerInvoice(vat=Decimal("1.50"))
        repo.add(invoice)

        assert str(repo.get(invoice.id).vat) == "1.50"
        assert repo.query.filter(vat=Decimal("1.5")).all().total == 1

    def test_only_returns_decimals(self, repo):
        invoice = LedgerInvoice(
            amount=Decimal("1.10"), charges=[Decimal("2.0")], taxes={"a": Decimal(3)}
        )
        repo.add(invoice)

        record = repo.query.only("amount", "charges", "taxes").all().first
        assert repr(record.amount) == "Decimal('1.1')"
        assert repr(record.charges) == "[Decimal('2')]"
        assert repr(record.taxes) == "{'a': Decimal('3')}"


@pytest.fixture
def signed_invoices(repo):
    for customer, value in [
        ("plus", "1.10"),
        ("minus", "-3.10"),
        ("opposite", "3.1"),
    ]:
        number = Decimal(value)
        repo.add(
            LedgerInvoice(
                customer=customer, amount=number, charges=[number], refunds={number}
            )
        )
    return repo


class TestFilters:
    @pytest.mark.parametrize("number", [Decimal("-3.1"), Decimal("-3.10"), -3.1])
    def test_a_negative_value_matches_its_own_row(self, signed_invoices, number):
        repo = signed_invoices

        assert _customers(repo, amount=number) == ["minus"]
        assert _customers(repo, amount__in=[number]) == ["minus"]
        assert _customers(repo, amount__in=(number, 7)) == ["minus"]
        assert _customers(repo, charges__any=(number, 7)) == ["minus"]
        assert _customers(repo, charges__any=[number]) == ["minus"]
        assert _customers(repo, charges__overlap=[number]) == ["minus"]
        assert _customers(repo, charges__contains=[number]) == ["minus"]
        assert _customers(repo, refunds__any=number) == ["minus"]

    def test_a_positive_value_matches_its_own_row(self, signed_invoices):
        repo = signed_invoices

        assert _customers(repo, amount=Decimal("1.1")) == ["plus"]
        assert _customers(repo, amount__in=[Decimal("1.1")]) == ["plus"]
        assert _customers(repo, charges__any=[Decimal("1.1")]) == ["plus"]
        assert _customers(repo, charges__any=[Decimal("3.10")]) == ["opposite"]

    def test_a_negated_list_filter_returns_the_other_rows(self, signed_invoices):
        assert _customers(signed_invoices, ~Q(charges__any=[Decimal("-3.1")])) == [
            "opposite",
            "plus",
        ]

    def test_isnull_finds_the_rows_with_no_value(self, signed_invoices):
        repo = signed_invoices
        repo.add(LedgerInvoice(customer="none"))

        assert _customers(repo, amount__isnull=True) == ["none"]
        assert _customers(repo, amount__isnull=False) == ["minus", "opposite", "plus"]

    def test_contains_needs_every_item(self, repo):
        repo.add(LedgerInvoice(customer="both", charges=[Decimal("-1.50"), Decimal(2)]))
        repo.add(LedgerInvoice(customer="one", charges=[Decimal("-1.50")]))

        assert _customers(repo, charges__contains=[Decimal("-1.5"), 2]) == ["both"]

    def test_neighbouring_long_values_do_not_match(self, repo):
        repo.add(LedgerInvoice(customer="long", amount=LONG, charges=[LONG]))

        assert _customers(repo, amount=LONG) == ["long"]
        assert _customers(repo, charges__any=[LONG]) == ["long"]
        assert _customers(repo, amount=LONG_NEIGHBOUR) == []
        assert _customers(repo, charges__any=[LONG_NEIGHBOUR]) == []

    @pytest.mark.parametrize("sign", ["", "-"])
    def test_a_part_of_an_item_over_256_characters_does_not_match(self, repo, sign):
        """The analyzer splits such an item after 255 characters."""
        repo.add(
            LedgerInvoice(customer="long", charges=[Decimal(f"{sign}{'9' * 255}42")])
        )
        repo.add(LedgerInvoice(customer="short", charges=[Decimal(42)]))

        assert _customers(repo, charges__any=[Decimal(42)]) == ["short"]
        assert _customers(repo, charges__contains=[Decimal(42)]) == ["short"]
        assert _customers(repo, charges__any=[Decimal("9" * 255)]) == []

    def test_an_item_over_256_characters_is_not_found(self, repo):
        long_item = Decimal("9" * 300)
        repo.add(LedgerInvoice(customer="long", charges=[long_item]))

        assert _customers(repo, charges__any=[long_item]) == []
        assert _customers(repo, charges__overlap=[long_item]) == []
        assert _customers(repo, charges__contains=[long_item]) == []

    def test_a_four_digit_item_maps_to_text(self, repo, client):
        """Elasticsearch must not take a number such as 2024 for a date."""
        repo.add(LedgerInvoice(customer="year", charges=[Decimal(2024)]))
        repo.add(LedgerInvoice(customer="next", charges=[Decimal("-7.5")]))

        assert _customers(repo, charges__any=[Decimal("2024.0")]) == ["year"]
        mapping = client.indices.get_mapping(index=_index(repo))[_index(repo)]
        assert mapping["mappings"]["properties"]["charges"]["type"] == "text"


class TestNumberOrder:
    @pytest.mark.parametrize("lookup", ["gt", "gte", "lt", "lte"])
    def test_a_range_filter_raises(self, signed_invoices, lookup):
        results = signed_invoices.query.filter(**{f"amount__{lookup}": Decimal(1)})

        with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
            results.all()

    @pytest.mark.parametrize("key", ["amount", "-amount", "discount__rate"])
    def test_a_sort_raises(self, signed_invoices, key):
        with pytest.raises(IncorrectUsageError, match="as text"):
            signed_invoices.query.order_by(key).all()

    def test_delete_top_raises_and_deletes_no_row(self, signed_invoices):
        with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
            signed_invoices._dao.delete_top(Q(), limit=1, order_by="amount")

        assert _customers(signed_invoices) == ["minus", "opposite", "plus"]

    def test_a_projection_ordered_by_a_decimal_raises_on_a_read_and_a_first_save(
        self, domain
    ):
        """The first save looks for a record with the same identifier."""
        rankings = domain.repository_for(LedgerRanking)

        with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
            rankings.add(LedgerRanking(account_number="A-1", amount=Decimal(1)))
        with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
            rankings.query.all()
        with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
            rankings.get("A-1")

    def test_a_projection_ordered_by_a_decimal_takes_another_sort_and_a_count(
        self, domain
    ):
        rankings = domain.repository_for(LedgerRanking)

        assert rankings.query.order_by("account_number").all().items == []
        assert rankings.query.count() == 0


@pytest.fixture
def old_document(repo, client):
    """Write a document with JSON numbers, and return its identifier."""
    invoice = LedgerInvoice(customer="old")
    client.index(
        index=_index(repo),
        id=invoice.id,
        document={
            "id": invoice.id,
            "customer": "old",
            "amount": 2.0,
            "charges": [-3.1, 2.0],
            "refunds": [2.0],
            "credit_list": [],
            "taxes": {"state": 1.1},
            "discount_rate": 1.5,
            "entity_version": 0,
        },
        refresh=True,
    )
    return invoice.id


def _save_again(
    repository,
    identifier: str = "id",
    page_size: int = 1000,
    field_name: str = "amount",
) -> None:
    """Run the steps of the 0.19 migration guide."""
    last_id = ""
    while True:
        page = (
            repository.query.filter(**{f"{identifier}__gt": last_id})
            .order_by(identifier)
            .limit(page_size)
            .all()
        ).items
        if not page:
            break
        for invoice in page:
            setattr(invoice, field_name, getattr(invoice, field_name))
            repository.add(invoice)
        last_id = getattr(page[-1], identifier)


class TestAnIndexWithJsonNumbers:
    def test_a_document_with_numbers_loads(self, repo, old_document):
        loaded = repo.get(old_document)

        assert loaded.amount == Decimal(2)
        assert loaded.charges == [Decimal("-3.1"), Decimal(2)]
        assert loaded.refunds == {Decimal(2)}
        assert loaded.taxes == {"state": Decimal("1.1")}
        assert loaded.discount.rate == Decimal("1.5")

    def test_exact_finds_a_document_saved_again(self, repo, client, old_document):
        assert _customers(repo, amount=Decimal(2)) == []

        _save_again(repo)

        assert _customers(repo, amount=Decimal(2)) == ["old"]
        source = _source(client, repo, old_document)
        assert source["amount"] == "2"
        assert source["charges"] == ["-3.1", "2"]
        assert source["taxes"] == {"state": "1.1"}
        assert source["discount_rate"] == "1.5"

    def test_a_projection_with_another_identifier_name_is_saved_again(
        self, domain, client
    ):
        balances = domain.repository_for(LedgerBalance)
        for number in ("A-1", "A-2"):
            client.index(
                index=_index(balances),
                id=number,
                document={"account_number": number, "amount": 2.0},
                refresh=True,
            )
        assert balances.query.filter(amount=Decimal(2)).all().total == 0

        _save_again(balances, "account_number")

        found = balances.query.filter(amount=Decimal(2)).all().items
        assert sorted(balance.account_number for balance in found) == ["A-1", "A-2"]

    def test_every_integer_identifier_is_saved_again(self, domain, client):
        """The index orders integers as text, so ``10`` comes before ``9``."""
        counters = domain.repository_for(LedgerCounter)
        numbers = [-6, -5, 0, 9, 10, 100]
        for number in numbers:
            client.index(
                index=_index(counters),
                id=str(number),
                document={"number": number, "amount": 2.0},
                refresh=True,
            )

        _save_again(counters, "number", page_size=1)

        found = counters.query.filter(amount=Decimal(2)).all().items
        assert sorted(counter.number for counter in found) == numbers

    def test_a_list_first_mapped_as_float_matches_old_and_new_items(
        self, repo, client, old_document
    ):
        repo.add(LedgerInvoice(customer="new", charges=[Decimal("-3.10")]))
        repo.add(LedgerInvoice(customer="opposite", charges=[Decimal("3.10")]))

        mapping = client.indices.get_mapping(index=_index(repo))[_index(repo)]
        assert mapping["mappings"]["properties"]["charges"] == {"type": "float"}
        assert _customers(repo, charges__any=[Decimal("-3.1")]) == ["new", "old"]
        assert _customers(repo, charges__contains=[Decimal("-3.1"), 2]) == ["old"]


def _write_old_rate(client, rates, old_id: str, number: float, **values) -> None:
    client.index(
        index=_index(rates),
        id=old_id,
        document={"value": number, "entity_version": 3, **values},
        refresh=True,
    )


def _write_old_tier(client, tiers, tier_id: str, number: float) -> None:
    client.index(
        index=_index(tiers),
        id=tier_id,
        document={"id": tier_id, "floor": 10.0, "ledger_rate_value": number},
        refresh=True,
    )


def _stored_text(value: Decimal) -> str:
    text = f"{value:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text if value else "0"


def _check_for_equal_identifiers(client, rates) -> None:
    """Run the first step of the 0.19 migration guide for a ``Decimal`` identifier."""
    counts = Counter(
        Decimal(document["_id"]) for document in scan(client, index=_index(rates))
    )
    repeated = [value for value, count in counts.items() if count > 1]
    if repeated:
        raise ValueError(f"Merge these identifiers first: {repeated}")


def _link_children_to_new_text(client, rates, tiers) -> None:
    """Run the guide's step for an aggregate with child entities."""
    new_links = {
        document["_source"]["value"]: _stored_text(Decimal(document["_id"]))
        for document in scan(client, index=_index(rates))
    }
    for child in scan(client, index=_index(tiers)):
        link = child["_source"]["ledger_rate_value"]
        if link in new_links:
            client.update(
                index=_index(tiers),
                id=child["_id"],
                doc={"ledger_rate_value": new_links[link]},
                refresh=True,
            )


def _move_to_new_text(client, rates) -> None:
    """Run the guide's step that writes each old document under its new id."""
    for document in scan(client, index=_index(rates)):
        source = document["_source"]
        if isinstance(source["value"], str):
            continue
        rate = LedgerRate(value=Decimal(document["_id"]), label=source.get("label"))
        client.delete(index=_index(rates), id=document["_id"], refresh=True)
        rates.add(rate)


class TestADecimalIdentifier:
    @pytest.fixture
    def rates(self, domain):
        return domain.repository_for(LedgerRate)

    def test_equal_identifiers_name_one_aggregate(self, rates):
        rates.add(LedgerRate(value=Decimal("1.10"), label="low"))

        loaded = rates.get(Decimal("1.1"))
        assert repr(loaded.value) == "Decimal('1.1')"
        assert rates.get(Decimal("1.10")).label == "low"

        loaded.label = "changed"
        rates.add(loaded)
        assert rates.get(Decimal("1.10")).label == "changed"

        record = rates.query.only("value").all().first
        assert repr(record.value) == "Decimal('1.1')"

    def test_a_removed_aggregate_is_gone(self, rates):
        rates.add(LedgerRate(value=Decimal("1.10")))
        assert rates.get(Decimal("1.1")).value == Decimal("1.1")

        rates._dao.delete(rates.get(Decimal("1.10")))

        with pytest.raises(ObjectNotFoundError):
            rates.get(Decimal("1.1"))

    def test_children_load_through_the_link(self, rates):
        rate = LedgerRate(value=Decimal("-2.50"))
        rate.tiers.append(LedgerTier(floor=Decimal("10.0")))
        rates.add(rate)

        tiers = rates.get(Decimal("-2.5")).tiers
        assert [tier.floor for tier in tiers] == [Decimal(10)]

    def test_a_child_with_a_number_is_saved_again(self, rates, client):
        rate = LedgerRate(value=Decimal("2.5"))
        rate.tiers.append(LedgerTier(floor=Decimal(10)))
        rates.add(rate)
        tiers = rates._domain.repository_for(LedgerTier)
        (tier_id,) = [tier.id for tier in rate.tiers]
        client.update(
            index=_index(tiers),
            id=tier_id,
            doc={"floor": 10.0, "ledger_rate_value": 2.5},
            refresh=True,
        )

        loaded = rates.get(Decimal("2.5"))
        for tier in loaded.tiers:
            tier.floor = tier.floor
        rates.add(loaded)

        source = _source(client, tiers, tier_id)
        assert source["floor"] == "10"
        assert source["ledger_rate_value"] == "2.5"

    def test_a_link_with_a_number_is_saved_again(self, domain, client):
        quotes = domain.repository_for(LedgerQuote)
        client.index(
            index=_index(quotes),
            id=TIER_ID,
            document={
                "id": TIER_ID,
                "customer": "old",
                "rate_value": 2.0,
                "entity_version": 0,
            },
            refresh=True,
        )
        assert _customers(quotes, rate_value=Decimal(2)) == []

        _save_again(quotes, field_name="customer")

        assert _customers(quotes, rate_value=Decimal(2)) == ["old"]

    @pytest.mark.parametrize(
        ("old_id", "number", "text"),
        [
            ("1.10", 1.1, "1.1"),
            ("2", 2.0, "2"),
            ("2.0", 2.0, "2"),
            ("1E+25", 1e25, "10000000000000000000000000"),
            ("0.00", 0.0, "0"),
        ],
    )
    def test_old_documents_move_to_the_new_text(
        self, rates, client, old_id, number, text
    ):
        tiers = rates._domain.repository_for(LedgerTier)
        _write_old_rate(client, rates, old_id, number, label="old")
        # An earlier version stored no key for an empty label.
        _write_old_rate(client, rates, "8.50", 8.5)
        _write_old_tier(client, tiers, TIER_ID, number)
        _write_old_tier(client, tiers, OTHER_TIER_ID, 8.5)
        rates.add(LedgerRate(value=Decimal("7.5"), label="new"))

        _check_for_equal_identifiers(client, rates)
        _link_children_to_new_text(client, rates, tiers)
        _move_to_new_text(client, rates)
        for rate in rates.query.all().items:
            for tier in rate.tiers:
                tier.floor = tier.floor
            rates.add(rate)

        found = {rate.value: rate.label for rate in rates.query.all().items}
        assert found == {
            Decimal(old_id): "old",
            Decimal("8.5"): None,
            Decimal("7.5"): "new",
        }
        moved = rates.get(Decimal(old_id))
        assert [str(tier.id) for tier in moved.tiers] == [TIER_ID]
        other = rates.get(Decimal("8.5"))
        assert [str(tier.id) for tier in other.tiers] == [OTHER_TIER_ID]
        assert _source(client, rates, text)["value"] == text
        tier_source = _source(client, tiers, TIER_ID)
        assert tier_source["ledger_rate_value"] == text
        assert tier_source["floor"] == "10"

    def test_equal_old_identifiers_stop_the_move(self, rates, client):
        _write_old_rate(client, rates, "1.10", 1.1, label="first")
        _write_old_rate(client, rates, "1.1", 1.1, label="second")

        with pytest.raises(ValueError, match="Merge these identifiers first"):
            _check_for_equal_identifiers(client, rates)

    def test_an_old_whole_number_identifier_is_not_found(self, rates, client):
        client.index(
            index=_index(rates),
            id="2",
            document={"value": 2.0, "label": "old", "entity_version": 0},
            refresh=True,
        )

        with pytest.raises(ObjectNotFoundError):
            rates.get(Decimal(2))


class TestACustomModel:
    def test_a_field_mapped_to_double_compares_as_a_number(self, domain):
        prices = domain.repository_for(LedgerPrice)
        for value in ("9.50", "10.25"):
            prices.add(LedgerPrice(amount=Decimal(value), history=[Decimal(value)]))

        above = prices.query.filter(amount__gt=Decimal("9.5")).all().items
        assert [price.amount for price in above] == [Decimal("10.25")]
        equal = prices.query.filter(amount=Decimal("9.5")).all().items
        assert [price.amount for price in equal] == [Decimal("9.5")]
        listed = prices.query.filter(history__any=[Decimal("9.5")]).all().items
        assert [price.history for price in listed] == [[Decimal("9.5")]]

    def test_a_field_mapped_to_double_sorts_as_a_number(self, domain):
        prices = domain.repository_for(LedgerPrice)
        for value in ("10", "100", "9.5"):
            prices.add(LedgerPrice(amount=Decimal(value)))

        def amounts(key: str) -> list[Decimal]:
            return [price.amount for price in prices.query.order_by(key).all().items]

        assert amounts("amount") == [Decimal("9.5"), Decimal(10), Decimal(100)]
        assert amounts("-amount") == [Decimal(100), Decimal(10), Decimal("9.5")]

        assert prices._dao.delete_top(Q(), limit=1, order_by="amount") == 1
        assert amounts("amount") == [Decimal(10), Decimal(100)]

    def test_a_list_mapped_to_keyword_finds_an_item_over_256_characters(self, domain):
        prices = domain.repository_for(LedgerPrice)
        long_item = Decimal("9" * 300)
        prices.add(LedgerPrice(amount=Decimal(1), history=[long_item]))
        prices.add(LedgerPrice(amount=Decimal(2), history=[Decimal(9)]))

        for lookup in ("any", "overlap", "contains"):
            found = prices.query.filter(**{f"history__{lookup}": [long_item]}).all()
            assert [price.amount for price in found.items] == [Decimal(1)]

    @pytest.mark.parametrize("lookup", ["any", "overlap", "contains"])
    def test_a_list_mapped_to_text_keeps_the_sign(self, domain, lookup):
        gauges = domain.repository_for(LedgerGauge)
        item = Decimal("-3.10")
        gauges.add(LedgerGauge(readings=[item], offsets=[item]))

        def count(name: str, value: str) -> int:
            criteria = {f"{name}__{lookup}": [Decimal(value)]}
            return gauges.query.filter(**criteria).all().total

        assert count("readings", "-3.1") == 1
        assert count("readings", "3.1") == 0
        # A text field with no ``keyword`` sub-field holds no exact value.
        assert count("offsets", "-3.1") == 0
        assert count("offsets", "3.1") == 0
