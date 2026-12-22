"""JSON Schema ``$defs`` keys are the referenced element's fully qualified name.

Two value objects can share a short name in different packages, such as
``billing.Address`` and ``shipping.Address``. Each one keeps its own ``$defs``
entry, and each ``$ref`` points at the entry for its own target (#2038).
"""

from typing import Any

import jsonschema
import pytest

from protean.ir.generators.schema import generate_element_schema

pytestmark = pytest.mark.no_test_domain

BILLING = "billing.Address"
SHIPPING = "shipping.Address"
CONTACT = "sales.Contact"


def _flat() -> dict[str, dict[str, Any]]:
    return {
        BILLING: {
            "name": "Address",
            "fields": {"iban": {"kind": "standard", "type": "String"}},
        },
        SHIPPING: {
            "name": "Address",
            "fields": {"city": {"kind": "standard", "type": "String"}},
        },
        CONTACT: {
            "name": "Contact",
            "fields": {"address": {"kind": "value_object", "target": BILLING}},
        },
    }


def _order(fields: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {"name": "Order", "fields": fields}


def _ref_of(prop: dict[str, Any], kind: str) -> str:
    schema = prop["anyOf"][0] if "anyOf" in prop else prop
    if kind in ("value_object", "has_one"):
        return schema["$ref"]
    if kind in ("has_many", "value_object_list", "value_object_set"):
        return schema["items"]["$ref"]
    return schema["additionalProperties"]["$ref"]


def _all_refs(node: Any) -> list[str]:
    if isinstance(node, dict):
        found = [node["$ref"]] if "$ref" in node else []
        for value in node.values():
            found.extend(_all_refs(value))
        return found
    if isinstance(node, list):
        return [ref for item in node for ref in _all_refs(item)]
    return []


def _assert_refs_resolve(schema: dict[str, Any]) -> None:
    refs = _all_refs(schema)
    assert refs
    for ref in refs:
        assert ref.startswith("#/$defs/")
        assert ref.removeprefix("#/$defs/") in schema["$defs"]


class TestSameShortNameInTwoPackages:
    @pytest.fixture
    def schema(self) -> dict[str, Any]:
        order = _order(
            {
                "billing": {"kind": "value_object", "target": BILLING},
                "shipping": {"kind": "value_object", "target": SHIPPING},
                "book": {"kind": "value_object_dict", "target": BILLING},
            }
        )
        return generate_element_schema(order, all_elements=_flat())

    def test_each_target_has_its_own_def(self, schema):
        defs = schema["$defs"]
        assert set(defs) == {BILLING, SHIPPING}
        assert set(defs[BILLING]["properties"]) == {"iban"}
        assert set(defs[SHIPPING]["properties"]) == {"city"}

    def test_each_ref_points_at_its_own_target(self, schema):
        props = schema["properties"]
        assert _ref_of(props["billing"], "value_object") == f"#/$defs/{BILLING}"
        assert _ref_of(props["shipping"], "value_object") == f"#/$defs/{SHIPPING}"
        assert _ref_of(props["book"], "value_object_dict") == f"#/$defs/{BILLING}"

    def test_no_short_name_key_and_every_ref_resolves(self, schema):
        assert "Address" not in schema["$defs"]
        _assert_refs_resolve(schema)

    def test_billing_payload_validates_against_the_billing_def(self, schema):
        jsonschema.validate(
            {"billing": {"iban": "DE00"}, "book": {"home": {"iban": "DE01"}}},
            schema,
        )
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({"billing": {"iban": 42}}, schema)


class TestNestedReference:
    def test_nested_ref_uses_the_nested_targets_fqn(self):
        order = _order(
            {
                "contact": {"kind": "value_object", "target": CONTACT},
                "shipping": {"kind": "value_object", "target": SHIPPING},
            }
        )
        schema = generate_element_schema(order, all_elements=_flat())

        defs = schema["$defs"]
        assert set(defs) == {CONTACT, BILLING, SHIPPING}
        address = defs[CONTACT]["properties"]["address"]
        assert _ref_of(address, "value_object") == f"#/$defs/{BILLING}"
        assert _ref_of(schema["properties"]["shipping"], "value_object") == (
            f"#/$defs/{SHIPPING}"
        )
        assert "Address" not in defs
        _assert_refs_resolve(schema)


@pytest.mark.parametrize(
    "kind",
    [
        "value_object",
        "has_one",
        "has_many",
        "value_object_list",
        "value_object_set",
        "value_object_dict",
    ],
)
def test_every_reference_kind_keys_its_target_by_fqn(kind):
    order = _order(
        {
            "billing": {"kind": "value_object", "target": BILLING},
            "shipping": {"kind": kind, "target": SHIPPING},
        }
    )
    schema = generate_element_schema(order, all_elements=_flat())

    assert set(schema["$defs"]) == {BILLING, SHIPPING}
    props = schema["properties"]
    assert _ref_of(props["billing"], "value_object") == f"#/$defs/{BILLING}"
    assert _ref_of(props["shipping"], kind) == f"#/$defs/{SHIPPING}"
    _assert_refs_resolve(schema)


def test_one_target_from_two_fields_has_one_def():
    order = _order(
        {
            "home": {"kind": "value_object", "target": BILLING},
            "book": {"kind": "value_object_dict", "target": BILLING},
        }
    )
    schema = generate_element_schema(order, all_elements=_flat())

    assert list(schema["$defs"]) == [BILLING]
    props = schema["properties"]
    assert _ref_of(props["home"], "value_object") == f"#/$defs/{BILLING}"
    assert _ref_of(props["book"], "value_object_dict") == f"#/$defs/{BILLING}"


def test_target_missing_from_the_index_keys_its_minimal_def_by_fqn():
    order = _order(
        {
            "billing": {"kind": "value_object", "target": BILLING},
            "shipping": {"kind": "value_object", "target": SHIPPING},
        }
    )
    schema = generate_element_schema(order, all_elements={})

    assert schema["$defs"] == {
        BILLING: {"type": "object"},
        SHIPPING: {"type": "object"},
    }
    _assert_refs_resolve(schema)


def _payload(kind: str, address: dict[str, Any]) -> Any:
    if kind == "has_many":
        return [address]
    if kind == "value_object_dict":
        return {"main": address}
    return address


@pytest.mark.parametrize(
    "target, ref",
    [
        ("billing/legacy.Address", "#/$defs/billing~1legacy.Address"),
        ("billing~legacy.Address", "#/$defs/billing~0legacy.Address"),
        ("billing%legacy.Address", "#/$defs/billing%25legacy.Address"),
    ],
)
@pytest.mark.parametrize("kind", ["value_object", "has_many", "value_object_dict"])
def test_ref_escapes_the_fqn_and_the_def_key_stays_raw(target, ref, kind):
    flat = {
        target: {
            "name": "Address",
            "fields": {"iban": {"kind": "standard", "type": "String"}},
        }
    }
    schema = generate_element_schema(
        _order({"home": {"kind": kind, "target": target}}), all_elements=flat
    )

    assert list(schema["$defs"]) == [target]
    assert _ref_of(schema["properties"]["home"], kind) == ref

    jsonschema.validate({"home": _payload(kind, {"iban": "DE00"})}, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"home": _payload(kind, {"iban": 42})}, schema)
