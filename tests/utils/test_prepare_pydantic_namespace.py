from typing import Annotated
from uuid import UUID

from pydantic import Field as PydanticField

from protean import Entity
from protean.fields.spec import FieldSpec
from protean.utils import _prepare_pydantic_namespace


class TestPrepareNamespaceIdentifierDetection:
    def test_fieldspec_identifier_in_namespace(self):
        spec = FieldSpec(str, identifier=True)
        new_dict = {
            "my_id": spec,
            "__annotations__": {},
        }
        _prepare_pydantic_namespace(new_dict, Entity, {}, "Item")
        assert "id" not in new_dict.get("__annotations__", {}) or "id" not in new_dict

    def test_fieldspec_identifier_in_annotations(self):
        spec = FieldSpec(str, identifier=True)
        new_dict = {
            "__annotations__": {"my_id": spec},
        }
        _prepare_pydantic_namespace(new_dict, Entity, {}, "Item")
        annots = new_dict["__annotations__"]
        assert "id" not in annots or not isinstance(
            annots.get("id"), (type(str | int | UUID),)
        )

    def test_string_annotation_double_quote_identifier(self):
        new_dict = {
            "__annotations__": {
                "my_id": 'Annotated[str, Field(json_schema_extra={"identifier": True})]'
            },
        }
        _prepare_pydantic_namespace(new_dict, Entity, {}, "Item")
        annots = new_dict["__annotations__"]
        assert "id" not in annots

    def test_string_annotation_single_quote_identifier(self):
        new_dict = {
            "__annotations__": {
                "my_id": "Annotated[str, Field(json_schema_extra={'identifier': True})]"
            },
        }
        _prepare_pydantic_namespace(new_dict, Entity, {}, "Item")
        annots = new_dict["__annotations__"]
        assert "id" not in annots

    def test_annotated_field_info_identifier(self):
        field = PydanticField(json_schema_extra={"identifier": True})
        annot = Annotated[str, field]
        new_dict = {
            "__annotations__": {"my_id": annot},
        }
        _prepare_pydantic_namespace(new_dict, Entity, {}, "Item")
        annots = new_dict["__annotations__"]
        assert "id" not in annots

    def test_direct_field_info_default_identifier(self):
        field_info = PydanticField(json_schema_extra={"identifier": True})
        new_dict = {
            "__annotations__": {"my_id": str},
            "my_id": field_info,
        }
        _prepare_pydantic_namespace(new_dict, Entity, {}, "Item")
        annots = new_dict["__annotations__"]
        assert "id" not in annots

    def test_no_identifier_injects_auto_id(self):
        new_dict = {
            "__annotations__": {"name": str},
        }
        _prepare_pydantic_namespace(new_dict, Entity, {}, "Item")
        annots = new_dict["__annotations__"]
        assert "id" in annots
        assert "id" in new_dict

    def test_auto_add_id_field_false_skips_injection(self):
        new_dict = {
            "__annotations__": {"name": str},
        }
        _prepare_pydantic_namespace(
            new_dict, Entity, {"auto_add_id_field": False}, "Item"
        )
        annots = new_dict["__annotations__"]
        assert "id" not in annots

    def test_private_fields_skipped_in_namespace_scan(self):
        spec = FieldSpec(str, identifier=True)
        new_dict = {
            "_private": spec,
            "__annotations__": {"_private_annot": spec},
        }
        _prepare_pydantic_namespace(new_dict, Entity, {}, "Item")
        # The scan skips ``_private`` and ``_private_annot``, so
        # ``_prepare_pydantic_namespace`` adds an ``id`` field.
        annots = new_dict["__annotations__"]
        assert "id" in annots
