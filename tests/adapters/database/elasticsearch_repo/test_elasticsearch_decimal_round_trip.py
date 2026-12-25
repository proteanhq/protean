"""A ``Decimal`` keeps every digit on Elasticsearch, and equal values match in a filter."""

from decimal import Decimal

import pytest
from elasticsearch.dsl import Double, Keyword
from elasticsearch.helpers import scan

from protean import Aggregate, DatabaseModel, Entity, Projection, ValueObject
from protean.exceptions import ObjectNotFoundError
from protean.fields import Decimal as DecimalField
from protean.fields import HasMany, List, String, field
from protean.fields import ValueObject as ValueObjectField
from protean.utils.query import Q
from tests.shared import provider_adapter

pytestmark = pytest.mark.elasticsearch

LONG = Decimal("1234567890123456789012345678901234567.891")
LONG_NEIGHBOUR = Decimal("1234567890123456789012345678901234567.892")
TIER_ID = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"


class LedgerDiscount(ValueObject):
    rate: Decimal


class LedgerInvoice(Aggregate):
    customer = String(max_length=50)
    amount: Decimal | None = None
    charges: list[Decimal] = field(default_factory=list)
    refunds: set[Decimal] = field(default_factory=set)
    taxes: dict[str, Decimal] = field(default_factory=dict)
    credits = List(content_type=Decimal, referenced_as="credit_list")
    vat = DecimalField(choices=[Decimal("1.50"), Decimal(20)])
    discount = ValueObjectField(LedgerDiscount)


class LedgerRate(Aggregate):
    value = DecimalField(identifier=True)
    label = String(max_length=50)
    tiers = HasMany("LedgerTier")


class LedgerTier(Entity):
    floor: Decimal


class LedgerBalance(Projection):
    account_number = String(identifier=True, max_length=50)
    amount: Decimal


class LedgerCounter(Projection):
    number: int = field(identifier=True)
    amount: Decimal


class LedgerPrice(Aggregate):
    amount: Decimal
    history: list[Decimal] = field(default_factory=list)


class LedgerPriceModel(DatabaseModel, part_of=LedgerPrice, schema_name="ledger_prices"):
    amount = Double()
    history = Keyword()


@pytest.fixture
def domain(test_domain):
    test_domain.register(LedgerDiscount)
    test_domain.register(LedgerInvoice)
    test_domain.register(LedgerRate)
    test_domain.register(LedgerTier, part_of=LedgerRate)
    test_domain.register(LedgerBalance)
    test_domain.register(LedgerCounter)
    test_domain.register(LedgerPrice)
    test_domain.register(LedgerPriceModel)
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
        invoice = LedgerInvoice(amount=Decimal("1.10"))
        repo.add(invoice)

        assert str(repo.get(invoice.id).amount) == "1.1"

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

    def test_a_four_digit_item_maps_to_text(self, repo, client):
        """Elasticsearch must not take a number such as 2024 for a date."""
        repo.add(LedgerInvoice(customer="year", charges=[Decimal(2024)]))
        repo.add(LedgerInvoice(customer="next", charges=[Decimal("-7.5")]))

        assert _customers(repo, charges__any=[Decimal("2024.0")]) == ["year"]
        mapping = client.indices.get_mapping(index=_index(repo))[_index(repo)]
        assert mapping["mappings"]["properties"]["charges"]["type"] == "text"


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


def _save_again(repository, identifier: str = "id", page_size: int = 1000) -> None:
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
            invoice.amount = invoice.amount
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

        rates._dao.delete(rates.get(Decimal("1.10")))

        with pytest.raises(ObjectNotFoundError):
            rates.get(Decimal("1.1"))

    def test_children_load_through_the_link(self, rates):
        rate = LedgerRate(value=Decimal("-2.50"))
        rate.add_tiers(LedgerTier(floor=Decimal("10.0")))
        rates.add(rate)

        tiers = rates.get(Decimal("-2.5")).tiers
        assert [tier.floor for tier in tiers] == [Decimal(10)]

    def test_a_child_with_a_number_is_saved_again(self, rates, client):
        rate = LedgerRate(value=Decimal("2.5"))
        rate.add_tiers(LedgerTier(floor=Decimal(10)))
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

    @pytest.mark.parametrize(
        ("old_id", "number", "text"),
        [
            ("1.10", 1.1, "1.1"),
            ("2", 2.0, "2"),
            ("2.0", 2.0, "2"),
            ("1E+25", 1e25, "10000000000000000000000000"),
        ],
    )
    def test_an_old_document_moves_to_the_new_text(
        self, rates, client, old_id, number, text
    ):
        tiers = rates._domain.repository_for(LedgerTier)
        client.index(
            index=_index(rates),
            id=old_id,
            document={"value": number, "label": "old", "entity_version": 3},
            refresh=True,
        )
        client.index(
            index=_index(tiers),
            id=TIER_ID,
            document={"id": TIER_ID, "floor": 10.0, "ledger_rate_value": number},
            refresh=True,
        )
        rates.add(LedgerRate(value=Decimal("7.5"), label="new"))

        for document in scan(client, index=_index(rates)):
            source = document["_source"]
            if isinstance(source["value"], str):
                continue
            children = list(scan(client, index=_index(tiers)))
            for child in children:
                client.delete(index=_index(tiers), id=child["_id"], refresh=True)
            # The new object loads its stored children, so they go first.
            rate = LedgerRate(value=Decimal(document["_id"]), label=source["label"])
            for child in children:
                rate.add_tiers(
                    LedgerTier(id=child["_id"], floor=child["_source"]["floor"])
                )
            client.delete(index=_index(rates), id=document["_id"], refresh=True)
            rates.add(rate)

        labels = sorted(rate.label for rate in rates.query.all().items)
        assert labels == ["new", "old"]
        moved = rates.get(Decimal(old_id))
        assert moved.label == "old"
        assert [str(tier.id) for tier in moved.tiers] == [TIER_ID]
        assert _source(client, rates, text)["value"] == text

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
