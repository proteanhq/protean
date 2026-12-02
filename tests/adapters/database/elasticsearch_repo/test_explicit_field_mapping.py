from datetime import datetime

import pytest
from elasticsearch.dsl import Text

from protean.core.aggregate import BaseAggregate
from protean.core.database_model import BaseDatabaseModel
from protean.core.value_object import BaseValueObject
from protean.fields import (
    Boolean,
    Date,
    DateTime,
    Dict,
    Float,
    Integer,
    List,
    String,
    ValueObject,
    ValueObjectList,
)
from tests.shared import provider_adapter


class MappedAggregate(BaseAggregate):
    """An aggregate with one field of each type the Elasticsearch mapping covers."""

    name: String(max_length=100, required=True)
    description: String(max_length=500)
    age: Integer()
    score: Float()
    is_active: Boolean(default=True)
    created_at: DateTime(default=datetime.now)
    birth_date: Date()
    tags: List()
    metadata: Dict()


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


class Address(BaseValueObject):
    street: String(max_length=200)
    city: String(max_length=100)


class Tag(BaseValueObject):
    label: String(max_length=50)


class AggregateWithVO(BaseAggregate):
    name: String(max_length=100, required=True)
    address = ValueObject(Address)
    tags = ValueObjectList(content_type=ValueObject(value_object_cls=Tag))


class PartialCustomModel(BaseDatabaseModel):
    """A model that maps only ``name`` and leaves the rest to the automatic mapping."""

    name = Text(analyzer="standard")


@pytest.mark.elasticsearch
class TestShadowAndReferenceFieldMapping:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(AggregateWithVO)
        test_domain.register(Address, part_of=AggregateWithVO)
        test_domain.register(Tag, part_of=AggregateWithVO)
        test_domain.init(traverse=False)

    def test_shadow_fields_mapped_from_value_object(self, test_domain):
        props = _get_mapping_props(test_domain, AggregateWithVO)

        assert props["address_street"]["type"] == "keyword"
        assert props["address_city"]["type"] == "keyword"

    def test_value_object_list_mapped_as_nested(self, test_domain):
        props = _get_mapping_props(test_domain, AggregateWithVO)

        assert props["tags"]["type"] == "nested"


@pytest.mark.elasticsearch
class TestCustomModelAutoFillsGaps:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(MappedAggregate)
        test_domain.register_database_model(PartialCustomModel, part_of=MappedAggregate)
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
        test_domain.register_database_model(PartialCustomModel, part_of=MappedAggregate)
        test_domain.init(traverse=False)

    def test_settings_applied_to_decorated_model(self, test_domain):
        model_cls = test_domain.repository_for(MappedAggregate)._database_model

        assert model_cls._index._settings == {"number_of_shards": 3}


@pytest.mark.elasticsearch
class TestAutoIncrementFieldMapping:
    def test_increment_field_mapped_as_integer(self, test_domain):
        from protean.adapters.database.elasticsearch import _es_field_mapping_for
        from protean.fields.resolved import ResolvedField

        field = ResolvedField.__new__(ResolvedField)
        field.identifier = False
        field.increment = True

        es_field = _es_field_mapping_for(field)
        assert es_field.name == "integer"
