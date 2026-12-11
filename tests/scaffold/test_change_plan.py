import pytest
from jsonschema import ValidationError, validate

from protean.scaffold import (
    OWNERSHIP_GENERATED,
    OWNERSHIP_HAND_OWNED,
    PLAN_VERSION,
    SCHEMA_VERSION,
    ChangePlan,
    ConfigOperation,
    CreateFileOperation,
    EditFileOperation,
    load_schema,
)

pytestmark = pytest.mark.no_test_domain


@pytest.fixture(scope="module")
def schema():
    return load_schema()


def _sample_plan() -> ChangePlan:
    return ChangePlan(
        operations=(
            CreateFileOperation(path="app/domain.py", content="line1\nline2\n"),
            EditFileOperation(
                path="app/config.py",
                diff="--- a/app/config.py\n+++ b/app/config.py\n@@ -1 +1 @@\n-x\n+y\n",
            ),
            ConfigOperation(
                key_path=("databases", "default", "provider"),
                value="postgresql",
                operation="set",
            ),
        ),
        description="A mixed plan",
    )


def test_create_operation_round_trips_through_a_plan():
    plan = ChangePlan(operations=(CreateFileOperation(path="a.py", content="body"),))
    assert ChangePlan.from_dict(plan.to_dict()) == plan
    assert ChangePlan.from_json(plan.to_json()) == plan


def test_edit_operation_round_trips_through_a_plan():
    plan = ChangePlan(operations=(EditFileOperation(path="a.py", diff="@@ diff @@"),))
    assert ChangePlan.from_dict(plan.to_dict()) == plan
    assert ChangePlan.from_json(plan.to_json()) == plan


def test_config_operation_round_trips_through_a_plan():
    plan = ChangePlan(
        operations=(
            ConfigOperation(key_path=("a", "b"), value={"k": 1}, operation="merge"),
        )
    )
    assert ChangePlan.from_dict(plan.to_dict()) == plan
    assert ChangePlan.from_json(plan.to_json()) == plan


def test_full_plan_round_trips_and_preserves_order():
    plan = _sample_plan()

    restored = ChangePlan.from_json(plan.to_json())

    assert restored == plan
    assert [op.kind for op in restored.operations] == ["create", "edit", "config"]


def test_operation_kind_tags_are_set_on_serialization():
    plan = _sample_plan()
    kinds = [op["kind"] for op in plan.to_dict()["operations"]]
    assert kinds == ["create", "edit", "config"]


def test_serialized_plan_carries_the_version_marker():
    plan = _sample_plan()
    payload = plan.to_dict()
    assert payload["plan_version"] == SCHEMA_VERSION
    assert payload["plan_version"] == PLAN_VERSION


def test_empty_plan_round_trips():
    plan = ChangePlan()
    assert plan.to_dict()["operations"] == []
    assert ChangePlan.from_json(plan.to_json()) == plan


def test_to_json_emits_keys_in_sorted_order():
    # Plans are previewed and diffed, so their JSON must not depend on the order in
    # which a producer inserted keys.
    plan = ChangePlan(
        operations=(
            ConfigOperation(key_path=("a",), value={"z": 1, "a": 2}, operation="merge"),
        ),
        description="d",
    )

    payload = plan.to_json()

    assert payload.index('"description"') < payload.index('"operations"')
    assert payload.index('"operations"') < payload.index('"plan_version"')
    assert '{"a": 2, "z": 1}' in payload


def test_to_json_is_stable_across_differently_ordered_equal_plans():
    left = ChangePlan(
        operations=(ConfigOperation(key_path=("a",), value={"x": 1, "y": 2}),)
    )
    right = ChangePlan(
        operations=(ConfigOperation(key_path=("a",), value={"y": 2, "x": 1}),)
    )
    assert left.to_json() == right.to_json()


def test_description_is_omitted_when_absent():
    plan = ChangePlan(operations=(CreateFileOperation(path="a.py", content="x"),))
    assert "description" not in plan.to_dict()


def test_config_key_path_stays_an_ordered_tuple_through_round_trip():
    op = ConfigOperation(key_path=("databases", "default", "provider"), value="pg")
    restored = ChangePlan.from_dict(ChangePlan(operations=(op,)).to_dict()).operations[
        0
    ]
    assert isinstance(restored, ConfigOperation)
    assert restored.key_path == ("databases", "default", "provider")
    assert isinstance(restored.key_path, tuple)


def test_config_operation_defaults_to_set():
    op = ConfigOperation(key_path=("a",), value=1)
    assert op.operation == "set"


def test_config_operation_rejects_an_unknown_mode():
    with pytest.raises(ValueError, match="Invalid config operation"):
        ConfigOperation(key_path=("a",), value=1, operation="delete")


def test_config_value_may_be_falsy():
    # A config op requires ``value`` to be present, so a falsy value must survive the
    # round trip.
    for value in (None, False, 0, ""):
        plan = ChangePlan(operations=(ConfigOperation(key_path=("a",), value=value),))
        assert ChangePlan.from_json(plan.to_json()) == plan


def test_create_operation_defaults_to_hand_owned():
    # An op must opt in to being overwritten on a re-run, so a re-run keeps a file
    # with no stated ownership.
    op = CreateFileOperation(path="a.py", content="x")
    assert op.ownership == OWNERSHIP_HAND_OWNED


def test_create_operation_rejects_an_unknown_ownership():
    with pytest.raises(ValueError, match="Invalid ownership"):
        CreateFileOperation(path="a.py", content="x", ownership="everyone")


def test_ownership_survives_the_round_trip():
    for ownership in (OWNERSHIP_GENERATED, OWNERSHIP_HAND_OWNED):
        plan = ChangePlan(
            operations=(
                CreateFileOperation(path="a.py", content="x", ownership=ownership),
            )
        )
        restored = ChangePlan.from_json(plan.to_json()).operations[0]
        assert isinstance(restored, CreateFileOperation)
        assert restored.ownership == ownership


def test_ownership_is_optional_on_the_wire_and_defaults_to_hand_owned(schema):
    # Plans written before the ``ownership`` field existed carry none. Such a plan must
    # still validate and parse.
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [{"kind": "create", "path": "a.py", "content": "x"}],
    }
    validate(instance=data, schema=schema)
    restored = ChangePlan.from_dict(data).operations[0]
    assert isinstance(restored, CreateFileOperation)
    assert restored.ownership == OWNERSHIP_HAND_OWNED


def test_from_dict_rejects_an_out_of_range_ownership():
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [
            {"kind": "create", "path": "a.py", "content": "x", "ownership": "nobody"}
        ],
    }
    with pytest.raises(ValueError, match="Invalid ownership"):
        ChangePlan.from_dict(data)


@pytest.mark.parametrize("bad", [1, None], ids=["int", "null"])
def test_from_dict_rejects_a_non_string_ownership(bad):
    # A JSON null is the likelier malformed value. A present value that is not a
    # string raises and gets no default.
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [
            {"kind": "create", "path": "a.py", "content": "x", "ownership": bad}
        ],
    }
    with pytest.raises(ValueError, match="field 'ownership' must be a string"):
        ChangePlan.from_dict(data)


def test_schema_rejects_an_out_of_range_ownership(schema):
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [
            {"kind": "create", "path": "a.py", "content": "x", "ownership": "nobody"}
        ],
    }
    with pytest.raises(ValidationError):
        validate(instance=data, schema=schema)


def test_schema_version_matches_plan_version():
    assert SCHEMA_VERSION == PLAN_VERSION


def test_schema_pins_plan_version_to_the_supported_version(schema):
    # The schema is versioned by path, so the const has to track PLAN_VERSION.
    assert schema["properties"]["plan_version"]["const"] == PLAN_VERSION


def test_schema_rejects_a_mismatched_plan_version(schema):
    # A plan for another version must fail validation, because this schema does not
    # describe it.
    data = _sample_plan().to_dict()
    data["plan_version"] = "9.9.9"
    with pytest.raises(ValidationError):
        validate(instance=data, schema=schema)


def test_serialized_plan_validates_against_the_schema(schema):
    validate(instance=_sample_plan().to_dict(), schema=schema)


@pytest.mark.parametrize(
    "operation",
    [
        pytest.param(CreateFileOperation(path="a.py", content="x"), id="create"),
        pytest.param(EditFileOperation(path="a.py", diff="@@ @@"), id="edit"),
        pytest.param(
            ConfigOperation(key_path=("a", "b"), value=1, operation="merge"),
            id="config",
        ),
    ],
)
def test_each_op_kind_validates_against_the_schema(operation, schema):
    validate(instance=ChangePlan(operations=(operation,)).to_dict(), schema=schema)


def test_from_dict_rejects_an_unknown_kind():
    data = {"plan_version": PLAN_VERSION, "operations": [{"kind": "rename"}]}
    with pytest.raises(ValueError, match="Unknown operation kind"):
        ChangePlan.from_dict(data)


@pytest.mark.parametrize(
    ("entry", "type_name"),
    [
        pytest.param(7, "int", id="int"),
        pytest.param("create", "str", id="str"),
        pytest.param(["create", "a.py"], "list", id="list"),
        pytest.param(None, "NoneType", id="null"),
    ],
)
def test_from_dict_rejects_a_non_object_operation_entry(entry, type_name):
    # ``from_dict`` promises ValueError on malformed input. The discriminator lookup on
    # a non-object entry would raise TypeError.
    data = {"plan_version": PLAN_VERSION, "operations": [entry]}
    with pytest.raises(ValueError, match=f"must be an object, got {type_name}"):
        ChangePlan.from_dict(data)


def test_from_dict_rejects_an_operation_without_a_kind():
    data = {"plan_version": PLAN_VERSION, "operations": [{"path": "a.py"}]}
    with pytest.raises(ValueError, match="missing its 'kind'"):
        ChangePlan.from_dict(data)


def test_from_dict_rejects_a_create_missing_content():
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [{"kind": "create", "path": "a.py"}],
    }
    with pytest.raises(ValueError, match="'content'"):
        ChangePlan.from_dict(data)


def test_from_dict_rejects_an_edit_missing_diff():
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [{"kind": "edit", "path": "a.py"}],
    }
    with pytest.raises(ValueError, match="'diff'"):
        ChangePlan.from_dict(data)


def test_from_dict_rejects_a_config_missing_key_path():
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [{"kind": "config", "value": 1, "operation": "set"}],
    }
    with pytest.raises(ValueError, match="missing required field 'key_path'"):
        ChangePlan.from_dict(data)


@pytest.mark.parametrize(
    ("op", "field"),
    [
        ({"kind": "create", "path": "a.py", "content": None}, "content"),
        ({"kind": "create", "path": 123, "content": "x"}, "path"),
        ({"kind": "edit", "path": "a.py", "diff": None}, "diff"),
    ],
)
def test_from_dict_rejects_a_non_string_field(op, field):
    # The schema types these fields as strings. A null or int value would otherwise
    # reach the preview renderer and raise AttributeError there.
    data = {"plan_version": PLAN_VERSION, "operations": [op]}
    with pytest.raises(ValueError, match=f"field {field!r} must be a string"):
        ChangePlan.from_dict(data)


def test_config_operation_is_optional_in_schema_and_from_dict(schema):
    # The dataclass defaults ``operation`` to ``"set"``, so the schema and
    # ``from_dict`` must both treat it as optional.
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [{"kind": "config", "key_path": ["a"], "value": 1}],
    }
    validate(instance=data, schema=schema)
    restored = ChangePlan.from_dict(data).operations[0]
    assert isinstance(restored, ConfigOperation)
    assert restored.operation == "set"


def test_from_dict_rejects_a_config_missing_value():
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [{"kind": "config", "key_path": ["a"], "operation": "set"}],
    }
    with pytest.raises(ValueError, match="'value'"):
        ChangePlan.from_dict(data)


def test_from_dict_rejects_a_config_with_a_non_string_key_path():
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [
            {"kind": "config", "key_path": ["a", 2], "value": 1, "operation": "set"}
        ],
    }
    with pytest.raises(ValueError, match="key_path"):
        ChangePlan.from_dict(data)


def test_from_dict_rejects_a_config_with_a_bad_operation():
    data = {
        "plan_version": PLAN_VERSION,
        "operations": [
            {"kind": "config", "key_path": ["a"], "value": 1, "operation": "wipe"}
        ],
    }
    with pytest.raises(ValueError, match="Invalid config operation"):
        ChangePlan.from_dict(data)


def test_from_dict_rejects_an_unrecognized_plan_version():
    data = {"plan_version": "9.9.9", "operations": []}
    with pytest.raises(ValueError, match="Unsupported plan_version"):
        ChangePlan.from_dict(data)


def test_from_dict_rejects_a_missing_plan_version():
    with pytest.raises(ValueError, match="Unsupported plan_version"):
        ChangePlan.from_dict({"operations": []})


def test_from_dict_rejects_non_list_operations():
    data = {"plan_version": PLAN_VERSION, "operations": "not-a-list"}
    with pytest.raises(ValueError, match="'operations' must be a list"):
        ChangePlan.from_dict(data)


def test_from_dict_rejects_a_non_string_description():
    data = {"plan_version": PLAN_VERSION, "operations": [], "description": 3}
    with pytest.raises(ValueError, match="'description' must be a string"):
        ChangePlan.from_dict(data)


def test_from_json_rejects_invalid_json():
    with pytest.raises(ValueError, match="Invalid ChangePlan JSON"):
        ChangePlan.from_json("{not json")


def test_from_json_rejects_a_non_object_payload():
    with pytest.raises(ValueError, match="must be a JSON object"):
        ChangePlan.from_json("[1, 2, 3]")


@pytest.mark.parametrize("payload", [None, [], "plan", 3])
def test_from_dict_rejects_a_non_mapping_payload(payload):
    # ``from_dict`` promises ValueError on malformed input, as ``from_json`` does.
    # Attribute access on a non-mapping payload would raise AttributeError.
    with pytest.raises(ValueError, match="must be a mapping"):
        ChangePlan.from_dict(payload)
