"""Tests for IRBuilder field extraction."""

import typing
from datetime import UTC, date, datetime
from decimal import Decimal as PyDecimal
from enum import Enum

import pytest

from protean import Domain
from protean.fields import ValueObject as VOField
from protean.fields.basic import ValueObjectList
from protean.fields.simple import Date, DateTime, Decimal, Float, Integer, String
from protean.ir.builder import IRBuilder

from .elements import (
    build_database_model_domain,
    build_extended_field_test_domain,
    build_field_test_domain,
    build_status_field_domain,
    build_via_and_min_length_domain,
)


@pytest.fixture
def product_fields():
    """Return extracted fields for the Product aggregate."""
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
    """Verify each field kind is correctly identified."""

    def test_standard_string(self, product_fields):
        f = product_fields["name"]
        assert f["kind"] == "standard"
        assert f["type"] == "String"

    def test_text_field(self, product_fields):
        f = product_fields["description"]
        assert f["kind"] == "text"
        assert f["type"] == "Text"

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
        assert f["kind"] == "identifier"
        assert f["type"] == "Identifier"

    def test_auto_field(self, product_fields):
        f = product_fields["id"]
        assert f["kind"] == "auto"
        assert f["type"] == "Auto"

    def test_list_field(self, product_fields):
        f = product_fields["tags"]
        assert f["kind"] == "list"
        assert f["type"] == "List"

    def test_dict_field(self, product_fields):
        f = product_fields["metadata_field"]
        assert f["kind"] == "dict"
        assert f["type"] == "Dict"

    def test_dict_of_value_objects_field(self, product_fields):
        # A typed Dict(value_type=ValueObject(...)) is a dict whose IR entry
        # carries the value object's name as its content_type and its FQN as
        # its target.
        f = product_fields["address_book"]
        assert f["kind"] == "dict"
        assert f["type"] == "Dict"
        assert f["content_type"] == "Address"
        assert f["target"] == "tests.ir.elements.Address"

    def test_untyped_dict_field_has_no_content_type_or_target(self, product_fields):
        f = product_fields["metadata_field"]
        assert f["kind"] == "dict"
        assert "content_type" not in f
        assert "target" not in f

    def test_value_object_field(self, product_fields):
        f = product_fields["shipping_address"]
        assert f["kind"] == "value_object"
        assert "target" in f

    def test_has_many_field(self, product_fields):
        f = product_fields["variants"]
        assert f["kind"] == "has_many"
        assert "target" in f


@pytest.mark.no_test_domain
class TestSparseRepresentation:
    """Verify only non-default attributes are emitted."""

    def test_required_only_when_true(self, product_fields):
        assert product_fields["name"].get("required") is True
        assert "required" not in product_fields["price"]

    def test_identifier_only_when_true(self, product_fields):
        assert product_fields["id"].get("identifier") is True
        assert "identifier" not in product_fields["name"]

    def test_unique_not_duplicated_for_identifier(self, product_fields):
        # identifier implies unique — unique should not appear separately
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

    def test_sanitize_absent_for_an_unset_string_or_text(self, product_fields):
        # An unset String/Text field carries no IR marker: whether it sanitizes
        # is resolved from the domain default at validation time, not declared on
        # the field. This guards against a regression that emitted the marker for
        # anything but an explicit ``sanitize=True`` (e.g. ``is not False``).
        assert "sanitize" not in product_fields["description"]  # unset Text

    def test_sanitize_absent_for_an_explicit_false_string(self):
        domain = Domain(name="ExplicitFalseSanitize", root_path=".")

        @domain.aggregate
        class Note:
            body = String(max_length=200, sanitize=False)

        domain.init(traverse=False)
        fields = IRBuilder(domain)._extract_fields(Note)
        # An explicit ``sanitize=False`` records no IR marker either: only
        # ``sanitize=True`` is the declared, marker-worthy intent.
        assert "sanitize" not in fields["body"]


@pytest.mark.no_test_domain
class TestDefaultSerialization:
    """Verify default values are serialized correctly."""

    def test_literal_default(self, product_fields):
        assert product_fields["is_active"]["default"] is True

    def test_numeric_default(self, product_fields):
        assert product_fields["score"]["default"] == 0.0

    def test_no_default_omits_key(self, product_fields):
        # name has no default
        assert "default" not in product_fields["name"]


@pytest.mark.no_test_domain
class TestChoices:
    """Verify choices are extracted as sorted lists."""

    def test_choices_present(self, product_fields):
        assert "choices" in product_fields["status"]
        assert product_fields["status"]["choices"] == [
            "ACTIVE",
            "ARCHIVED",
            "INACTIVE",
        ]


@pytest.mark.no_test_domain
class TestContentType:
    """Verify content_type for List fields."""

    def test_list_content_type(self, product_fields):
        assert product_fields["tags"].get("content_type") == "String"


@pytest.mark.no_test_domain
class TestFieldsSorted:
    """Verify field dict keys are sorted alphabetically."""

    def test_keys_sorted(self, product_fields):
        for name, field_dict in product_fields.items():
            keys = list(field_dict.keys())
            assert keys == sorted(keys), f"Keys not sorted for field '{name}': {keys}"

    def test_field_names_sorted(self, product_fields):
        names = list(product_fields.keys())
        assert names == sorted(names)


# ---------------------------------------------------------------------------
# Extended field tests — HasOne, callable default, description
# ---------------------------------------------------------------------------


@pytest.fixture
def catalog_fields():
    """Return extracted fields for the Catalog aggregate."""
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
    """Verify HasOne field extraction."""

    def test_has_one_kind(self, catalog_fields):
        f = catalog_fields["featured"]
        assert f["kind"] == "has_one"

    def test_has_one_target(self, catalog_fields):
        f = catalog_fields["featured"]
        assert "target" in f
        assert "FeaturedItem" in f["target"]


@pytest.mark.no_test_domain
class TestCallableDefault:
    """Verify callable defaults serialize as '<callable>'."""

    def test_callable_default_is_string(self, catalog_fields):
        f = catalog_fields["items_cache"]
        assert f["default"] == "<callable>"


@pytest.mark.no_test_domain
class TestFieldDescription:
    """Verify description attribute extraction."""

    def test_description_present(self, catalog_fields):
        f = catalog_fields["name"]
        assert f["description"] == "Catalog name"

    def test_description_absent_when_not_set(self, catalog_fields):
        f = catalog_fields["items_cache"]
        assert "description" not in f


# ---------------------------------------------------------------------------
# Status field IR extraction tests
# ---------------------------------------------------------------------------


@pytest.fixture
def status_fields():
    """Return extracted fields for the Order aggregate with Status fields."""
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
    """Verify Status field kind, type, and transitions in IR."""

    def test_status_kind(self, status_fields):
        f = status_fields["status"]
        assert f["kind"] == "status"

    def test_status_type(self, status_fields):
        f = status_fields["status"]
        assert f["type"] == "Status"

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
        """Status field without transitions should not have transitions key."""
        f = status_fields["category"]
        assert f["kind"] == "status"
        assert f["type"] == "Status"
        assert "transitions" not in f

    def test_status_default(self, status_fields):
        f = status_fields["status"]
        assert f["default"] == "DRAFT"


# ---------------------------------------------------------------------------
# Via attribute and min_length tests
# ---------------------------------------------------------------------------


@pytest.fixture
def author_fields():
    """Return extracted fields for the Author aggregate."""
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
    """Verify HasOne via attribute extraction."""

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
    """Verify min_length attribute extraction."""

    def test_min_length_present(self, author_fields):
        f = author_fields["name"]
        assert f["min_length"] == 3

    def test_min_length_absent_when_not_set(self, author_fields):
        f = author_fields["bio"]
        assert "min_length" not in f


# ---------------------------------------------------------------------------
# Reference field and HasMany via tests
# ---------------------------------------------------------------------------


@pytest.fixture
def customer_fields():
    """Return extracted fields for the Customer aggregate (has HasMany with via)."""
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
    """Return extracted fields for the Order entity (has auto-generated Reference)."""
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
    """Verify Reference field extraction including linked_attribute and auto_generated."""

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
    """Verify HasMany via attribute extraction."""

    def test_has_many_via_present(self, customer_fields):
        f = customer_fields["orders"]
        assert f["kind"] == "has_many"
        assert f["via"] == "customer_id"

    def test_has_many_via_absent_when_not_set(self, author_fields):
        f = author_fields["books"]
        assert f["kind"] == "has_many"
        assert "via" not in f


# ---------------------------------------------------------------------------
# Fields read from the built IR: value object lists, required value objects,
# unique fields and value bounds
# ---------------------------------------------------------------------------


def _aggregate_fields(ir: dict, name: str) -> dict:
    """Return the field dicts of the aggregate called ``name`` in the IR."""
    cluster = next(c for c in ir["clusters"].values() if c["aggregate"]["name"] == name)
    return cluster["aggregate"]["fields"]


@pytest.mark.no_test_domain
class TestValueObjectListField:
    """Verify ValueObjectList fields are extracted with their element type."""

    @pytest.fixture(autouse=True)
    def setup(self):
        domain = Domain(name="VOListTest", root_path=".")

        @domain.value_object
        class Tag:
            label = String(max_length=50, required=True)

        @domain.aggregate
        class Article:
            title = String(max_length=200, required=True)
            tags = ValueObjectList(VOField(Tag))
            scores = ValueObjectList(content_type=float)

        domain.init(traverse=False)
        self.tag_fqn = f"{Tag.__module__}.{Tag.__qualname__}"
        self.article_fields = _aggregate_fields(IRBuilder(domain).build(), "Article")

    def test_value_object_list_targets_its_value_object(self):
        """A list of value objects has kind value_object_list and targets the VO."""
        assert self.article_fields["tags"] == {
            "kind": "value_object_list",
            "target": self.tag_fqn,
        }

    def test_scalar_value_object_list_targets_its_python_type(self):
        """A ValueObjectList of a scalar type targets the Python type's FQN."""
        assert self.article_fields["scores"] == {
            "kind": "value_object_list",
            "target": "builtins.float",
        }


@pytest.mark.no_test_domain
class TestRequiredValueObjectField:
    """Verify a required ValueObject field is marked required in the IR."""

    @pytest.fixture(autouse=True)
    def setup(self):
        domain = Domain(name="ReqVOTest", root_path=".")

        @domain.value_object
        class Email:
            address = String(max_length=255, required=True)

        @domain.aggregate
        class User:
            name = String(max_length=100, required=True)
            email = VOField(Email, required=True)

        domain.init(traverse=False)
        self.email_fqn = f"{Email.__module__}.{Email.__qualname__}"
        self.user_fields = _aggregate_fields(IRBuilder(domain).build(), "User")

    def test_required_value_object_field_is_marked_required(self):
        """A ValueObject field declared required=True carries required: True."""
        assert self.user_fields["email"]["required"] is True

    def test_required_value_object_field_keeps_value_object_kind(self):
        """Marking a ValueObject field required keeps its kind and target."""
        assert self.user_fields["email"]["kind"] == "value_object"
        assert self.user_fields["email"]["target"] == self.email_fqn


@pytest.mark.no_test_domain
class TestUniqueNonIdentifierField:
    """Verify unique=True on a non-identifier field is recorded in the IR."""

    def test_unique_non_identifier_field_is_marked_unique(self):
        """A non-identifier field declared unique=True carries unique: True."""
        domain = Domain(name="UniqueTest", root_path=".")

        @domain.aggregate
        class Product:
            name = String(max_length=100, required=True)
            sku = String(max_length=50, unique=True)

        domain.init(traverse=False)
        fields = _aggregate_fields(IRBuilder(domain).build(), "Product")
        assert fields["sku"]["unique"] is True


@pytest.mark.no_test_domain
class TestMaxValueField:
    """Verify max_value is extracted from a numeric field."""

    def test_max_value_is_recorded(self):
        """A field declared with max_value=100 carries max_value: 100."""
        domain = Domain(name="MaxValTest", root_path=".")

        @domain.aggregate
        class Rating:
            score = Integer(min_value=0, max_value=100)

        domain.init(traverse=False)
        fields = _aggregate_fields(IRBuilder(domain).build(), "Rating")
        assert fields["score"]["max_value"] == 100


class _EvenNumber(Enum):
    TEN = 10
    TWO = 2
    FOUR = 4


def _choices_ir(**fields) -> dict:
    """Build the IR of one aggregate with ``fields`` and return its field dicts."""
    domain = Domain(name="ChoicesTest", root_path=".")
    aggregate_cls = type("Gauge", (), fields)
    domain.aggregate(aggregate_cls)
    domain.init(traverse=False)
    return _aggregate_fields(IRBuilder(domain).build(), "Gauge")


@pytest.mark.no_test_domain
class TestChoicesKeepTheirType:
    """Verify list choices keep their type and sort by value."""

    def test_integer_list_choices_stay_integers_in_numeric_order(self):
        choices = _choices_ir(size=Integer(choices=[10, 2, 4]))["size"]["choices"]
        assert choices == [2, 4, 10]
        assert all(type(c) is int for c in choices)

    def test_float_list_choices_stay_floats_in_numeric_order(self):
        choices = _choices_ir(ratio=Float(choices=[1.5, 0.5]))["ratio"]["choices"]
        assert choices == [0.5, 1.5]
        assert all(type(c) is float for c in choices)

    def test_integer_list_and_enum_choices_give_the_same_entry(self):
        fields = _choices_ir(
            from_list=Integer(choices=[2, 4, 10]),
            from_enum=Integer(choices=_EvenNumber),
        )
        assert fields["from_list"]["choices"] == [2, 4, 10]
        assert fields["from_list"]["choices"] == fields["from_enum"]["choices"]

    def test_string_list_choices_sort_alphabetically(self):
        choices = _choices_ir(tag=String(choices=["b", "a", "c"]))["tag"]["choices"]
        assert choices == ["a", "b", "c"]

    def test_tuple_choices_are_accepted(self):
        choices = _choices_ir(size=Integer(choices=(4, 2)))["size"]["choices"]
        assert choices == [2, 4]


@pytest.mark.no_test_domain
class TestMixedTypeChoices:
    """Verify choices of mixed types build and sort the same on every build."""

    def test_mixed_choices_sort_by_type_name_then_value(self):
        choices = _choices_ir(code=String(choices=["a", 3, "b", 1]))["code"]["choices"]
        assert choices == [1, 3, "a", "b"]

    def test_mixed_choices_sort_the_same_whatever_the_input_order(self):
        first = _choices_ir(code=String(choices=[1, "a"]))["code"]["choices"]
        second = _choices_ir(code=String(choices=["a", 1]))["code"]["choices"]
        assert first == second == [1, "a"]

    def test_ints_and_floats_sort_by_value(self):
        choices = _choices_ir(ratio=Float(choices=[1, 2.5, 0.5]))["ratio"]["choices"]
        assert choices == [0.5, 1, 2.5]

    def test_equal_values_of_different_types_sort_by_type_name(self):
        first = _choices_ir(flag=Integer(choices=[True, 1]))["flag"]
        second = _choices_ir(flag=Integer(choices=[1, True]))["flag"]
        assert first == second
        assert first["type"] == "Integer"
        assert [type(c) for c in first["choices"]] == [bool, int]


@pytest.mark.no_test_domain
class TestChoicesInJsonForm:
    """Verify choices JSON cannot encode are written in their JSON form."""

    def test_decimal_choices_are_decimal_strings_in_numeric_order(self):
        choices = _choices_ir(
            price=Decimal(choices=[PyDecimal("10.50"), PyDecimal("2.5")])
        )["price"]["choices"]
        assert choices == ["2.5", "10.50"]

    def test_date_choices_are_iso_strings_in_date_order(self):
        choices = _choices_ir(day=Date(choices=[date(2021, 1, 1), date(2020, 6, 1)]))[
            "day"
        ]["choices"]
        assert choices == ["2020-06-01", "2021-01-01"]

    def test_datetime_choices_are_iso_strings(self):
        choices = _choices_ir(at=DateTime(choices=[datetime(2020, 1, 1, 9, 30)]))["at"][
            "choices"
        ]
        assert choices == ["2020-01-01T09:30:00"]

    def test_naive_and_aware_datetime_choices_sort_naive_first(self):
        naive = datetime(2020, 1, 1, 9, 30)
        aware = datetime(2020, 1, 1, 9, 30, tzinfo=UTC)
        first = _choices_ir(at=DateTime(choices=[aware, naive]))["at"]["choices"]
        second = _choices_ir(at=DateTime(choices=[naive, aware]))["at"]["choices"]
        assert first == second == ["2020-01-01T09:30:00", "2020-01-01T09:30:00+00:00"]

    def test_enum_members_in_a_list_are_written_as_their_values(self):
        choices = _choices_ir(size=Integer(choices=[_EvenNumber.TEN, _EvenNumber.TWO]))[
            "size"
        ]["choices"]
        assert choices == [2, 10]

    def test_nan_choice_is_written_as_a_string(self):
        choices = _choices_ir(ratio=Float(choices=[1.0, float("nan"), 0.5]))["ratio"][
            "choices"
        ]
        assert choices == [0.5, 1.0, "nan"]

    def test_none_choice_is_written_as_a_string(self):
        choices = _choices_ir(tag=String(choices=["b", None, "a"]))["tag"]["choices"]
        assert choices == ["None", "a", "b"]


@pytest.mark.no_test_domain
class TestChoicesFieldType:
    """Verify the IR type of a numeric field with choices."""

    def test_float_field_with_an_integer_first_choice_is_a_float(self):
        entry = _choices_ir(ratio=Float(choices=[1, 0.5]))["ratio"]
        assert entry["type"] == "Float"

    def test_float_type_does_not_depend_on_the_choice_order(self):
        first = _choices_ir(ratio=Float(choices=[1, 0.5]))["ratio"]
        second = _choices_ir(ratio=Float(choices=[0.5, 1]))["ratio"]
        assert first == second

    def test_empty_literal_is_a_string(self):
        assert IRBuilder._unwrap_type(typing.Literal[()]) is str
