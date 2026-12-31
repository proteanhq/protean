"""``protean.fields`` exports the annotation form and no type-named function."""

import datetime
import importlib.util

import pytest

import protean.fields
from protean.fields import FieldSpec, auto, basic, field

pytestmark = pytest.mark.no_test_domain

REMOVED = [
    "String",
    "Text",
    "Integer",
    "Float",
    "Decimal",
    "Boolean",
    "Date",
    "DateTime",
    "List",
    "Dict",
    "Status",
    "Auto",
    "Identifier",
    "HasMany",
    "HasOne",
    "Reference",
    "Field",
    "FieldBase",
]


@pytest.mark.parametrize("name", REMOVED)
def test_importing_a_removed_name_raises(name):
    with pytest.raises(ImportError, match=f"cannot import name '{name}'"):
        exec(f"from protean.fields import {name}", {})

    assert name not in dir(protean.fields)
    assert name not in protean.fields.__all__


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("association", "HasMany"),
        ("association", "HasOne"),
        ("association", "Reference"),
        ("base", "Field"),
        ("base", "FieldBase"),
    ],
)
def test_the_defining_module_holds_no_public_descriptor(module, name):
    with pytest.raises(ImportError, match=f"cannot import name '{name}'"):
        exec(f"from protean.fields.{module} import {name}", {})


def test_the_public_names_are_the_annotation_form():
    assert protean.fields.__all__ == [
        "FieldSpec",
        "ResolvedField",
        "ValueObjectList",
        "auto",
        "computed",
        "field",
        "timestamp",
        "validators",
    ]


@pytest.mark.parametrize("module", ["simple", "containers"])
def test_the_module_of_the_field_functions_is_gone(module):
    assert importlib.util.find_spec("protean.fields.spec") is not None
    assert importlib.util.find_spec(f"protean.fields.{module}") is None


def test_auto_is_defined_beside_field():
    assert auto.__module__ == field.__module__ == "protean.fields.spec"


def test_a_star_import_of_basic_binds_the_value_object_list():
    namespace: dict[str, object] = {}
    exec("from protean.fields.basic import *", namespace)
    namespace.pop("__builtins__")

    assert namespace == {"ValueObjectList": basic.ValueObjectList}


@pytest.mark.parametrize("option", ["auto_now", "auto_now_add"])
def test_field_refuses_the_removed_time_options(option):
    with pytest.raises(TypeError, match=rf"'{option}'"):
        field(**{option: True})
    with pytest.raises(TypeError, match=rf"'{option}'"):
        FieldSpec(datetime.datetime, **{option: True})
