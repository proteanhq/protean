"""The text Elasticsearch stores and compares for a ``Decimal``, tested with no server."""

import _pydecimal
import re
from collections.abc import Iterator
from decimal import Decimal
from typing import Any, NewType

import pytest
from elasticsearch.dsl import (
    Byte,
    Double,
    Field,
    Float,
    HalfFloat,
    Integer,
    Keyword,
    Long,
    ScaledFloat,
    SearchAsYouType,
    Short,
    Text,
)
from pydantic import BaseModel

from protean import Aggregate, DatabaseModel, Domain, Entity, ValueObject
from protean.adapters.database import elasticsearch as elasticsearch_adapter
from protean.adapters.database.elasticsearch import (
    ElasticsearchDAO,
    ElasticsearchModel,
    ESDatabase,
    _es_stored_field_value,
    _es_stored_value,
    _loaded_decimal,
    _loaded_value,
    _sort_key,
)
from protean.exceptions import DatabaseError, IncorrectUsageError, ValidationError
from protean.fields import Custom, List, computed, field
from protean.fields import Decimal as DecimalField
from protean.utils.query import F, Q
from protean.utils.reflection import attributes

pytestmark = pytest.mark.no_test_domain

FORTY_DIGITS = "1234567890123456789012345678901234567890"


def _nines(count: int) -> Decimal:
    # Built from digits, because a Python without the C ``_decimal`` module limits
    # the length of the text a ``Decimal`` reads.
    return Decimal((0, (9,) * count, 0))


class Discount(ValueObject):
    rate: Decimal
    steps: list[Decimal] = field(default_factory=list)


class Terms(ValueObject):
    discount: Discount | None = None


type Fee = Decimal
type OptionalFee = Decimal | None
Levy = NewType("Levy", Decimal)


class Instalment(Entity):
    amount: Decimal


class Deposit(BaseModel):
    amount: Decimal


class Invoice(Aggregate):
    number = DecimalField(identifier=True)
    amount: Decimal | None = None
    charges: list[Decimal] = field(default_factory=list)
    refunds: set[Decimal] = field(default_factory=set)
    credits: list[Decimal] = field(default_factory=list)
    readings: list[Decimal | None] = field(default_factory=list)
    taxes: dict[str, Decimal] = field(default_factory=dict)
    vat: Decimal | None = field(choices=[Decimal("1.50"), Decimal(20)], default=None)
    discount: Discount | None = None
    terms: Terms | None = None
    past_discounts: list[Discount] = field(default_factory=list)
    discounts_by_code: dict[str, Discount] = field(default_factory=dict)
    instalments: list[Instalment] = field(via="invoice_number", default_factory=list)
    tags: list[str] = field(default_factory=list)
    weights: list[float] = field(default_factory=list)
    adjustments = List()
    extras: dict[str, Any] | list[Any] = field(default_factory=dict)
    deposit = Custom(Deposit)
    fee = Custom(Fee)
    optional_fee = Custom(OptionalFee)
    levy = Custom(Levy)
    net = DecimalField(referenced_as="net_amount")
    copies: int = 1
    paid: bool = False

    @computed
    def total(self) -> Decimal | None:
        return self.amount


class InvoiceModel(DatabaseModel, part_of=Invoice, database_type="elasticsearch"):
    credits = "credit_list"


@pytest.fixture
def daos() -> Iterator[dict[type, ElasticsearchDAO]]:
    """Yield the DAO of each class.

    Building the provider creates the client and opens no connection.
    """
    domain = Domain(name="Elasticsearch decimal form")
    domain.register(Invoice)
    domain.register(InvoiceModel)
    domain.register(Instalment, part_of=Invoice)
    domain.register(Discount)
    domain.register(Terms)
    domain.init(traverse=False)
    config = {"provider": "elasticsearch", "database_uri": {"hosts": ["localhost"]}}
    provider = ESDatabase("default", domain, config)
    with domain.domain_context():
        yield {
            cls: provider.dao_for(cls, provider.model_for(cls, model_cls))
            for cls, model_cls in ((Invoice, InvoiceModel), (Instalment, None))
        }
    domain.close()


@pytest.fixture
def build(daos):
    """Return a function that gives the query for a set of criteria."""

    def _build(cls: type = Invoice, **criteria: Any) -> dict[str, Any]:
        return daos[cls]._build_filters(Q(**criteria)).to_dict()

    return _build


@pytest.fixture
def invoice_field(daos):
    return attributes(Invoice)


def _items_query(name: str, texts: list[str]) -> dict[str, Any]:
    return {
        "bool": {
            "should": [
                {"terms": {f"{name}.keyword": texts}},
                {
                    "bool": {
                        "filter": [{"terms": {name: texts}}],
                        "must_not": [
                            {"exists": {"field": f"{name}.keyword"}},
                            {"term": {"_ignored": f"{name}.keyword"}},
                        ],
                    }
                },
            ],
            "minimum_should_match": 1,
        }
    }


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("1.10", "1.1"),
        ("2.0", "2"),
        ("-3.10", "-3.1"),
        ("1E+25", "10000000000000000000000000"),
        ("-0", "0"),
        ("0.00", "0"),
        ("0E+5", "0"),
        ("100", "100"),
        ("1E-7", "0.0000001"),
        (FORTY_DIGITS, FORTY_DIGITS),
        (f"0.{FORTY_DIGITS}", f"0.{FORTY_DIGITS[:-1]}"),
        ("NaN", "NaN"),
        ("sNaN", "sNaN"),
        ("-Infinity", "-Infinity"),
    ],
)
def test_a_decimal_has_one_stored_text(value, text):
    assert _es_stored_value(Decimal(value)) == text


def test_a_decimal_subclass_gives_the_same_text():
    class Money(Decimal):
        def __format__(self, spec, context=None):
            return "USD " + super().__format__(spec)

    assert _es_stored_value(Money("1.10")) == "1.1"


@pytest.mark.parametrize(
    "value",
    ["1E+32765", "-1E+32764", "1E-32764", "-1E-32763", _nines(32766)],
)
def test_the_longest_text_a_keyword_field_indexes_is_stored(invoice_field, value):
    text = _es_stored_value(Decimal(value))

    assert len(text.encode()) == 32766
    assert _loaded_value(invoice_field["amount"], text) == Decimal(value)


@pytest.mark.parametrize(
    "text",
    [
        "1" + "0" * 5000,
        "-1" + "0" * 5000,
        "0." + "0" * 4999 + "1",
        "-" + "12" * 2500 + ".05",
    ],
)
def test_a_long_text_loads_without_the_c_decimal_module(monkeypatch, text):
    """The Python version of ``Decimal`` refuses to read this many digits."""
    monkeypatch.setattr(elasticsearch_adapter, "decimal", _pydecimal)

    loaded = _loaded_decimal(text)

    assert isinstance(loaded, _pydecimal.Decimal)
    assert format(loaded, "f") == text


def test_trailing_zeros_do_not_count_toward_the_length():
    one = Decimal((0, (1,) + (0,) * 40000, -40000))

    assert _es_stored_value(one) == "1"


@pytest.mark.parametrize(
    "value",
    [
        "1E+32766",
        "-1E+32765",
        "1E-32765",
        "-1E-32764",
        _nines(32767),
        "1E-32767",
        "-1E+999999999999",
    ],
)
def test_a_longer_text_is_refused(build, invoice_field, value):
    number = Decimal(value)

    with pytest.raises(DatabaseError, match="text is longer than 32766 characters"):
        _es_stored_field_value(invoice_field["amount"], number)
    with pytest.raises(DatabaseError, match="text is longer than 32766 characters"):
        build(amount=number)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("amount", Decimal("NaN")),
        ("amount", Decimal("sNaN")),
        ("amount", Decimal("-Infinity")),
        ("amount", float("nan")),
        ("charges", [Decimal(1), float("inf")]),
        ("taxes", {"state": Decimal("NaN")}),
        ("weights", [Decimal("NaN")]),
    ],
)
def test_a_value_that_is_no_finite_number_is_not_stored(invoice_field, name, value):
    with pytest.raises(DatabaseError, match="it is no finite number"):
        _es_stored_field_value(invoice_field[name], value)


@pytest.mark.parametrize(
    ("name", "value", "stored"),
    [
        ("amount", Decimal("1.10"), "1.1"),
        ("amount", None, None),
        ("charges", [Decimal("1.10"), Decimal("-0")], ["1.1", "0"]),
        ("refunds", [Decimal("2.0")], ["2"]),
        ("readings", [Decimal("2.0"), None], ["2", None]),
        ("taxes", {"state": Decimal("1E+2")}, {"state": "100"}),
        ("vat", Decimal("1.50"), "1.5"),
        ("discount_rate", Decimal("1.10"), "1.1"),
        # ``update_all()`` hands over a number as the caller wrote it.
        ("amount", 0.1, "0.1"),
        ("amount", 2, "2"),
        ("discount_rate", 2.0, "2"),
        ("charges", [2.0, 3], ["2", "3"]),
        ("taxes", {"state": 2.0}, {"state": "2"}),
        ("copies", 2, 2),
        ("weights", [2.0], [2.0]),
        # The client writes these as JSON numbers, which the fields load.
        ("copies", Decimal(2), Decimal(2)),
        ("weights", [Decimal("1.5")], [Decimal("1.5")]),
        ("paid", True, True),
    ],
)
def test_the_stored_form_of_a_field(invoice_field, name, value, stored):
    result = _es_stored_field_value(invoice_field[name], value)

    assert result == stored
    assert type(result) is type(stored)


def test_a_field_of_no_declared_decimal_stores_the_text():
    """A ``Custom`` field gives its ``as_dict`` result, which can hold a ``Decimal``."""
    value = {"net": Decimal("1.10"), "parts": [Decimal("2.0")]}

    assert _es_stored_field_value(None, value) == {"net": "1.1", "parts": ["2"]}


def test_an_untyped_list_loads_the_text(daos, invoice_field):
    invoice = Invoice(number=Decimal(1), adjustments=[Decimal("1.10")])
    document = daos[Invoice].database_model_cls.from_entity(invoice).to_dict()

    assert document["adjustments"] == ["1.1"]
    assert _loaded_value(invoice_field["adjustments"], ["1.1"]) == ["1.1"]


def test_an_untyped_dict_refuses_a_decimal(daos):
    with pytest.raises(ValidationError) as exc:
        Invoice(number=Decimal(1), extras={"fee": Decimal("1.10")})

    assert list(exc.value.messages) == ["extras"]
    assert "is of type Decimal, which is not a JSON type" in str(exc.value)


def test_a_custom_pydantic_model_stores_and_loads_the_text(daos):
    invoice = Invoice(number=Decimal(1), deposit=Deposit(amount=Decimal("1.10")))
    document = daos[Invoice].database_model_cls.from_entity(invoice).to_dict()

    assert document["deposit"] == {"amount": "1.1"}
    loaded = Invoice(number=Decimal(1), deposit=document["deposit"])
    assert loaded.deposit == Deposit(amount=Decimal("1.10"))


def test_a_nested_value_object_stores_the_text_of_str(daos):
    discount = Discount(rate=Decimal("1.10"), steps=[Decimal("1E+25")])
    model = daos[Invoice].database_model_cls
    document = model.from_entity(
        Invoice(
            number=Decimal(1),
            discount=discount,
            terms=Terms(discount=discount),
            past_discounts=[discount],
            discounts_by_code={"SPRING": discount},
        )
    ).to_dict()

    nested = {"rate": "1.10", "steps": ["1E+25"]}
    assert document["terms_discount"] == nested
    assert document["past_discounts"] == [nested]
    assert document["discounts_by_code"] == {"SPRING": nested}
    assert document["discount_rate"] == "1.1"
    assert document["discount_steps"] == ["10000000000000000000000000"]


def test_a_nested_value_object_keeps_a_huge_exponent(invoice_field):
    discount = Discount(rate=Decimal("1E+40000"))
    nested = {"rate": "1E+40000", "steps": []}

    past = _es_stored_field_value(invoice_field["past_discounts"], [discount])
    by_code = _es_stored_field_value(
        invoice_field["discounts_by_code"], {"SPRING": discount}
    )

    assert past == [nested]
    assert by_code == {"SPRING": nested}


def test_a_string_is_used_as_written(build, invoice_field):
    assert build(amount="1.50") == {"term": {"amount": "1.50"}}
    assert build(amount__in=["1.50"]) == {"terms": {"amount": ["1.50"]}}
    assert _es_stored_field_value(invoice_field["amount"], "1.50") == "1.50"


def test_a_link_to_a_decimal_identifier_stores_and_loads_the_same_way(daos):
    link = attributes(Instalment)["invoice_number"]

    assert _es_stored_field_value(link, Decimal("1.10")) == "1.1"
    assert repr(_loaded_value(link, "1.1")) == "Decimal('1.1')"


@pytest.mark.parametrize("value", [Decimal("2.0"), 2.0, 2])
@pytest.mark.parametrize("name", ["amount", "vat", "discount_rate", "number"])
def test_a_number_filters_by_the_stored_text(build, name, value):
    assert build(**{name: value}) == {"term": {name: "2"}}
    assert build(**{f"{name}__in": [value]}) == {"terms": {name: ["2"]}}
    assert build(**{f"{name}__in": (value, 3)}) == {"terms": {name: ["2", "3"]}}


def test_a_link_filters_by_the_stored_text(build):
    assert build(Instalment, invoice_number=2.0) == {"term": {"invoice_number": "2"}}


@pytest.mark.parametrize(
    ("criteria", "expected"),
    [
        ({"copies": 2}, {"term": {"copies": 2}}),
        ({"paid": True}, {"term": {"paid": True}}),
        ({"weights__any": [2.0]}, {"terms": {"weights": [2.0]}}),
        ({"tags__any": ["1.10"]}, {"terms": {"tags": ["1.10"]}}),
        (
            {"tags__contains": ["rush"]},
            {"bool": {"filter": [{"term": {"tags.keyword": "rush"}}]}},
        ),
        ({"amount__any": [Decimal("2.0")]}, {"terms": {"amount": ["2"]}}),
        (
            {"amount__isnull": True},
            {"bool": {"must_not": [{"exists": {"field": "amount"}}]}},
        ),
    ],
)
def test_other_queries_keep_their_shape(build, criteria, expected):
    assert build(**criteria) == expected


@pytest.mark.parametrize("name", ["charges", "refunds", "credit_list", "readings"])
@pytest.mark.parametrize("lookup", ["any", "overlap"])
def test_a_list_query_reads_either_mapping(build, name, lookup):
    values = [Decimal("-3.10"), 2.0]

    assert build(**{f"{name}__{lookup}": values}) == _items_query(name, ["-3.1", "2"])


def test_the_keyword_name_of_a_list_gives_the_same_query(build):
    assert build(charges__any=(2.0, 3)) == _items_query("charges", ["2", "3"])
    assert build(**{"charges.keyword__any": [2.0]}) == _items_query("charges", ["2"])


class Meter(Aggregate):
    readings: list[Decimal] = field(default_factory=list)


KEYWORD_ONLY = {"terms": {"readings.keyword": ["-3.1"]}}
EITHER_MAPPING = _items_query("readings", ["-3.1"])


@pytest.mark.parametrize("base", [DatabaseModel, ElasticsearchModel])
@pytest.mark.parametrize(
    ("mapped", "items"),
    [
        (Text(), KEYWORD_ONLY),
        (Text(fields={"keyword": Keyword()}), KEYWORD_ONLY),
        (SearchAsYouType(), KEYWORD_ONLY),
        (Keyword(), EITHER_MAPPING),
        (Double(), EITHER_MAPPING),
    ],
)
def test_a_list_query_never_reads_a_custom_text_field_itself(base, mapped, items):
    """The analyzer of a text field indexes ``-3.1`` as ``3.1``."""

    class MeterModel(base, part_of=Meter, schema_name="meters"):
        readings = mapped

    domain = Domain(name="Elasticsearch custom decimal list")
    domain.register(Meter)
    domain.register(MeterModel)
    domain.init(traverse=False)
    config = {"provider": "elasticsearch", "database_uri": {"hosts": ["localhost"]}}
    provider = ESDatabase("default", domain, config)
    try:
        with domain.domain_context():
            dao = provider.dao_for(Meter, provider.model_for(Meter, MeterModel))
            values = [Decimal("-3.10")]

            assert dao._build_filters(Q(readings__any=values)).to_dict() == items
            assert dao._build_filters(Q(readings__overlap=values)).to_dict() == items
            assert dao._build_filters(Q(readings__contains=values)).to_dict() == {
                "bool": {"filter": [items]}
            }
    finally:
        domain.close()


def test_a_list_in_a_value_object_reads_either_mapping(build):
    assert build(discount_steps__any=[Decimal("1.10")]) == _items_query(
        "discount_steps", ["1.1"]
    )


def test_a_scalar_target_matches_one_item(build):
    assert build(charges__any=Decimal("1.10")) == _items_query("charges", ["1.1"])


def test_contains_asks_for_each_item(build):
    assert build(charges__contains=[Decimal("1.10"), 2]) == {
        "bool": {
            "filter": [_items_query("charges", ["1.1"]), _items_query("charges", ["2"])]
        }
    }


def test_contains_refuses_a_scalar(build):
    with pytest.raises(IncorrectUsageError, match="`charges` takes a list"):
        build(charges__contains=Decimal("1.10"))


@pytest.mark.parametrize(
    ("name", "stored", "loaded"),
    [
        ("amount", "1.1", "Decimal('1.1')"),
        ("amount", 2.0, "Decimal('2.0')"),
        ("amount", 2, "Decimal('2')"),
        ("amount", None, "None"),
        ("amount", True, "True"),
        ("amount", "unknown", "'unknown'"),
        ("vat", "1.5", "Decimal('1.5')"),
        ("discount_rate", 1.1, "Decimal('1.1')"),
        ("charges", ["1.1", 2.5, None], "[Decimal('1.1'), Decimal('2.5'), None]"),
        ("refunds", ["1.1"], "[Decimal('1.1')]"),
        ("taxes", {"state": "1.1"}, "{'state': Decimal('1.1')}"),
        ("tags", ["1.1"], "['1.1']"),
        ("copies", 2, "2"),
    ],
)
def test_the_loaded_form_of_a_field(invoice_field, name, stored, loaded):
    assert repr(_loaded_value(invoice_field[name], stored)) == loaded


RANGE_LOOKUPS = ["gt", "gte", "lt", "lte"]

# The class, the stored name and the name a caller uses for each field that
# holds one ``Decimal``.
SINGLE_DECIMALS = [
    (Invoice, "amount", "amount"),
    (Invoice, "vat", "vat"),
    (Invoice, "discount_rate", "discount__rate"),
    (Invoice, "number", "number"),
    (Invoice, "total", "total"),
    (Invoice, "fee", "fee"),
    (Invoice, "optional_fee", "optional_fee"),
    (Invoice, "levy", "levy"),
    (Invoice, "net_amount", "net"),
    (Instalment, "invoice_number", "invoice_number"),
]


@pytest.mark.parametrize(("cls", "stored", "shown"), SINGLE_DECIMALS)
@pytest.mark.parametrize("lookup", RANGE_LOOKUPS)
def test_a_range_filter_on_a_decimal_field_raises(build, cls, stored, shown, lookup):
    with pytest.raises(IncorrectUsageError) as exc:
        build(cls, **{f"{stored}__{lookup}": Decimal("9.5")})

    message = str(exc.value)
    assert f"the `Decimal` field `{shown}` as text" in message
    assert (
        f"Map `{stored}` to a numeric type, such as `Double()`, in a custom model"
        in message
    )


@pytest.mark.parametrize(("cls", "stored", "shown"), SINGLE_DECIMALS)
@pytest.mark.parametrize("prefix", ["", "-"])
def test_a_sort_on_a_decimal_field_raises(daos, cls, stored, shown, prefix):
    with pytest.raises(IncorrectUsageError, match=f"`Decimal` field `{shown}` as text"):
        _sort_key(daos[cls].database_model_cls, f"{prefix}{stored}")


@pytest.mark.parametrize("target", [9, 9.5, "9.5", F("vat")])
def test_a_range_filter_raises_for_every_target(build, target):
    with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
        build(amount__gt=target)


@pytest.mark.parametrize(
    "criteria",
    [
        ~Q(amount__gt=Decimal(9)),
        Q(copies=1) & (Q(paid=True) | Q(amount__lte=Decimal(9))),
    ],
)
def test_a_nested_range_filter_raises(daos, criteria):
    with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
        daos[Invoice]._build_filters(criteria)


@pytest.mark.parametrize("lookup", RANGE_LOOKUPS)
def test_a_range_filter_on_another_field_is_built(build, lookup):
    assert build(**{f"copies__{lookup}": 2}) == {"range": {"copies": {lookup: 2}}}
    for name in ("charges", "refunds", "taxes"):
        assert build(**{f"{name}__{lookup}": Decimal("2.0")}) == {
            "range": {name: {lookup: "2"}}
        }


@pytest.mark.parametrize("key", ["copies", "-copies", "charges", "refunds", "-taxes"])
def test_a_sort_on_another_field_is_built(daos, key):
    assert _sort_key(daos[Invoice].database_model_cls, key) == key


class Price(Aggregate):
    amount: Decimal
    discount: Discount | None = None
    net = DecimalField(referenced_as="net_amount")


@pytest.fixture
def price_dao():
    """Return a function that gives the DAO of ``Price`` for a custom model."""
    domain = Domain(name="Elasticsearch custom decimal")
    config = {"provider": "elasticsearch", "database_uri": {"hosts": ["localhost"]}}

    def _price_dao(model_cls: type) -> ElasticsearchDAO:
        domain.register(Price)
        domain.register(Discount)
        domain.register(model_cls)
        domain.init(traverse=False)
        provider = ESDatabase("default", domain, config)
        return provider.dao_for(Price, provider.model_for(Price, model_cls))

    with domain.domain_context():
        yield _price_dao
    domain.close()


class UnsignedLong(Field):
    # The oldest supported client has no class for this type.
    name = "unsigned_long"


@pytest.mark.parametrize("base", [DatabaseModel, ElasticsearchModel])
@pytest.mark.parametrize(
    "mapped",
    [
        Byte(),
        Double(),
        Float(),
        HalfFloat(),
        Integer(),
        Long(),
        ScaledFloat(scaling_factor=100),
        Short(),
        UnsignedLong(),
    ],
    ids=lambda mapped: mapped.name,
)
def test_a_field_mapped_to_a_numeric_type_takes_a_range_and_a_sort(
    price_dao, base, mapped
):
    class PriceModel(base, part_of=Price, schema_name="prices"):
        amount = mapped

    dao = price_dao(PriceModel)

    for lookup in RANGE_LOOKUPS:
        criteria = Q(**{f"amount__{lookup}": Decimal("9.50")})
        assert dao._build_filters(criteria).to_dict() == {
            "range": {"amount": {lookup: "9.5"}}
        }
    assert _sort_key(dao.database_model_cls, "amount") == "amount"
    assert _sort_key(dao.database_model_cls, "-amount") == "-amount"


@pytest.mark.parametrize("base", [DatabaseModel, ElasticsearchModel])
@pytest.mark.parametrize("stored", ["amount", "discount_rate", "net_amount"])
def test_the_mapping_the_error_names_removes_the_error(daos, price_dao, base, stored):
    with pytest.raises(IncorrectUsageError) as exc:
        _sort_key(daos[Invoice].database_model_cls, stored)
    match = re.search(r"Map `(\w+)` to a numeric type", str(exc.value))
    assert match is not None
    named = match.group(1)

    mapped_model = type(base)(
        "MappedModel",
        (base,),
        {"__module__": __name__, named: Double()},
        part_of=Price,
        schema_name="prices",
    )

    assert _sort_key(price_dao(mapped_model).database_model_cls, stored) == stored


@pytest.mark.parametrize("base", [DatabaseModel, ElasticsearchModel])
@pytest.mark.parametrize(
    "mapped", [Keyword(), Text(), Text(fields={"keyword": Keyword()})]
)
def test_a_field_mapped_to_a_text_type_raises(price_dao, base, mapped):
    class PriceModel(base, part_of=Price, schema_name="prices"):
        amount = mapped

    dao = price_dao(PriceModel)

    with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
        dao._build_filters(Q(amount__gt=Decimal(9)))
    with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
        _sort_key(dao.database_model_cls, "amount")


def test_a_field_with_no_declared_mapping_raises(price_dao):
    class PriceModel(ElasticsearchModel, part_of=Price, schema_name="prices"):
        pass

    dao = price_dao(PriceModel)

    with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
        dao._build_filters(Q(amount__gt=Decimal(9)))
    with pytest.raises(IncorrectUsageError, match="field `amount` as text"):
        _sort_key(dao.database_model_cls, "-amount")
