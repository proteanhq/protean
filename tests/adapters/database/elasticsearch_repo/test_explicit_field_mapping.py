from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any

import pytest
from elasticsearch.dsl import Nested, Text

from protean import Aggregate, DatabaseModel, ValueObject
from protean.fields import ValueObjectList, field
from tests.field.coupons import (
    CouponCode,
    dump_coupon,
    dump_coupon_number,
    make_coupon,
    make_coupon_from_number,
)
from tests.shared import provider_adapter


class MappedAggregate(Aggregate):
    """An aggregate with one field of each type the Elasticsearch mapping covers."""

    name: str = field(max_length=100)
    description: str | None = field(max_length=500, default=None)
    age: int | None = None
    score: float | None = None
    is_active: bool = True
    created_at: datetime = field(default_factory=datetime.now)
    birth_date: date | None = None
    tags: list[Any] = field(default_factory=list)
    metadata: dict[str, Any] | list[Any] = field(default_factory=dict)


def _get_mapping_props(test_domain, entity_cls) -> dict:
    provider = provider_adapter(test_domain, "default")
    model_cls = provider.model_for(entity_cls)
    mapping_dict = model_cls._index._mapping.to_dict()
    return mapping_dict.get("properties", {})


@pytest.mark.elasticsearch
class TestExplicitFieldMapping:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(MappedAggregate)
        test_domain.init(traverse=False)

    def test_string_fields_mapped_as_keyword(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        assert props["name"]["type"] == "keyword"
        assert props["description"]["type"] == "keyword"

    def test_integer_fields_mapped_as_integer(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        assert props["age"]["type"] == "integer"

    def test_float_fields_mapped_as_float(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        assert props["score"]["type"] == "float"

    def test_boolean_fields_mapped_as_boolean(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        assert props["is_active"]["type"] == "boolean"

    def test_datetime_fields_mapped_as_date(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        assert props["created_at"]["type"] == "date"
        assert props["birth_date"]["type"] == "date"

    def test_dict_fields_use_dynamic_mapping(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        assert "metadata" not in props

    def test_list_fields_use_dynamic_mapping(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        assert "tags" not in props

    def test_identifier_field_mapped_as_keyword(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        assert props["id"]["type"] == "keyword"

    def test_version_field_mapped_as_integer(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        assert props["entity_version"]["type"] == "integer"

    def test_version_field_not_in_mapping_as_underscore(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        # Elasticsearch reserves ``_version`` for its own document version.
        assert "_version" not in props

    def test_all_mappable_attributes_have_mappings(self, test_domain):
        props = _get_mapping_props(test_domain, MappedAggregate)

        expected_fields = {
            "id",
            "name",
            "description",
            "age",
            "score",
            "is_active",
            "created_at",
            "birth_date",
            "entity_version",
        }
        assert set(props.keys()) == expected_fields


class Address(ValueObject, part_of="AggregateWithVO"):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)


class Tag(ValueObject, part_of="AggregateWithVO"):
    label: str | None = field(max_length=50, default=None)


class AggregateWithVO(Aggregate):
    name: str = field(max_length=100)
    address: Address | None = None
    tags: list[Tag] = field(default_factory=list)


class PartialCustomModel(DatabaseModel, part_of=MappedAggregate):
    """A model that maps only ``name`` and leaves the rest to the automatic mapping."""

    name = Text(analyzer="standard")


class NestedTagsModel(DatabaseModel, part_of=AggregateWithVO):
    tags = Nested()


@pytest.mark.elasticsearch
class TestShadowAndReferenceFieldMapping:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(AggregateWithVO)
        test_domain.register(Address)
        test_domain.register(Tag)
        test_domain.init(traverse=False)

    def test_shadow_fields_mapped_from_value_object(self, test_domain):
        props = _get_mapping_props(test_domain, AggregateWithVO)

        assert props["address_street"]["type"] == "keyword"
        assert props["address_city"]["type"] == "keyword"

    def test_value_object_list_mapped_as_nested(self, test_domain):
        """The list is ``nested`` only when the database model declares it so."""
        props = _get_mapping_props(test_domain, AggregateWithVO)
        assert props["name"]["type"] == "keyword"
        assert "tags" not in props

        test_domain.register(NestedTagsModel)
        test_domain.init(traverse=False)
        model_cls = test_domain.repository_for(AggregateWithVO)._database_model
        props = model_cls._doc_type.mapping.to_dict()["properties"]
        assert props["tags"]["type"] == "nested"


class Handling(ValueObject, part_of="Parcel"):
    label: str


class Parcel(Aggregate):
    name: str = field(max_length=100)
    handling: list[Handling] = field(default_factory=list)
    marks = ValueObjectList(content_type=str)


@pytest.mark.elasticsearch
class TestListRoundTrip:
    @pytest.fixture
    def repo(self, test_domain):
        test_domain.register(Parcel)
        test_domain.register(Handling)
        test_domain.init(traverse=False)
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()
        yield test_domain.repository_for(Parcel)
        provider.drop_schema()

    def test_a_list_of_value_objects_loads_and_filters_by_isnull(self, repo):
        fragile = Parcel(name="fragile", handling=[Handling(label="glass")])
        repo.add(fragile)
        repo.add(Parcel(name="plain"))

        assert repo.get(fragile.id).handling == [Handling(label="glass")]
        for isnull, name in ((False, "fragile"), (True, "plain")):
            found = repo.query.filter(handling__isnull=isnull).all().items
            assert [parcel.name for parcel in found] == [name]

    def test_a_value_object_list_of_plain_values_loads_back(self, repo):
        parcel = Parcel(name="marked", marks=["heavy", "urgent"])
        repo.add(parcel)

        assert repo.get(parcel.id).marks == ["heavy", "urgent"]


@pytest.mark.elasticsearch
class TestCustomModelAutoFillsGaps:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(MappedAggregate)
        test_domain.register(PartialCustomModel)
        test_domain.init(traverse=False)

    def test_custom_field_preserved(self, test_domain):
        model_cls = test_domain.repository_for(MappedAggregate)._database_model
        doc_mapping = model_cls._doc_type.mapping.to_dict()
        props = doc_mapping.get("properties", {})

        assert props["name"]["type"] == "text"

    def test_unmapped_attributes_auto_filled(self, test_domain):
        model_cls = test_domain.repository_for(MappedAggregate)._database_model

        idx_mapping = model_cls._index._mapping
        assert idx_mapping is not None
        idx_props = idx_mapping.to_dict().get("properties", {})

        assert "age" in idx_props
        assert idx_props["age"]["type"] == "integer"
        assert "score" in idx_props
        assert idx_props["score"]["type"] == "float"
        assert "entity_version" in idx_props
        assert idx_props["entity_version"]["type"] == "integer"

    def test_custom_model_keyword_fields_detects_text(self, test_domain):
        model_cls = test_domain.repository_for(MappedAggregate)._database_model

        # ``name`` is Text in the custom model, so exact matching needs ``.keyword``.
        assert "name" in model_cls._keyword_fields


@pytest.mark.elasticsearch
class TestCustomModelWithSettings:
    @pytest.fixture(autouse=True)
    def register_with_settings(self, test_domain):
        test_domain.config["databases"]["default"]["SETTINGS"] = {"number_of_shards": 3}
        test_domain.register(MappedAggregate)
        test_domain.register(PartialCustomModel)
        test_domain.init(traverse=False)

    def test_settings_applied_to_custom_model(self, test_domain):
        model_cls = test_domain.repository_for(MappedAggregate)._database_model

        assert model_cls._index._settings == {"number_of_shards": 3}


class CouponOrder(Aggregate):
    note: str
    text: CouponCode = field(converter=make_coupon, serializer=dump_coupon)
    number: CouponCode = field(
        converter=make_coupon_from_number, serializer=dump_coupon_number
    )


@pytest.mark.elasticsearch
class TestConvertedFieldMapping:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(CouponOrder)
        test_domain.init(traverse=False)

    def test_the_mapping_follows_the_serializer(self, test_domain):
        props = _get_mapping_props(test_domain, CouponOrder)

        assert props["text"] == props["note"]
        assert props["number"]["type"] == "integer"

    @pytest.fixture
    def index(self, test_domain):
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()
        yield
        provider.drop_schema()

    @pytest.mark.usefixtures("index")
    def test_the_saved_document_holds_the_serialized_values(self, test_domain):
        order = CouponOrder(note="x", text="SAVE10", number=10)
        test_domain.repository_for(CouponOrder).add(order)

        provider = provider_adapter(test_domain, "default")
        document = provider.get_connection().get(
            index=provider.model_for(CouponOrder)._index._name, id=str(order.id)
        )["_source"]

        assert document["text"] == "SAVE10"
        assert document["number"] == 10

    @pytest.mark.usefixtures("index")
    def test_a_filter_by_an_instance_finds_the_record(self, test_domain):
        repo = test_domain.repository_for(CouponOrder)
        repo.add(CouponOrder(note="x", text="SAVE10", number=10))

        for name in ("text", "number"):
            found = repo.query.filter(**{name: CouponCode("SAVE10")}).all().items
            assert [order.number for order in found] == [CouponCode("SAVE10")]
            missed = repo.query.filter(**{name: CouponCode("SAVE11")}).all().items
            assert missed == []


@dataclass(frozen=True)
class DeliveryDay:
    on: date


def make_delivery_day(value: date | str) -> DeliveryDay:
    return DeliveryDay(date.fromisoformat(value) if isinstance(value, str) else value)


def dump_delivery_day(day: DeliveryDay) -> date:
    return day.on


type SharedDeliveryDay = Annotated[
    DeliveryDay, field(converter=make_delivery_day, serializer=dump_delivery_day)
]


class DeliveryWindow(ValueObject):
    opens: SharedDeliveryDay


def dump_delivery_parts(day: DeliveryDay) -> list[Any]:
    return [day.on.isoformat()]


def make_delivery_day_from_parts(value: list[Any]) -> DeliveryDay:
    return DeliveryDay(date.fromisoformat(value[0]))


type ListedDeliveryDay = Annotated[
    DeliveryDay,
    field(converter=make_delivery_day_from_parts, serializer=dump_delivery_parts),
]


class DeliveryPlan(Aggregate):
    days: list[ListedDeliveryDay]


@pytest.mark.elasticsearch
@pytest.mark.parametrize(
    ("lookup", "reason"),
    [
        ("exact", "Compare the items in Python"),
        ("any", "the serializer of"),
    ],
)
def test_a_lookup_on_a_list_of_json_items_is_refused(test_domain, lookup, reason):
    test_domain.register(DeliveryPlan)
    test_domain.init(traverse=False)
    query = test_domain.repository_for(DeliveryPlan).query

    with pytest.raises(NotImplementedError, match=reason):
        query.filter(**{f"days__{lookup}": [["2026-01-31"]]}).all()


class Delivery(Aggregate):
    day: SharedDeliveryDay
    others: list[SharedDeliveryDay]
    window: DeliveryWindow | None = None


@pytest.mark.elasticsearch
class TestConvertedDateRoundTrip:
    @pytest.fixture
    def repo(self, test_domain):
        test_domain.register(Delivery)
        test_domain.init(traverse=False)
        provider = provider_adapter(test_domain, "default")
        provider.create_schema()
        yield test_domain.repository_for(Delivery)
        provider.drop_schema()

    def test_a_date_loads_back_as_a_date(self, repo):
        first, second = date(2026, 1, 31), date(2026, 2, 1)
        delivery = Delivery(
            day=first, others=[second], window=DeliveryWindow(opens=second)
        )
        repo.add(delivery)

        found = repo.query.filter(day=DeliveryDay(first)).all().items
        assert [order.id for order in found] == [delivery.id]

        for loaded in (repo.get(delivery.id), found[0]):
            days = [loaded.day, *loaded.others, loaded.window.opens]
            assert days == [
                DeliveryDay(first),
                DeliveryDay(second),
                DeliveryDay(second),
            ]
            # A ``datetime`` is a ``date`` too, so the type is compared exactly.
            assert {type(day.on) for day in days} == {date}

    def test_a_record_holds_the_stored_text(self, repo):
        repo.add(Delivery(day=date(2026, 1, 31), others=[date(2026, 2, 1)]))

        records = repo.query.only("day").all().items

        assert [record.day for record in records] == ["2026-01-31"]
