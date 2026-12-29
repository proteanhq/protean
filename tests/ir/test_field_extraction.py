import json
import typing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as PyDecimal
from enum import Enum

import jsonschema
import pytest

from protean import Aggregate, Domain, Projection, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Dict, auto, computed, field
from protean.fields import ValueObject as VOField
from protean.fields.basic import ValueObjectList
from protean.fields.simple import Integer, Status, String
from protean.ir import SCHEMA_PATH, load_schema
from protean.ir.builder import IRBuilder
from protean.ir.shared_types import resolve_shared_types
from tests.field import shared_types_deferred
from tests.ir.support import shared_types as shared
from tests.ir.support.type_namespace import field_namespace

from .elements import (
    build_database_model_domain,
    build_extended_field_test_domain,
    build_field_test_domain,
    build_status_field_domain,
    build_via_and_min_length_domain,
    local_fqn,
)


@pytest.fixture
def product_fields():
    domain = build_field_test_domain()
    builder = IRBuilder(domain)
    product_cls = None
    for record in domain._domain_registry._elements["AGGREGATE"].values():
        if record.cls.__name__ == "Product":
            product_cls = record.cls
            break
    assert product_cls is not None
    return builder._extract_fields(product_cls)


@pytest.mark.no_test_domain
class TestFieldKinds:
    def test_standard_string(self, product_fields):
        f = product_fields["name"]
        assert f["kind"] == "standard"
        assert f["type"] == "String"

    def test_text_field(self, product_fields):
        f = product_fields["description"]
        assert f["kind"] == "standard"
        assert f["type"] == "String"

    def test_float_field(self, product_fields):
        f = product_fields["price"]
        assert f["kind"] == "standard"
        assert f["type"] == "Float"

    def test_integer_field(self, product_fields):
        f = product_fields["quantity"]
        assert f["kind"] == "standard"
        assert f["type"] == "Integer"

    def test_boolean_field(self, product_fields):
        f = product_fields["is_active"]
        assert f["kind"] == "standard"
        assert f["type"] == "Boolean"

    def test_datetime_field(self, product_fields):
        f = product_fields["created_at"]
        assert f["kind"] == "standard"
        assert f["type"] == "DateTime"

    def test_date_field(self, product_fields):
        f = product_fields["launch_date"]
        assert f["kind"] == "standard"
        assert f["type"] == "Date"

    def test_identifier_field(self, product_fields):
        f = product_fields["sku"]
        assert f["kind"] == "standard"
        assert f["type"] == "String"

    def test_auto_field(self, product_fields):
        f = product_fields["id"]
        assert f["kind"] == "auto"
        assert f["type"] == "String"

    def test_list_field(self, product_fields):
        f = product_fields["tags"]
        assert f["kind"] == "standard"
        assert f["type"] == "List"

    def test_dict_field(self, product_fields):
        f = product_fields["metadata_field"]
        assert f["kind"] == "standard"
        assert f["type"] == "Dict"

    def test_dict_of_value_objects_field(self, product_fields):
        f = product_fields["address_book"]
        assert f["kind"] == "value_object_dict"
        assert "type" not in f
        assert f["content_type"] == "Address"
        assert f["target"] == local_fqn(build_field_test_domain, "Address")

    def test_untyped_dict_field_holds_any_value_and_has_no_target(self, product_fields):
        f = product_fields["metadata_field"]
        assert f["kind"] == "standard"
        assert f["content_type"] == "Any"
        assert "target" not in f

    def test_dict_function_with_no_value_type_records_no_content_type(self):
        domain = Domain(name="DictFunction", root_path=".")
        try:
            domain.register(Packing)
            domain.init(traverse=False)
            entry = IRBuilder(domain)._extract_fields(Packing)["details"]
        finally:
            domain.close()
        assert entry["kind"] == "standard"
        assert entry["type"] == "Dict"
        assert "content_type" not in entry

    def test_value_object_field(self, product_fields):
        f = product_fields["shipping_address"]
        assert f["kind"] == "value_object"
        assert "target" in f

    def test_has_many_field(self, product_fields):
        f = product_fields["variants"]
        assert f["kind"] == "has_many"
        assert "target" in f


class Packing(Aggregate):
    details = Dict()


class Note(Aggregate):
    body: str | None = field(max_length=200, sanitize=False, default=None)


@pytest.mark.no_test_domain
class TestSparseRepresentation:
    def test_required_only_when_true(self, product_fields):
        assert product_fields["name"].get("required") is True
        assert "required" not in product_fields["price"]

    def test_identifier_only_when_true(self, product_fields):
        assert product_fields["id"].get("identifier") is True
        assert "identifier" not in product_fields["name"]

    def test_unique_not_duplicated_for_identifier(self, product_fields):
        # An identifier field is unique, so ``unique`` would repeat it.
        assert "unique" not in product_fields["id"]

    def test_auto_generated_only_when_true(self, product_fields):
        assert product_fields["id"].get("auto_generated") is True
        assert "auto_generated" not in product_fields["name"]

    def test_max_length_only_when_set(self, product_fields):
        assert product_fields["name"]["max_length"] == 200
        assert "max_length" not in product_fields["price"]

    def test_min_value_only_when_set(self, product_fields):
        assert product_fields["price"]["min_value"] == 0.0
        assert "min_value" not in product_fields["name"]

    def test_sanitize_only_when_true(self, product_fields):
        assert product_fields["name"].get("sanitize") is True
        assert "sanitize" not in product_fields["price"]

    def test_sanitize_absent_for_a_text_field_that_leaves_it_out(self, product_fields):
        # Protean resolves an absent ``sanitize`` from the domain default at
        # validation time, so the IR records no marker for it. A check written as
        # ``is not False`` would emit the marker here.
        assert "sanitize" not in product_fields["description"]

    def test_sanitize_absent_for_an_explicit_false_string(self):
        domain = Domain(name="ExplicitFalseSanitize", root_path=".")
        try:
            domain.register(Note)

            domain.init(traverse=False)
            fields = IRBuilder(domain)._extract_fields(Note)
            # The IR records a marker only for an explicit ``sanitize=True``.
            assert "sanitize" not in fields["body"]
        finally:
            domain.close()


@pytest.mark.no_test_domain
class TestDefaultSerialization:
    def test_literal_default(self, product_fields):
        assert product_fields["is_active"]["default"] is True

    def test_numeric_default(self, product_fields):
        assert product_fields["score"]["default"] == 0.0

    def test_no_default_omits_key(self, product_fields):
        assert "default" not in product_fields["name"]


@pytest.mark.no_test_domain
class TestChoices:
    def test_choices_present(self, product_fields):
        assert "choices" in product_fields["status"]
        assert product_fields["status"]["choices"] == [
            "ACTIVE",
            "ARCHIVED",
            "INACTIVE",
        ]


@pytest.mark.no_test_domain
class TestContentType:
    def test_list_content_type(self, product_fields):
        assert product_fields["tags"].get("content_type") == "String"


@pytest.mark.no_test_domain
class TestFieldsSorted:
    def test_keys_sorted(self, product_fields):
        for name, field_dict in product_fields.items():
            keys = list(field_dict.keys())
            assert keys == sorted(keys), f"Keys not sorted for field '{name}': {keys}"

    def test_field_names_sorted(self, product_fields):
        names = list(product_fields.keys())
        assert names == sorted(names)


@pytest.fixture
def catalog_fields():
    domain = build_extended_field_test_domain()
    builder = IRBuilder(domain)
    catalog_cls = None
    for record in domain._domain_registry._elements["AGGREGATE"].values():
        if record.cls.__name__ == "Catalog":
            catalog_cls = record.cls
            break
    assert catalog_cls is not None
    return builder._extract_fields(catalog_cls)


@pytest.mark.no_test_domain
class TestHasOneField:
    def test_has_one_kind(self, catalog_fields):
        f = catalog_fields["featured"]
        assert f["kind"] == "has_one"

    def test_has_one_target(self, catalog_fields):
        f = catalog_fields["featured"]
        assert "target" in f
        assert "FeaturedItem" in f["target"]


@pytest.mark.no_test_domain
class TestCallableDefault:
    def test_callable_default_is_string(self, catalog_fields):
        f = catalog_fields["items_cache"]
        assert f["default"] == "<callable>"


@pytest.mark.no_test_domain
class TestFieldDescription:
    def test_description_present(self, catalog_fields):
        f = catalog_fields["name"]
        assert f["description"] == "Catalog name"

    def test_description_absent_when_not_set(self, catalog_fields):
        f = catalog_fields["items_cache"]
        assert "description" not in f


@pytest.fixture
def status_fields():
    domain = build_status_field_domain()
    builder = IRBuilder(domain)
    order_cls = None
    for record in domain._domain_registry._elements["AGGREGATE"].values():
        if record.cls.__name__ == "Order":
            order_cls = record.cls
            break
    assert order_cls is not None
    return builder._extract_fields(order_cls)


@pytest.mark.no_test_domain
class TestStatusFieldExtraction:
    def test_status_kind(self, status_fields):
        f = status_fields["status"]
        assert f["kind"] == "standard"

    def test_status_type(self, status_fields):
        f = status_fields["status"]
        assert f["type"] == "String"

    def test_status_transitions_present(self, status_fields):
        f = status_fields["status"]
        assert "transitions" in f
        assert f["transitions"] == {
            "DRAFT": ["PLACED", "CANCELLED"],
            "PLACED": ["CONFIRMED"],
            "CONFIRMED": ["SHIPPED"],
        }

    def test_status_choices_present(self, status_fields):
        f = status_fields["status"]
        assert "choices" in f
        assert "DRAFT" in f["choices"]

    def test_status_without_transitions(self, status_fields):
        f = status_fields["category"]
        assert f["kind"] == "standard"
        assert f["type"] == "String"
        assert "transitions" not in f

    def test_status_default(self, status_fields):
        f = status_fields["status"]
        assert f["default"] == "DRAFT"


@pytest.fixture
def author_fields():
    domain = build_via_and_min_length_domain()
    builder = IRBuilder(domain)
    author_cls = None
    for record in domain._domain_registry._elements["AGGREGATE"].values():
        if record.cls.__name__ == "Author":
            author_cls = record.cls
            break
    assert author_cls is not None
    return builder._extract_fields(author_cls)


@pytest.mark.no_test_domain
class TestHasOneVia:
    def test_has_one_via_present(self, author_fields):
        f = author_fields["bio"]
        assert f["kind"] == "has_one"
        assert f["via"] == "author_id"

    def test_has_many_via_absent_when_not_set(self, author_fields):
        f = author_fields["books"]
        assert f["kind"] == "has_many"
        assert "via" not in f


@pytest.mark.no_test_domain
class TestMinLength:
    def test_min_length_present(self, author_fields):
        f = author_fields["name"]
        assert f["min_length"] == 3

    def test_min_length_absent_when_not_set(self, author_fields):
        f = author_fields["bio"]
        assert "min_length" not in f


@pytest.fixture
def customer_fields():
    domain = build_database_model_domain()
    builder = IRBuilder(domain)
    customer_cls = None
    for record in domain._domain_registry._elements["AGGREGATE"].values():
        if record.cls.__name__ == "Customer":
            customer_cls = record.cls
            break
    assert customer_cls is not None
    return builder._extract_fields(customer_cls)


@pytest.fixture
def order_entity_fields():
    domain = build_database_model_domain()
    builder = IRBuilder(domain)
    order_cls = None
    for record in domain._domain_registry._elements["ENTITY"].values():
        if record.cls.__name__ == "Order":
            order_cls = record.cls
            break
    assert order_cls is not None
    return builder._extract_fields(order_cls)


@pytest.mark.no_test_domain
class TestReferenceFieldExtraction:
    def test_reference_kind(self, order_entity_fields):
        f = order_entity_fields["customer"]
        assert f["kind"] == "reference"

    def test_reference_target(self, order_entity_fields):
        f = order_entity_fields["customer"]
        assert "Customer" in f["target"]

    def test_reference_linked_attribute(self, order_entity_fields):
        f = order_entity_fields["customer"]
        # linked_attribute is the identity field name of the target aggregate
        assert f["linked_attribute"] == "id"

    def test_reference_auto_generated(self, order_entity_fields):
        f = order_entity_fields["customer"]
        assert f["auto_generated"] is True


@pytest.mark.no_test_domain
class TestHasManyVia:
    def test_has_many_via_present(self, customer_fields):
        f = customer_fields["orders"]
        assert f["kind"] == "has_many"
        assert f["via"] == "customer_id"

    def test_has_many_via_absent_when_not_set(self, author_fields):
        f = author_fields["books"]
        assert f["kind"] == "has_many"
        assert "via" not in f


def _aggregate_fields(ir: dict, name: str) -> dict:
    cluster = next(c for c in ir["clusters"].values() if c["aggregate"]["name"] == name)
    return cluster["aggregate"]["fields"]


class Tag(ValueObject):
    label: str = field(max_length=50)


class Article(Aggregate):
    title: str = field(max_length=200)
    tags = ValueObjectList(VOField(Tag))
    scores = ValueObjectList(content_type=float)


class Email(ValueObject):
    address: str = field(max_length=255)


class User(Aggregate):
    name: str = field(max_length=100)
    email: Email


@pytest.mark.no_test_domain
class TestValueObjectListField:
    @pytest.fixture(autouse=True)
    def setup(self):
        domain = Domain(name="VOListTest", root_path=".")
        try:
            domain.register(Tag)
            domain.register(Article)

            domain.init(traverse=False)
            self.tag_fqn = f"{Tag.__module__}.{Tag.__qualname__}"
            self.article_fields = _aggregate_fields(
                IRBuilder(domain).build(), "Article"
            )
        finally:
            domain.close()

    def test_value_object_list_targets_its_value_object(self):
        assert self.article_fields["tags"] == {
            "kind": "value_object_list",
            "content_type": "Tag",
            "target": self.tag_fqn,
            "nullable": True,
        }

    def test_scalar_value_object_list_is_a_standard_list(self):
        assert self.article_fields["scores"] == {
            "kind": "standard",
            "type": "List",
            "content_type": "Float",
            "nullable": True,
        }


@pytest.mark.no_test_domain
class TestRequiredValueObjectField:
    @pytest.fixture(autouse=True)
    def setup(self):
        domain = Domain(name="ReqVOTest", root_path=".")
        try:
            domain.register(Email)
            domain.register(User)

            domain.init(traverse=False)
            self.email_fqn = f"{Email.__module__}.{Email.__qualname__}"
            self.user_fields = _aggregate_fields(IRBuilder(domain).build(), "User")
        finally:
            domain.close()

    def test_required_value_object_field_is_marked_required(self):
        assert self.user_fields["email"]["required"] is True

    def test_required_value_object_field_keeps_value_object_kind(self):
        assert self.user_fields["email"]["kind"] == "value_object"
        assert self.user_fields["email"]["target"] == self.email_fqn


class Product(Aggregate):
    name: str = field(max_length=100)
    sku: str | None = field(max_length=50, unique=True, default=None)


@pytest.mark.no_test_domain
class TestUniqueNonIdentifierField:
    def test_unique_non_identifier_field_is_marked_unique(self):
        domain = Domain(name="UniqueTest", root_path=".")
        try:
            domain.register(Product)

            domain.init(traverse=False)
            fields = _aggregate_fields(IRBuilder(domain).build(), "Product")
            assert fields["sku"]["unique"] is True
        finally:
            domain.close()


class Rating(Aggregate):
    score: int | None = field(min_value=0, max_value=100, default=None)


@pytest.mark.no_test_domain
class TestMaxValueField:
    def test_max_value_is_recorded(self):
        domain = Domain(name="MaxValTest", root_path=".")
        try:
            domain.register(Rating)

            domain.init(traverse=False)
            fields = _aggregate_fields(IRBuilder(domain).build(), "Rating")
            assert fields["score"]["max_value"] == 100
        finally:
            domain.close()


class _EvenNumber(Enum):
    TEN = 10
    TWO = 2
    FOUR = 4


def _choices_ir(**fields) -> dict:
    domain = Domain(name="ChoicesTest", root_path=".")
    try:
        domain.register(type("Gauge", (Aggregate,), field_namespace(fields)))
        domain.init(traverse=False)
        return _aggregate_fields(IRBuilder(domain).build(), "Gauge")
    finally:
        domain.close()


@pytest.mark.no_test_domain
class TestChoicesKeepTheirType:
    def test_integer_list_choices_stay_integers_in_numeric_order(self):
        choices = _choices_ir(
            size=(int | None, field(choices=[10, 2, 4], default=None))
        )["size"]["choices"]
        assert choices == [2, 4, 10]
        assert all(type(c) is int for c in choices)

    def test_float_list_choices_stay_floats_in_numeric_order(self):
        choices = _choices_ir(
            ratio=(float | None, field(choices=[1.5, 0.5], default=None))
        )["ratio"]["choices"]
        assert choices == [0.5, 1.5]
        assert all(type(c) is float for c in choices)

    def test_integer_list_and_enum_choices_give_the_same_entry(self):
        fields = _choices_ir(
            from_list=(int | None, field(choices=[2, 4, 10], default=None)),
            from_enum=(_EvenNumber | None, None),
        )
        assert fields["from_list"]["choices"] == [2, 4, 10]
        assert fields["from_list"]["choices"] == fields["from_enum"]["choices"]

    def test_string_list_choices_sort_alphabetically(self):
        choices = _choices_ir(
            tag=(str | None, field(choices=["b", "a", "c"], default=None))
        )["tag"]["choices"]
        assert choices == ["a", "b", "c"]

    def test_tuple_choices_are_accepted(self):
        choices = _choices_ir(size=Integer(choices=(4, 2)))["size"]["choices"]
        assert choices == [2, 4]


@pytest.mark.no_test_domain
class TestMixedTypeChoices:
    def test_mixed_choices_fail_at_class_creation(self):
        with pytest.raises(IncorrectUsageError, match="`code`.*choice 3,"):
            _choices_ir(
                code=(str | None, field(choices=["a", 3, "b", 1], default=None))
            )

    def test_mixed_choices_fail_whatever_the_input_order(self):
        with pytest.raises(IncorrectUsageError, match="`code`.*choice 1,"):
            _choices_ir(code=(str | None, field(choices=[1, "a"], default=None)))
        with pytest.raises(IncorrectUsageError, match="`code`.*choice 1,"):
            _choices_ir(code=(str | None, field(choices=["a", 1], default=None)))

    def test_float_choices_sort_by_value(self):
        choices = _choices_ir(
            ratio=(float | None, field(choices=[1.0, 2.5, 0.5], default=None))
        )["ratio"]["choices"]
        assert choices == [0.5, 1.0, 2.5]

    def test_status_values_of_mixed_types_sort_by_type_name_then_value(self):
        class Mixed(Enum):
            B = "b"
            THREE = 3
            A = "a"
            ONE = 1

        choices = _choices_ir(state=Status(Mixed))["state"]["choices"]
        assert choices == [1, 3, "a", "b"]

    def test_a_bool_choice_on_an_integer_field_fails_at_class_creation(self):
        with pytest.raises(IncorrectUsageError, match="`flag`.*choice True,"):
            _choices_ir(flag=(int | None, field(choices=[True, 1], default=None)))
        with pytest.raises(IncorrectUsageError, match="`flag`.*choice True,"):
            _choices_ir(flag=(int | None, field(choices=[1, True], default=None)))


@pytest.mark.no_test_domain
class TestChoicesInJsonForm:
    def test_decimal_choices_are_decimal_strings_in_numeric_order(self):
        choices = _choices_ir(
            price=(
                PyDecimal | None,
                field(choices=[PyDecimal("10.50"), PyDecimal("2.5")], default=None),
            )
        )["price"]["choices"]
        assert choices == ["2.5", "10.50"]

    def test_date_choices_are_iso_strings_in_date_order(self):
        choices = _choices_ir(
            day=(
                date | None,
                field(choices=[date(2021, 1, 1), date(2020, 6, 1)], default=None),
            )
        )["day"]["choices"]
        assert choices == ["2020-06-01", "2021-01-01"]

    def test_datetime_choices_are_iso_strings(self):
        choices = _choices_ir(
            at=(
                datetime | None,
                field(choices=[datetime(2020, 1, 1, 9, 30)], default=None),
            )
        )["at"]["choices"]
        assert choices == ["2020-01-01T09:30:00+00:00"]

    def test_naive_and_aware_datetime_choices_are_written_in_utc(self):
        naive = datetime(2020, 1, 1, 9, 30)
        offset = datetime(2020, 1, 1, 12, 30, tzinfo=timezone(timedelta(hours=3)))
        choices = _choices_ir(
            at=(datetime | None, field(choices=[offset, naive], default=None))
        )["at"]["choices"]
        assert choices == ["2020-01-01T09:30:00+00:00", "2020-01-01T09:30:00+00:00"]

    def test_enum_members_in_a_list_fail_at_class_creation(self):
        with pytest.raises(IncorrectUsageError, match="`size`.*_EvenNumber.TEN"):
            _choices_ir(
                size=(
                    int | None,
                    field(choices=[_EvenNumber.TEN, _EvenNumber.TWO], default=None),
                )
            )

    def test_nan_choice_is_written_as_a_string(self):
        choices = _choices_ir(
            ratio=(float | None, field(choices=[1.0, float("nan"), 0.5], default=None))
        )["ratio"]["choices"]
        assert choices == [0.5, 1.0, "nan"]

    def test_a_none_choice_fails_at_class_creation(self):
        with pytest.raises(IncorrectUsageError, match="`tag`.*choice None,"):
            _choices_ir(tag=(str | None, field(choices=["b", None, "a"], default=None)))


@pytest.mark.no_test_domain
class TestChoicesFieldType:
    def test_float_field_with_a_whole_number_first_choice_is_a_float(self):
        entry = _choices_ir(
            ratio=(float | None, field(choices=[1.0, 0.5], default=None))
        )["ratio"]
        assert entry["type"] == "Float"
        assert [type(c) for c in entry["choices"]] == [float, float]

    def test_float_type_does_not_depend_on_the_choice_order(self):
        first = _choices_ir(
            ratio=(float | None, field(choices=[1.0, 0.5], default=None))
        )["ratio"]
        second = _choices_ir(
            ratio=(float | None, field(choices=[0.5, 1.0], default=None))
        )["ratio"]
        assert first == second

    def test_empty_literal_is_a_string(self):
        assert IRBuilder._unwrap_type(typing.Literal[()]) is str


class Location(ValueObject):
    city: str | None = field(max_length=50, default=None)


class StoreView(Projection):
    store_id: str = auto(identifier=True)
    annotated: Location | None = None
    declared = VOField(Location)


@pytest.mark.no_test_domain
class TestProjectionValueObjectField:
    @pytest.fixture(autouse=True)
    def setup(self):
        domain = Domain(name="ProjectionVOTest", root_path=".")
        try:
            domain.register(Location)
            domain.register(StoreView)

            domain.init(traverse=False)
            self.location_fqn = f"{Location.__module__}.{Location.__qualname__}"
            projection = next(iter(IRBuilder(domain).build()["projections"].values()))
            self.fields = projection["projection"]["fields"]
        finally:
            domain.close()

    @pytest.mark.parametrize("field_name", ["annotated", "declared"])
    def test_value_object_field_targets_its_value_object(self, field_name):
        assert self.fields[field_name]["kind"] == "value_object"
        assert self.fields[field_name]["target"] == self.location_fqn


class Parcel(Aggregate):
    tracking_id: str = auto()


@pytest.mark.no_test_domain
def test_an_auto_field_entry_holds_no_increment_key():
    domain = Domain(name="Parcels", root_path=".")
    try:
        domain.register(Parcel)
        domain.init(traverse=False)
        [cluster] = domain.to_ir()["clusters"].values()
    finally:
        domain.close()

    assert cluster["aggregate"]["fields"]["tracking_id"] == {
        "kind": "auto",
        "min_length": 1,
        "type": "String",
    }


@pytest.mark.no_test_domain
@pytest.mark.parametrize("version", ["0.4.0", "0.5.0"])
def test_the_schema_defines_no_increment_property(version):
    path = SCHEMA_PATH.parent.parent / f"v{version}" / "schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    definitions = [d for d in schema["$defs"].values() if "properties" in d]

    assert definitions
    assert [d for d in definitions if "increment" in d["properties"]] == []


def _shared_ir_and_field(annotation, declare=None):
    ir = shared.order_ir(annotation, declare)
    return ir, shared.value_field(ir)


@pytest.mark.no_test_domain
class TestSharedTypeFields:
    def test_a_field_names_its_shared_type_and_repeats_nothing_from_it(self):
        class Order(Aggregate):
            order_id: shared.OrderId = field(identifier=True)

        (cluster,) = shared.build_ir(Order)["clusters"].values()
        assert cluster["aggregate"]["fields"]["order_id"] == {
            "identifier": True,
            "kind": "standard",
            "min_length": 1,
            "required": True,
            "shared_type": shared.fqn(shared.OrderId),
        }

    def test_an_option_of_the_field_is_the_only_option_recorded(self):
        _, entry = _shared_ir_and_field(shared.Email, lambda: field(min_length=5))
        assert entry == {
            "kind": "standard",
            "min_length": 5,
            "required": True,
            "shared_type": shared.fqn(shared.Email),
        }

    def test_an_option_the_field_writes_with_the_derived_value_is_recorded(self):
        ir, entry = _shared_ir_and_field(shared.Email, lambda: field(min_length=1))
        assert entry["min_length"] == 1
        assert "min_length" not in ir["shared_types"][shared.fqn(shared.Email)]

    def test_a_required_field_and_an_optional_field_derive_their_own_keys(self):
        class Order(Aggregate):
            email: shared.Email
            backup: shared.Email | None = None

        ir = shared.build_ir(Order)
        (cluster,) = ir["clusters"].values()
        email, backup = (
            cluster["aggregate"]["fields"][name] for name in ("email", "backup")
        )
        name = shared.fqn(shared.Email)
        assert email == {
            "kind": "standard",
            "min_length": 1,
            "required": True,
            "shared_type": name,
        }
        # A bare field with the default ``None`` records only ``nullable`` too.
        assert backup == {
            "kind": "standard",
            "nullable": True,
            "shared_type": name,
        }
        assert {"required", "min_length"}.isdisjoint(ir["shared_types"][name])

        (resolved,) = resolve_shared_types(ir)["clusters"].values()
        assert resolved["aggregate"]["fields"]["email"]["min_length"] == 1
        assert "min_length" not in resolved["aggregate"]["fields"]["backup"]

    def test_none_inside_the_shared_type_marks_the_field_nullable(self):
        ir, entry = _shared_ir_and_field(shared.MaybeText)
        assert entry["nullable"] is True
        assert ir["shared_types"][shared.fqn(shared.MaybeText)] == {
            "name": "MaybeText",
            "targets": [],
            "type": "String",
        }

    def test_a_list_names_the_shared_type_of_its_items(self):
        ir, entry = _shared_ir_and_field(list[shared.BareId])
        assert entry == {
            "content_shared_type": shared.fqn(shared.BareId),
            "content_type": "String",
            "kind": "standard",
            "min_length": 1,
            "required": True,
            "type": "List",
        }
        assert list(ir["shared_types"]) == [shared.fqn(shared.BareId)]

    def test_a_list_type_derives_the_minimum_length_on_each_field(self):
        class Order(Aggregate):
            tags: shared.Tags
            labels: shared.Tags = field(default_factory=list)

        ir = shared.build_ir(Order)
        (cluster,) = ir["clusters"].values()
        tags, labels = (
            cluster["aggregate"]["fields"][name] for name in ("tags", "labels")
        )
        assert tags["required"] is True
        assert tags["min_length"] == 1
        assert "default" in labels
        assert "min_length" not in labels
        assert ir["shared_types"][shared.fqn(shared.Tags)] == {
            "content_type": "String",
            "name": "Tags",
            "targets": [],
            "type": "List",
        }

    @pytest.mark.parametrize("annotation", [str, shared.PlainId])
    def test_a_type_with_no_name_of_its_own_records_none(self, annotation):
        ir, entry = _shared_ir_and_field(annotation)
        assert "shared_type" not in entry
        assert entry["type"] == "String"
        assert "shared_types" not in ir

    def test_an_enum_shared_type_holds_the_choices(self):
        ir, entry = _shared_ir_and_field(shared.Status)
        assert "enum_type" not in entry
        assert "choices" not in entry
        section_entry = ir["shared_types"][entry["shared_type"]]
        assert section_entry["enum_type"].endswith("OrderStatus")
        assert sorted(section_entry["choices"]) == ["closed", "open"]

    def test_the_fields_own_choices_are_recorded(self):
        ir, entry = _shared_ir_and_field(
            shared.Status, lambda: field(choices=[shared.OrderStatus.OPEN])
        )
        assert entry["choices"] == ["open"]
        assert len(ir["shared_types"][entry["shared_type"]]["choices"]) == 2

    def test_a_value_object_shared_type_holds_the_target(self):
        ir, entry = _shared_ir_and_field(shared.ShipTo)
        assert entry == {
            "kind": "value_object",
            "required": True,
            "shared_type": shared.fqn(shared.ShipTo),
        }
        assert ir["shared_types"][entry["shared_type"]] == {
            "name": "ShipTo",
            "target": shared.fqn(shared.Address),
            "targets": [],
        }

    def test_a_field_records_only_its_own_message(self):
        ir, entry = _shared_ir_and_field(
            shared.CheckedEmail,
            lambda: field(error_messages={"max_length": "Address too long"}),
        )
        assert entry["error_messages"] == {"max_length": "Address too long"}
        assert ir["shared_types"][entry["shared_type"]]["error_messages"] == {
            "max_length": "Too long",
            "required": "Missing",
        }

    def test_decimal_bounds_are_recorded_as_exact_text(self):
        bare = shared.value_field(
            shared.order_ir(PyDecimal, lambda: field(min_value=PyDecimal("0.01")))
        )
        ir, entry = _shared_ir_and_field(
            shared.Amount, lambda: field(min_value=PyDecimal("0.01"))
        )
        assert entry["min_value"] == "0.01"
        resolved = shared.value_field(resolve_shared_types(ir))
        assert resolved["type"] == bare["type"]
        assert resolved["min_value"] == bare["min_value"]

        priced, priced_entry = _shared_ir_and_field(shared.Price)
        assert "min_value" not in priced_entry
        assert priced["shared_types"][shared.fqn(shared.Price)]["min_value"] == "0.01"

    def test_an_auto_identifier_records_only_its_generated_length(self):
        ir, entry = _shared_ir_and_field(shared.BareId, lambda: auto(identifier=True))
        assert "type" not in entry
        assert entry["max_length"] == 36
        assert "max_length" not in ir["shared_types"][entry["shared_type"]]

    def test_a_minimum_length_of_the_shared_type_is_recorded_on_its_entry(self):
        ir, entry = _shared_ir_and_field(shared.Nickname)
        assert "min_length" not in entry
        assert ir["shared_types"][entry["shared_type"]]["min_length"] == 3

    def test_an_option_equal_to_the_shared_types_stays_on_the_field(self):
        _, entry = _shared_ir_and_field(
            shared.Status, lambda: field(choices=list(shared.OrderStatus))
        )
        assert entry["choices"] == ["closed", "open"]

    def test_the_entry_holds_each_option_of_the_shared_type(self):
        ir, _ = _shared_ir_and_field(shared.Slug)
        assert ir["shared_types"][shared.fqn(shared.Slug)] == {
            "name": "Slug",
            "pattern": "[a-z]+",
            "sanitize": True,
            "targets": [],
            "type": "String",
        }
        ir, _ = _shared_ir_and_field(shared.Rate)
        assert ir["shared_types"][shared.fqn(shared.Rate)] == {
            "max_value": "1.5",
            "name": "Rate",
            "precision": 5,
            "scale": 2,
            "targets": [],
            "type": "Decimal",
        }

    def test_the_entry_of_a_list_holds_what_its_items_accept(self):
        ir, _ = _shared_ir_and_field(shared.MaybeTexts)
        assert ir["shared_types"][shared.fqn(shared.MaybeTexts)] == {
            "content_nullable": True,
            "content_type": "String",
            "name": "MaybeTexts",
            "targets": [],
            "type": "List",
        }
        ir, _ = _shared_ir_and_field(shared.Statuses)
        assert ir["shared_types"][shared.fqn(shared.Statuses)] == {
            "content_choices": ["closed", "open"],
            "content_enum_type": shared.fqn(shared.OrderStatus),
            "content_type": "String",
            "name": "Statuses",
            "targets": [],
            "type": "List",
        }

    def test_each_type_of_a_chain_names_the_next_one(self):
        ir, entry = _shared_ir_and_field(shared.RushOrderId)
        section = ir["shared_types"]
        rush, work, bare = (
            shared.fqn(alias)
            for alias in (shared.RushOrderId, shared.WorkOrderId, shared.BareId)
        )
        assert entry["shared_type"] == rush
        assert {name: item.get("shared_type") for name, item in section.items()} == {
            rush: work,
            work: bare,
            bare: None,
        }
        assert section[rush]["description"] == "Rush"
        assert "max_length" not in section[rush]

    @pytest.mark.parametrize("in_a_type", [False, True])
    def test_a_list_names_the_outermost_type_of_its_items(self, in_a_type):
        annotation = shared.RushOrderIds if in_a_type else list[shared.RushOrderId]
        ir, entry = _shared_ir_and_field(annotation)
        if in_a_type:
            entry = ir["shared_types"][entry["shared_type"]]
        assert entry["content_shared_type"] == shared.fqn(shared.RushOrderId)

    @pytest.mark.parametrize(
        "annotation, supplied",
        [
            (list[shared.QuotedAddress], {"target": shared.fqn(shared.Address)}),
            (dict[str, shared.QuotedCount], {"type": "Integer"}),
            (shared.QuotedItemStops, {"target": shared.fqn(shared.Address)}),
        ],
    )
    def test_an_item_type_with_a_quoted_type_records_the_class_it_names(
        self, annotation, supplied
    ):
        ir, entry = _shared_ir_and_field(annotation)
        if "shared_type" in entry:
            entry = ir["shared_types"][entry["shared_type"]]
        item = ir["shared_types"][entry["content_shared_type"]]
        assert item == {
            "name": entry["content_shared_type"].rpartition(".")[2],
            "targets": [],
            **supplied,
        }

    def test_a_plain_reassignment_in_a_subclass_drops_the_shared_type(self):
        class Base(Aggregate):
            email: shared.CheckedEmail = field()

        class Child(Base):
            email = "none"

        class Grandchild(Child):
            code: shared.Code

        ir = shared.build_ir(Base, Child, Grandchild)
        emails = {
            cluster["aggregate"]["name"]: cluster["aggregate"]["fields"]["email"]
            for cluster in ir["clusters"].values()
        }
        assert emails["Base"]["shared_type"] == shared.fqn(shared.CheckedEmail)
        assert "shared_type" not in emails["Child"]
        assert emails["Child"]["type"] == "String"
        assert emails["Grandchild"] == emails["Child"]

        # Pydantic before 2.13 keeps the shared type's options on the field.
        if Child.model_fields["email"].metadata:
            supplied = {"max_length", "min_length", "error_messages", "validators"}
            assert supplied <= emails["Child"].keys()
        else:
            assert emails["Child"] == {"kind": "standard", "type": "String"}

    def test_a_field_function_records_no_shared_type(self):
        ir, entry = _shared_ir_and_field(shared.BareId, lambda: String(max_length=5))
        assert "shared_type" not in entry
        assert entry["type"] == "String"
        assert "shared_types" not in ir

    def test_a_subclass_inherits_the_shared_type_until_it_overrides_the_field(self):
        class Base(Aggregate):
            code: shared.Code

        class Inheriting(Base):
            note: str = field(max_length=5)

        class Overriding(Base):
            code: str = field(max_length=5)

        ir = shared.build_ir(Inheriting, Overriding)
        fields = {
            cluster["aggregate"]["name"]: cluster["aggregate"]["fields"]["code"]
            for cluster in ir["clusters"].values()
        }
        assert fields["Inheriting"]["shared_type"] == shared.fqn(shared.Code)
        assert "type" not in fields["Inheriting"]
        assert "shared_type" not in fields["Overriding"]
        assert fields["Overriding"]["max_length"] == 5

    def test_deferred_annotations_record_both_keys(self):
        ir = shared.build_ir(shared_types_deferred.Contact)
        (cluster,) = ir["clusters"].values()
        fields = cluster["aggregate"]["fields"]
        name = shared.fqn(shared_types_deferred.Email)
        assert fields["email"]["shared_type"] == name
        assert fields["backup"]["shared_type"] == name
        assert fields["tags"]["content_shared_type"] == name
        assert list(ir["shared_types"]) == [name]

    def test_a_fact_event_records_no_shared_type(self):
        class Contact(Aggregate):
            email: shared.Email

        ir = shared.build_ir((Contact, {"fact_events": True}))
        (cluster,) = ir["clusters"].values()
        (fact_event,) = cluster["events"].values()
        assert fact_event["is_fact_event"] is True
        assert "shared_type" not in fact_event["fields"]["email"]
        assert fact_event["fields"]["email"]["type"] == "String"


class LedgerMoney(ValueObject):
    amount: PyDecimal = PyDecimal(0)

    @computed
    def doubled(self) -> PyDecimal:
        return self.amount * 2


class Ledger(Aggregate):
    name: str
    price: LedgerMoney | None = None

    @computed
    def total(self) -> PyDecimal:
        return PyDecimal(0)

    @computed
    def note(self) -> str | None:
        return None

    @computed
    def tags(self) -> list[str]:
        return []

    @computed
    def balance(self) -> LedgerMoney:
        return LedgerMoney()


class LedgerView(Projection):
    ledger_id: str = field(identifier=True, max_length=36)
    paid: int = 0

    @computed
    def owed(self) -> int:
        return -self.paid


@pytest.fixture
def ledger_ir():
    domain = Domain(name="Ledgers", root_path=".")
    try:
        for element in (LedgerMoney, Ledger, LedgerView):
            domain.register(element)
        domain.init(traverse=False)
        yield domain.to_ir()
    finally:
        domain.close()


@pytest.mark.no_test_domain
class TestComputedFields:
    @pytest.fixture
    def fields(self, ledger_ir):
        (cluster,) = ledger_ir["clusters"].values()
        return cluster["aggregate"]["fields"]

    def test_an_entry_holds_the_flag_and_the_return_type(self, fields):
        assert fields["total"] == {
            "computed": True,
            "kind": "standard",
            "type": "Decimal",
        }

    def test_an_optional_return_type_is_nullable(self, fields):
        assert fields["note"]["nullable"] is True
        assert "nullable" not in fields["total"]

    def test_no_computed_entry_holds_the_required_key(self, fields):
        flagged = {name for name, entry in fields.items() if "computed" in entry}

        assert flagged == {"total", "note", "tags", "balance"}
        assert [name for name in flagged if "required" in fields[name]] == []

    def test_a_collection_and_a_value_object_return_keep_the_flag(self, fields):
        assert fields["tags"]["type"] == "List"
        assert fields["tags"]["computed"] is True
        assert fields["balance"]["kind"] == "value_object"
        assert fields["balance"]["computed"] is True

    def test_value_objects_and_projections_record_the_flag(self, ledger_ir):
        (cluster,) = ledger_ir["clusters"].values()
        (money,) = cluster["value_objects"].values()
        (view,) = ledger_ir["projections"].values()

        assert money["fields"]["doubled"]["computed"] is True
        assert view["projection"]["fields"]["owed"]["computed"] is True

    def test_the_schema_accepts_true_and_refuses_false(self, ledger_ir, fields):
        jsonschema.validate(ledger_ir, load_schema())

        for name in ("total", "tags", "balance"):
            fields[name]["computed"] = False
            with pytest.raises(jsonschema.ValidationError):
                jsonschema.validate(ledger_ir, load_schema())
            fields[name]["computed"] = True
