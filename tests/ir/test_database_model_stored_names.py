"""The ``stored_names`` key of a database model entry, and the diff rules that read it."""

import copy
from collections.abc import Iterator

import pytest
from jsonschema import ValidationError, validate

from protean import Aggregate, DatabaseModel, Domain, Entity, ValueObject
from protean.fields import FieldSpec, field
from protean.fields.association import _HasMany, _Reference
from protean.infra.registry import databases
from protean.ir import load_schema
from protean.ir.builder import IRBuilder
from protean.ir.diff import CompatibilityReport, classify_changes, diff_ir


def _model_entry(ir: dict, name: str) -> dict:
    entries = [
        model
        for cluster in ir["clusters"].values()
        for model in cluster["database_models"].values()
        if model["name"] == name
    ]
    assert len(entries) == 1
    return entries[0]


def _renaming_domain() -> Domain:
    domain = Domain(name="StoredNames", root_path=".")

    class Customer(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class CustomerModel(
        DatabaseModel, part_of=Customer, database_type="memory", domain=domain
    ):
        name = "full_name"

    domain.init(traverse=False)
    return domain


def _plain_domain() -> Domain:
    domain = Domain(name="NoRenames", root_path=".")

    class Customer(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class CustomerModel(DatabaseModel, part_of=Customer, domain=domain):
        pass

    domain.init(traverse=False)
    return domain


def _value_object_domain() -> Domain:
    domain = Domain(name="ValueObjectNames", root_path=".")

    class Address(ValueObject, domain=domain):
        street: str | None = field(max_length=50, default=None)
        city: str | None = field(max_length=50, default=None)

    class Shop(Aggregate, domain=domain):
        address: Address | None = None

    class ShopModel(DatabaseModel, part_of=Shop, database_type="memory", domain=domain):
        address_street = "strt"

    domain.init(traverse=False)
    return domain


@pytest.mark.no_test_domain
class TestStoredNamesInTheIR:
    def test_a_rename_is_recorded(self):
        ir = IRBuilder(_renaming_domain()).build()

        entry = _model_entry(ir, "CustomerModel")
        assert entry["stored_names"] == {"name": "full_name"}
        validate(instance=ir, schema=load_schema())

    def test_a_model_with_no_rename_has_no_key(self):
        ir = IRBuilder(_plain_domain()).build()

        assert "stored_names" not in _model_entry(ir, "CustomerModel")

    def test_a_rename_of_a_value_object_attribute_is_recorded(self):
        ir = IRBuilder(_value_object_domain()).build()

        entry = _model_entry(ir, "ShopModel")
        assert entry["stored_names"] == {"address__street": "strt"}
        validate(instance=ir, schema=load_schema())

    def test_two_links_to_one_parent_are_each_recorded_when_renamed(self):
        domain = Domain(name="TwoLinks", root_path=".")

        class Person(Entity, domain=domain, part_of="Team"):
            name: str | None = field(max_length=50, default=None)

        class Team(Aggregate, domain=domain):
            lead: Person | None = field(default=None, via="lead_id")
            backup: Person | None = field(default=None, via="backup_id")

        domain.init(traverse=False)

        class PersonModel(
            DatabaseModel, part_of=Person, database_type="memory", domain=domain
        ):
            lead_id = "lead_ref"
            backup_id = "backup_ref"

        entry = _model_entry(IRBuilder(domain).build(), "PersonModel")
        assert entry["stored_names"] == {
            "backup_id": "backup_ref",
            "lead_id": "lead_ref",
        }

    def test_the_schema_refuses_an_empty_map(self):
        ir = IRBuilder(_renaming_domain()).build()
        _model_entry(ir, "CustomerModel")["stored_names"] = {}

        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())


@pytest.fixture
def uninstalled_adapter() -> Iterator[None]:
    """Register an adapter whose class path fails to import."""
    databases._discover_plugins()
    databases.register("uninstalled", "tests.no_such_module.UninstalledDatabase")
    yield
    del databases._paths["uninstalled"]


@pytest.mark.no_test_domain
@pytest.mark.usefixtures("uninstalled_adapter")
def test_a_model_for_an_adapter_that_fails_to_load_has_no_key():
    domain = Domain(name="Uninstalled", root_path=".")

    class Customer(Aggregate, domain=domain):
        name: str | None = field(max_length=50, default=None)

    class CustomerModel(
        DatabaseModel, part_of=Customer, database_type="uninstalled", domain=domain
    ):
        pass

    domain._initialize()
    ir = IRBuilder(domain).build()

    assert "stored_names" not in _model_entry(ir, "CustomerModel")


ORDER = "app.Order"
ADDRESS = "app.Address"
MEMORY = "app.OrderMemoryModel"
SQL = "app.OrderSqlModel"


def _field(type_name: str = "String", **extra: object) -> dict:
    return {"kind": "standard", "type": type_name, **extra}


def _holder(kind: str = "value_object", target: str = ADDRESS, **extra: object) -> dict:
    return {"kind": kind, "target": target, **extra}


def _model(element: str | None = ORDER, **extra: object) -> dict:
    entry = {"element_type": "DATABASE_MODEL", "part_of": ORDER, **extra}
    if element is not None:
        entry["element"] = element
    return entry


def _order_ir(
    fields: dict | None = None,
    *,
    models: dict | None = None,
    value_objects: dict | None = None,
    entities: dict | None = None,
    projections: dict | None = None,
    schema_name: str | None = "order",
    is_event_sourced: bool = False,
    ir_version: str = "0.5.0",
) -> dict:
    """Return an IR with the aggregate ``app.Order`` and what serves it."""
    options = {"schema_name": schema_name, "is_event_sourced": is_event_sourced}
    return {
        "ir_version": ir_version,
        "domain": {"identity_type": "string"},
        "clusters": {
            ORDER: {
                "aggregate": {"fields": fields or {}, "options": options},
                "database_models": models or {},
                "entities": entities or {},
                "value_objects": {
                    fqn: {"fields": attributes}
                    for fqn, attributes in (value_objects or {}).items()
                },
            }
        },
        "projections": projections or {},
    }


def _classify(left: dict, right: dict) -> CompatibilityReport:
    return classify_changes(diff_ir(left, right), left, right)


def _about(changes: list, element: str = ORDER) -> list[tuple[str, str | None]]:
    return [(c.change_type, c.field_name) for c in changes if c.element_fqn == element]


class TestRenamedFieldOfASavedElement:
    @pytest.mark.parametrize("declared", [{}, {"renamed_from": ["name"]}])
    def test_a_model_that_keeps_the_stored_name_makes_the_rename_safe(self, declared):
        models = {MEMORY: _model(stored_names={"full_name": "name"})}
        report = _classify(
            _order_ir({"name": _field()}, models={MEMORY: _model()}),
            _order_ir({"full_name": _field(**declared)}, models=models),
        )
        assert report.breaking_changes == []
        (change,) = report.safe_changes
        assert change.change_type == "field_renamed"
        assert change.message == (
            "Field 'name' renamed to 'full_name' in AGGREGATE 'app.Order' "
            "(its stored name is unchanged)"
        )

    def test_a_declared_rename_that_changes_the_stored_name_is_breaking(self):
        report = _classify(
            _order_ir({"name": _field(nullable=True)}),
            _order_ir({"full_name": _field(nullable=True, renamed_from=["name"])}),
        )
        assert report.safe_changes == []
        (change,) = report.breaking_changes
        assert (change.change_type, change.field_name) == (
            "stored_name_changed",
            "name",
        )
        assert change.message == (
            "Field 'name' renamed to 'full_name' changes its stored name from "
            "'name' to 'full_name' in AGGREGATE 'app.Order'"
        )
        assert report.avro_verdict == "FULL"

    @pytest.mark.parametrize(
        ("required", "verdict"), [(False, "FULL"), (True, "BACKWARD")]
    )
    def test_the_avro_verdict_of_a_rename_that_changes_the_stored_name(
        self, required, verdict
    ):
        """A reader on the old schema has no value for a required old name."""
        extra = {"required": True} if required else {"nullable": True}
        report = _classify(
            _order_ir({"name": _field(**extra)}),
            _order_ir({"full_name": _field(renamed_from=["name"], **extra)}),
        )
        assert _about(report.breaking_changes) == [("stored_name_changed", "name")]
        assert report.avro_verdict == verdict

    def test_an_undeclared_rename_of_a_required_value_object_breaks_avro_both_ways(
        self,
    ):
        def build(name: str, **names: str) -> dict:
            return _order_ir(
                {name: _holder(required=True)},
                models={MEMORY: _model(stored_names=names)},
                value_objects={ADDRESS: {"city": _field(), "zip": _field()}},
            )

        report = _classify(build("home"), build("main", main__city="home_city"))
        assert _about(report.breaking_changes) == [("stored_name_changed", "home__zip")]
        assert report.avro_verdict == "NONE"

    def test_an_entity_follows_the_same_rule(self):
        def build(fields: dict) -> dict:
            return _order_ir(entities={"app.OrderItem": {"fields": fields}})

        report = _classify(
            build({"sku": _field()}), build({"code": _field(renamed_from=["sku"])})
        )
        assert _about(report.breaking_changes, "app.OrderItem") == [
            ("stored_name_changed", "sku")
        ]
        assert report.safe_changes == []

    def test_two_models_that_disagree_give_a_safe_and_a_breaking_entry(self):
        report = _classify(
            _order_ir({"name": _field()}, models={MEMORY: _model(), SQL: _model()}),
            _order_ir(
                {"full_name": _field()},
                models={
                    MEMORY: _model(stored_names={"full_name": "name"}),
                    SQL: _model(),
                },
            ),
        )
        assert _about(report.safe_changes) == [("field_renamed", None)]
        assert _about(report.breaking_changes) == [("stored_name_changed", "name")]
        assert report.breaking_changes[0].message.endswith(
            f"under database model '{SQL}'"
        )

    @pytest.mark.parametrize(
        "old_models, new_models, moved",
        [
            pytest.param(
                {MEMORY: _model(stored_names={"name": "nm"})},
                {
                    MEMORY: _model(stored_names={"full_name": "nm"}),
                    SQL: _model(stored_names={"full_name": "nm"}),
                },
                "from 'name' to 'nm'",
                id="added",
            ),
            pytest.param(
                {MEMORY: _model(), SQL: _model()},
                {MEMORY: _model(stored_names={"full_name": "name"})},
                "from 'name' to 'full_name'",
                id="removed",
            ),
        ],
    )
    def test_a_model_on_one_side_compares_a_rename_with_the_default_name(
        self, old_models, new_models, moved
    ):
        report = _classify(
            _order_ir({"name": _field()}, models=old_models),
            _order_ir({"full_name": _field()}, models=new_models),
        )
        assert _about(report.safe_changes) == [("field_renamed", None)]
        assert _about(report.breaking_changes) == [("stored_name_changed", "name")]
        message = report.breaking_changes[0].message
        assert moved in message
        assert message.endswith(f"under database model '{SQL}'")

    def test_an_unrelated_removal_and_addition_stay_apart(self):
        report = _classify(_order_ir({"name": _field()}), _order_ir({"note": _field()}))
        assert _about(report.breaking_changes) == [("field_removed", "name")]
        assert [c.change_type for c in report.safe_changes] == ["optional_field_added"]

    def test_each_removed_name_is_claimed_once(self):
        """A shared stored name claims ``name``, so the alias on ``label`` finds nothing."""
        report = _classify(
            _order_ir({"name": _field()}, models={MEMORY: _model()}),
            _order_ir(
                {
                    "full_name": _field(),
                    "label": _field(renamed_from=["name"]),
                    "second": _field(),
                },
                models={
                    MEMORY: _model(stored_names={"full_name": "name", "second": "name"})
                },
            ),
        )
        assert report.breaking_changes == []
        assert sorted(c.change_type for c in report.safe_changes) == [
            "field_renamed",
            "optional_field_added",
            "optional_field_added",
        ]
        (renamed,) = (
            c for c in report.safe_changes if c.change_type == "field_renamed"
        )
        assert "'name' renamed to 'full_name'" in renamed.message

    @pytest.mark.parametrize(
        ("old", "new", "breaking", "safe"),
        [
            (
                _field("Integer"),
                _field("Float"),
                [("field_type_changed", "name")],
                [("field_renamed", None)],
            ),
            (
                _field(),
                _field(nullable=True),
                [],
                [("field_renamed", None), ("field_made_nullable", "name")],
            ),
        ],
    )
    def test_a_rename_that_also_changes_the_shape_reports_both(
        self, old, new, breaking, safe
    ):
        report = _classify(
            _order_ir({"name": old}, models={MEMORY: _model()}),
            _order_ir(
                {"full_name": new},
                models={MEMORY: _model(stored_names={"full_name": "name"})},
            ),
        )
        assert _about(report.breaking_changes) == breaking
        assert _about(report.safe_changes) == safe

    @pytest.mark.parametrize(
        ("name_column", "label_column", "expected"),
        [
            ("name", "label", ["name", "label"]),
            ("label", "name", []),
        ],
    )
    def test_fields_that_swap_names_compare_the_column_of_the_old_name(
        self, name_column, label_column, expected
    ):
        """Each alias names a field that is still present, so neither is removed."""
        names = {"name": name_column, "label": label_column}
        report = _classify(
            _order_ir({"name": _field(), "label": _field()}, models={MEMORY: _model()}),
            _order_ir(
                {
                    "label": _field(renamed_from=["name"]),
                    "name": _field(renamed_from=["label"]),
                },
                models={MEMORY: _model(stored_names=names)},
            ),
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", name) for name in expected
        ]

    def test_a_swap_that_both_irs_declare_changes_nothing(self):
        fields = {
            "name": _field(renamed_from=["label"]),
            "label": _field(renamed_from=["name"]),
        }
        assert _classify(_order_ir(fields), _order_ir(fields)).breaking_changes == []

    def test_a_present_field_that_names_another_one_changes_nothing(self):
        """``name`` keeps its own column, so no data moved to ``label``."""
        left = {"name": _field(), "label": _field("Integer")}
        right = {**left, "label": _field("Integer", renamed_from=["name"])}
        report = _classify(_order_ir(left), _order_ir(right))
        assert report.breaking_changes == []
        assert report.safe_changes == []

    def test_an_added_field_that_names_a_present_one_is_an_addition(self):
        report = _classify(
            _order_ir({"name": _field()}),
            _order_ir({"name": _field(), "label": _field(renamed_from=["name"])}),
        )
        assert report.breaking_changes == []
        assert _about(report.safe_changes) == [("optional_field_added", None)]

    def test_a_present_field_that_names_an_added_one_changes_nothing(self):
        report = _classify(
            _order_ir({"name": _field()}),
            _order_ir({"name": _field(renamed_from=["label"]), "label": _field()}),
        )
        assert report.breaking_changes == []
        assert _about(report.safe_changes) == [("optional_field_added", None)]

    def test_a_lost_column_is_reported_beside_an_alias_of_a_present_field(self):
        report = _classify(
            _order_ir({"name": _field(), "label": _field()}, models={MEMORY: _model()}),
            _order_ir(
                {"name": _field(renamed_from=["label"]), "label": _field()},
                models={MEMORY: _model(stored_names={"name": "title"})},
            ),
        )
        (change,) = report.breaking_changes
        assert change.field_name == "name"
        assert "from 'name' to 'title'" in change.message

    def test_a_present_field_that_names_a_removed_one_leaves_the_removal(self):
        report = _classify(
            _order_ir({"name": _field(), "label": _field()}),
            _order_ir({"label": _field(renamed_from=["name"])}),
        )
        assert _about(report.breaking_changes) == [("field_removed", "name")]
        assert report.safe_changes == []

    @staticmethod
    def _moves(left: dict, right: dict) -> set[str]:
        report = _classify(
            _order_ir({name: _field(renamed_from=old) for name, old in left.items()}),
            _order_ir({name: _field(renamed_from=old) for name, old in right.items()}),
        )
        assert {c.change_type for c in report.breaking_changes} <= {
            "stored_name_changed"
        }
        return {
            c.message.split(" changes its")[0].removeprefix("Field ")
            for c in report.breaking_changes
        }

    @pytest.mark.parametrize(
        ("left", "right", "moves"),
        [
            pytest.param(
                {"a": [], "b": [], "c": []},
                {"a": ["b"], "b": ["c"], "c": ["a"]},
                {
                    "'b' renamed to 'a'",
                    "'c' renamed to 'b'",
                    "'a' renamed to 'c'",
                },
                id="three-fields",
            ),
            pytest.param(
                {"a": [], "b": [], "c": []},
                {"a": ["c", "b"], "b": ["a"], "c": []},
                {"'b' renamed to 'a'", "'a' renamed to 'b'"},
                id="second-alias",
            ),
            pytest.param(
                {"a": [], "b": [], "c": []},
                {"a": ["b"], "b": ["a"], "c": ["a"]},
                {"'b' renamed to 'a'", "'a' renamed to 'b'"},
                id="a-third-field-names-a-swapped-one",
            ),
            pytest.param(
                {"a": [], "b": [], "c": []},
                {"a": ["b"], "b": ["a", "c"], "c": ["b"]},
                {"'b' renamed to 'a'", "'a' renamed to 'b'"},
                id="each-field-swaps-once",
            ),
            pytest.param(
                {"a": ["b"], "b": []},
                {"a": ["b"], "b": ["a"]},
                {"'b' renamed to 'a'", "'a' renamed to 'b'"},
                id="one-alias-is-older",
            ),
            pytest.param(
                {"a": [], "b": [], "c": []},
                {"a": ["b"], "b": ["c"], "c": []},
                set(),
                id="chain-to-a-field-that-stays",
            ),
        ],
    )
    def test_only_fields_that_swap_names_move(self, left, right, moves):
        assert self._moves(left, right) == moves

    @pytest.mark.parametrize(
        ("label", "expected"),
        [
            (
                _field("Integer"),
                [("field_type_changed", "label"), ("field_type_changed", "name")],
            ),
            (_field(nullable=True), [("field_made_non_nullable", "label")]),
        ],
    )
    def test_a_swap_that_keeps_the_columns_compares_what_each_column_holds(
        self, label, expected
    ):
        """Neither name changes its shape, but each column now belongs to the other."""
        names = {"name": "label", "label": "name"}
        report = _classify(
            _order_ir({"name": _field(), "label": label}, models={MEMORY: _model()}),
            _order_ir(
                {
                    "name": _field(renamed_from=["label"]),
                    "label": {**label, "renamed_from": ["name"]},
                },
                models={MEMORY: _model(stored_names=names)},
            ),
        )
        assert _about(report.breaking_changes) == expected
        assert "renamed to 'name'" in report.breaking_changes[0].message

    def test_two_fields_that_hold_one_value_object_report_its_key_once(self):
        items = _holder("value_object_list", content_type=ADDRESS)
        report = _classify(
            _order_ir({"items": items}, value_objects={ADDRESS: {"city": _field()}}),
            _order_ir(
                {"items": items, "lines": {**items, "renamed_from": ["items"]}},
                value_objects={ADDRESS: {"town": _field(renamed_from=["city"])}},
            ),
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "items__city"),
        ]

    def test_two_fields_that_hold_one_value_object_report_a_lost_attribute_once(self):
        new = _holder(target="app.B")
        report = _classify(
            _order_ir(
                {"home": _holder(target="app.A")},
                value_objects={"app.A": {"city": _field(), "zip": _field()}},
            ),
            _order_ir(
                {"home": new, "main": {**new, "renamed_from": ["home"]}},
                value_objects={"app.B": {"city": _field()}},
            ),
        )
        assert _about(report.breaking_changes) == [("field_removed", "home__zip")]

    @staticmethod
    def _stored_name_entry(report: CompatibilityReport):
        (change,) = report.breaking_changes
        assert change.change_type == "stored_name_changed"
        return change

    def test_a_field_whose_name_starts_with_a_renamed_one_keeps_its_avro_safety(self):
        left = {"a": _field(required=True), "a__b": _field()}
        right = {"c": _field(required=True, renamed_from=["a"]), "a__b": _field()}
        report = _classify(
            _order_ir(left, models={MEMORY: _model(stored_names={"a__b": "p"})}),
            _order_ir(right, models={MEMORY: _model(stored_names={"a__b": "q"})}),
        )
        moved, other = sorted(report.breaking_changes, key=lambda c: c.field_name)
        assert (moved.field_name, moved.backward_safe, moved.forward_safe) == (
            "a",
            True,
            False,
        )
        assert (other.field_name, other.backward_safe, other.forward_safe) == (
            "a__b",
            None,
            None,
        )

    def test_a_kept_rename_carries_the_avro_safety_itself(self):
        report = _classify(
            _order_ir({"name": _field()}, models={MEMORY: _model(), SQL: _model()}),
            _order_ir(
                {"full_name": _field()},
                models={
                    MEMORY: _model(stored_names={"full_name": "name"}),
                    SQL: _model(),
                },
            ),
        )
        change = self._stored_name_entry(report)
        assert (change.backward_safe, change.forward_safe) == (None, None)

    def test_the_old_column_comes_from_the_old_model(self):
        report = _classify(
            _order_ir(
                {"name": _field()}, models={MEMORY: _model(stored_names={"name": "x"})}
            ),
            _order_ir(
                {"full_name": _field()},
                models={MEMORY: _model(stored_names={"full_name": "x"})},
            ),
        )
        assert report.breaking_changes == []
        assert _about(report.safe_changes) == [("field_renamed", None)]

    def test_a_field_paired_by_its_column_claims_no_second_field(self):
        report = _classify(
            _order_ir({"a": _field(), "b": _field()}, models={MEMORY: _model()}),
            _order_ir(
                {"c": _field(renamed_from=["b"])},
                models={MEMORY: _model(stored_names={"c": "a"})},
            ),
        )
        assert _about(report.breaking_changes) == [("field_removed", "b")]
        assert _about(report.safe_changes) == [("field_renamed", None)]

    def test_the_documents_of_a_renamed_field_are_compared(self):
        def build(name: str, attributes: dict, **extra: object) -> dict:
            holder = _holder("value_object_list", content_type=ADDRESS, **extra)
            return _order_ir({name: holder}, value_objects={ADDRESS: attributes})

        report = _classify(
            build("items", {"city": _field()}),
            build(
                "lines",
                {"town": _field(renamed_from=["city"])},
                renamed_from=["items"],
            ),
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "items"),
            ("stored_name_changed", "items__city"),
        ]

    def test_the_avro_verdict_follows_the_field_whose_exact_name_changed(self):
        """``address`` keeps its column, and ``address__x`` starts with its name."""
        report = _classify(
            _order_ir(
                {"address": _field(), "address__x": _field(required=True)},
                models={MEMORY: _model()},
            ),
            _order_ir(
                {
                    "home": _field(renamed_from=["address"]),
                    "x": _field(required=True, renamed_from=["address__x"]),
                },
                models={MEMORY: _model(stored_names={"home": "address"})},
            ),
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "address__x")
        ]
        assert report.avro_verdict == "BACKWARD"

    @pytest.mark.parametrize("kind", ["has_many", "has_one"])
    def test_a_renamed_child_association_keeps_the_alias_rule(self, kind):
        """The parent stores no column for a child, so no stored name decides."""
        report = _classify(
            _order_ir({"items": {"kind": kind}}),
            _order_ir({"lines": {"kind": kind, "renamed_from": ["items"]}}),
        )
        assert report.breaking_changes == []
        assert _about(report.safe_changes) == [("field_renamed", None)]

    @pytest.mark.parametrize(
        ("declared", "required", "verdict"),
        [(False, True, "NONE"), (True, True, "BACKWARD"), (False, False, "FULL")],
    )
    def test_the_avro_verdict_of_a_kept_stored_name(self, declared, required, verdict):
        extra = {"required": True} if required else {"nullable": True}
        alias = {"renamed_from": ["name"]} if declared else {}
        report = _classify(
            _order_ir({"name": _field(**extra)}, models={MEMORY: _model()}),
            _order_ir(
                {"full_name": _field(**extra, **alias)},
                models={MEMORY: _model(stored_names={"full_name": "name"})},
            ),
        )
        assert _about(report.safe_changes) == [("field_renamed", None)]
        assert report.avro_verdict == verdict

    @pytest.mark.parametrize(
        ("declared", "verdict"), [(False, "NONE"), (True, "BACKWARD")]
    )
    def test_a_kept_stored_name_of_a_field_with_no_avro_default(
        self, declared, verdict
    ):
        """A field that refuses ``None`` and has a callable default gets no Avro default."""
        extra = {"default": "<callable>"}
        alias = {"renamed_from": ["name"]} if declared else {}
        report = _classify(
            _order_ir({"name": _field(**extra)}, models={MEMORY: _model()}),
            _order_ir(
                {"full_name": _field(**extra, **alias)},
                models={MEMORY: _model(stored_names={"full_name": "name"})},
            ),
        )
        assert _about(report.safe_changes) == [("field_renamed", None)]
        assert report.avro_verdict == verdict

    @pytest.mark.parametrize("stored_name", ["tags", "labels"])
    @pytest.mark.parametrize(
        ("presence", "verdict"),
        [({"default": []}, "FORWARD"), ({"required": True}, "NONE")],
    )
    def test_the_avro_verdict_when_none_moves_to_the_items(
        self, stored_name, presence, verdict
    ):
        """An old reader ignores the new name and needs a default for the old one."""
        tags = _field("List", content_type="String")
        old = {**tags, "nullable": True, **presence}
        new = {**tags, "content_nullable": True, "renamed_from": ["tags"]}
        report = _classify(
            _order_ir({"tags": old}, models={MEMORY: _model()}),
            _order_ir(
                {"labels": new},
                models={MEMORY: _model(stored_names={"labels": stored_name})},
            ),
        )
        assert ("field_made_non_nullable", "tags") in _about(report.breaking_changes)
        assert report.avro_verdict == verdict


class TestChangedStoredName:
    def test_a_changed_stored_name_alone_leaves_the_avro_verdict_full(self):
        report = _classify(
            _order_ir({"email": _field(required=True)}, models={MEMORY: _model()}),
            _order_ir(
                {"email": _field(required=True)},
                models={MEMORY: _model(stored_names={"email": "mail"})},
            ),
        )
        assert _about(report.breaking_changes) == [("stored_name_changed", "email")]
        assert report.avro_verdict == "FULL"

    @pytest.mark.parametrize("side", ["left", "right"])
    @pytest.mark.parametrize("element", [ORDER, "app.OrderItem"])
    def test_event_sourcing_on_one_side_stops_the_rule(self, side, element):
        def build(ir_side: str, column: str) -> dict:
            fields = {"name": _field()}
            return _order_ir(
                fields,
                entities={"app.OrderItem": {"fields": fields}},
                models={MEMORY: _model(element, stored_names={"name": column})},
                is_event_sourced=ir_side == side,
            )

        report = _classify(build("left", "name"), build("right", "full_name"))
        assert "stored_name_changed" not in {
            c.change_type for c in report.breaking_changes
        }
        assert "event_sourcing_changed" in {
            c.change_type for c in report.breaking_changes
        }

    @staticmethod
    def _child_ir(identifier: str, models: dict | None = None, **link: object) -> dict:
        order = {
            "kind": "reference",
            "target": ORDER,
            "linked_attribute": identifier,
            **link,
        }
        return _order_ir(
            entities={"app.OrderItem": {"fields": {"order": order}}}, models=models
        )

    def test_the_link_of_a_generated_reference_needs_a_model(self):
        """``items: list[Item]`` stores the link as ``order_id`` for any identifier."""
        report = _classify(
            self._child_ir("code", auto_generated=True),
            self._child_ir("number", auto_generated=True),
        )
        assert _about(report.breaking_changes, "app.OrderItem") == []

    @pytest.mark.parametrize("generated", [(True, False), (False, True)])
    def test_a_link_generated_on_one_side_needs_a_model(self, generated):
        left, right = (
            self._child_ir(identifier, **({"auto_generated": True} if auto else {}))
            for identifier, auto in zip(("code", "number"), generated, strict=True)
        )
        report = _classify(left, right)
        assert _about(report.breaking_changes, "app.OrderItem") == []

    def test_the_link_of_a_declared_reference_follows_the_identifier(self):
        report = _classify(self._child_ir("code"), self._child_ir("number"))
        (change,) = report.breaking_changes
        assert change.element_fqn == "app.OrderItem"
        assert "from 'order_code' to 'order_number'" in change.message

    def test_a_model_shows_the_link_of_a_generated_reference(self):
        def build(column: str) -> dict:
            model = _model("app.OrderItem", stored_names={"order_code": column})
            return self._child_ir(
                "code", {"app.OrderItemModel": model}, auto_generated=True
            )

        report = _classify(build("order_id"), build("parent_ref"))
        (change,) = report.breaking_changes
        assert "from 'order_id' to 'parent_ref'" in change.message

    def test_a_model_that_renames_a_column_is_breaking(self):
        report = _classify(
            _order_ir({"email": _field()}, models={MEMORY: _model()}),
            _order_ir(
                {"email": _field()},
                models={MEMORY: _model(stored_names={"email": "email_address"})},
            ),
        )
        assert report.safe_changes == []
        (change,) = report.breaking_changes
        assert (change.change_type, change.field_name) == (
            "stored_name_changed",
            "email",
        )
        assert change.message == (
            "Field 'email' changes its stored name from 'email' to 'email_address' "
            f"in AGGREGATE 'app.Order' under database model '{MEMORY}'"
        )

    def test_only_the_model_that_changes_is_named(self):
        report = _classify(
            _order_ir({"email": _field()}, models={MEMORY: _model(), SQL: _model()}),
            _order_ir(
                {"email": _field()},
                models={MEMORY: _model(), SQL: _model(stored_names={"email": "mail"})},
            ),
        )
        (change,) = report.breaking_changes
        assert SQL in change.message
        assert MEMORY not in change.message

    def test_a_removed_model_compares_with_the_default_names(self):
        report = _classify(
            _order_ir(
                {"email": _field()},
                models={MEMORY: _model(stored_names={"email": "email_address"})},
            ),
            _order_ir({"email": _field()}),
        )
        (change,) = (
            c for c in report.breaking_changes if c.change_type == "stored_name_changed"
        )
        assert "from 'email_address' to 'email'" in change.message

    def test_a_link_defaults_to_the_column_that_holds_it(self):
        fields = {
            "customer": {
                "kind": "reference",
                "target": "app.Customer",
                "linked_attribute": "email",
            }
        }

        def build(**names: str) -> dict:
            return _order_ir(fields, models={MEMORY: _model(stored_names=names)})

        assert (
            _classify(build(), build(customer_email="customer_email")).breaking_changes
            == []
        )
        report = _classify(build(), build(customer_email="buyer"))
        assert _about(report.breaking_changes) == [("stored_name_changed", "customer")]
        assert "from 'customer_email' to 'buyer'" in report.breaking_changes[0].message

    def test_a_key_that_matches_no_field_defaults_to_itself(self):
        report = _classify(
            _order_ir(models={MEMORY: _model()}),
            _order_ir(models={MEMORY: _model(stored_names={"parent_id": "owner"})}),
        )
        assert _about(report.breaking_changes) == [("stored_name_changed", "parent_id")]
        assert "from 'parent_id' to 'owner'" in report.breaking_changes[0].message

    def test_a_key_that_only_the_old_model_records_is_compared(self):
        report = _classify(
            _order_ir(models={MEMORY: _model(stored_names={"parent_id": "owner"})}),
            _order_ir(models={MEMORY: _model()}),
        )
        assert _about(report.breaking_changes) == [("stored_name_changed", "parent_id")]
        assert "from 'owner' to 'parent_id'" in report.breaking_changes[0].message

    @pytest.mark.parametrize("removed", [True, False])
    def test_the_key_of_a_field_on_one_side_is_no_change(self, removed):
        """The removal or the addition of the field covers its column."""
        sides = [
            _order_ir(
                {"name": _field()},
                models={MEMORY: _model(stored_names={"name": "full_name"})},
            ),
            _order_ir(models={MEMORY: _model()}),
        ]
        if not removed:
            sides.reverse()
        report = _classify(*sides)
        expected = [("field_removed", "name")] if removed else []
        assert _about(report.breaking_changes) == expected

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            # The left IR records no stored name.
            ({"ir_version": "0.4.0"}, {}),
            ({}, {"ir_version": "0.4.0"}),
            ({"is_event_sourced": True}, {"is_event_sourced": True}),
        ],
    )
    def test_no_stored_name_rule_runs(self, left, right):
        renamed = _model(stored_names={"name": "full_name"}, schema_name="sales")
        report = _classify(
            _order_ir(
                {"name": _field(nullable=True)}, models={MEMORY: _model()}, **left
            ),
            _order_ir(
                {"name": _field(nullable=True)}, models={MEMORY: renamed}, **right
            ),
        )
        assert report.breaking_changes == []

    def test_a_model_that_names_no_element_is_skipped(self):
        report = _classify(
            _order_ir({"name": _field()}, models={MEMORY: _model(None)}),
            _order_ir(
                {"name": _field()},
                models={MEMORY: _model(None, stored_names={"name": "full_name"})},
            ),
        )
        assert _about(report.breaking_changes) == []


class TestChangedTableName:
    def test_a_changed_table_name_is_breaking(self):
        report = _classify(
            _order_ir(models={MEMORY: _model(schema_name="orders")}),
            _order_ir(models={MEMORY: _model(schema_name="sales_orders")}),
        )
        assert _about(report.breaking_changes) == [("stored_name_changed", None)]
        assert report.breaking_changes[0].message == (
            "Table name changes from 'orders' to 'sales_orders' in AGGREGATE "
            f"'app.Order' under database model '{MEMORY}'"
        )

    def test_each_model_has_its_own_table_name(self):
        report = _classify(
            _order_ir(models={MEMORY: _model(), SQL: _model(schema_name="orders")}),
            _order_ir(models={MEMORY: _model(), SQL: _model(schema_name="sales")}),
        )
        (change,) = report.breaking_changes
        assert "from 'orders' to 'sales'" in change.message
        assert SQL in change.message

    def test_a_changed_table_name_with_no_model_is_breaking(self):
        report = _classify(
            _order_ir(schema_name="order"), _order_ir(schema_name="purchase")
        )
        assert _about(report.breaking_changes) == [("stored_name_changed", None)]

    @pytest.mark.parametrize("model_on_the_left", [True, False])
    def test_a_model_on_one_side_compares_with_the_derived_table_name(
        self, model_on_the_left
    ):
        with_model = _order_ir(models={MEMORY: _model(schema_name="sales")})
        sides = [with_model, _order_ir()]
        names = ["sales", "order"]
        if not model_on_the_left:
            sides.reverse()
            names.reverse()
        report = _classify(*sides)
        (message,) = (
            c.message
            for c in report.breaking_changes
            if c.change_type == "stored_name_changed"
        )
        assert f"Table name changes from '{names[0]}' to '{names[1]}'" in message

    def test_a_model_that_restates_the_table_name_changes_nothing(self):
        report = _classify(
            _order_ir(), _order_ir(models={MEMORY: _model(schema_name="order")})
        )
        assert report.breaking_changes == []

    def test_an_older_baseline_gives_no_table_entry_for_an_entity(self):
        entity = {"fields": {}, "options": {"schema_name": "order_item"}}
        model = _model("app.OrderItem", schema_name="order_lines")
        entities = {"app.OrderItem": entity}
        report = _classify(
            _order_ir(entities=entities, ir_version="0.4.0"),
            _order_ir(entities=entities, models={"app.OrderItemModel": model}),
        )
        assert report.breaking_changes == []


class TestProjectionStoredNames:
    @staticmethod
    def _ir(fields: dict, **model: object) -> dict:
        group = {
            "projection": {"fields": fields, "options": {"schema_name": "summary"}},
            "database_models": {"app.SummaryModel": _model("app.Summary", **model)},
        }
        return _order_ir(projections={"app.Summary": group})

    def test_a_changed_column_and_table_are_breaking(self):
        report = _classify(
            self._ir({"total": _field()}),
            self._ir(
                {"total": _field()},
                stored_names={"total": "amount"},
                schema_name="sums",
            ),
        )
        assert _about(report.breaking_changes, "app.Summary") == [
            ("stored_name_changed", "total"),
            ("stored_name_changed", None),
        ]
        assert "in PROJECTION 'app.Summary'" in report.breaking_changes[0].message
        assert "from 'summary' to 'sums'" in report.breaking_changes[1].message


class TestValueObjectStoredNames:
    """An attribute of a value object is stored by each element that holds one."""

    @staticmethod
    def _ir(attributes: dict, holder: dict | None = None, **names: str) -> dict:
        return _order_ir(
            {"shipping_address": holder or _holder()},
            models={MEMORY: _model(stored_names=names)},
            value_objects={ADDRESS: attributes},
        )

    def test_a_renamed_column_is_breaking(self):
        report = _classify(
            self._ir({"city": _field()}),
            self._ir({"city": _field()}, shipping_address__city="town"),
        )
        (change,) = report.breaking_changes
        assert (change.change_type, change.field_name) == (
            "stored_name_changed",
            "shipping_address__city",
        )
        assert "from 'shipping_address_city' to 'town'" in change.message

    def test_a_renamed_attribute_is_breaking_on_the_element(self):
        report = _classify(
            self._ir({"city": _field()}),
            self._ir({"town": _field(renamed_from=["city"])}),
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "shipping_address__city")
        ]
        message = report.breaking_changes[0].message
        assert "from 'shipping_address_city' to 'shipping_address_town'" in message
        assert _about(report.safe_changes) == []

    def test_a_renamed_attribute_that_keeps_its_column_is_safe(self):
        report = _classify(
            self._ir({"city": _field(required=True)}),
            self._ir(
                {"town": _field(required=True, renamed_from=["city"])},
                shipping_address__town="shipping_address_city",
            ),
        )
        assert report.breaking_changes == []
        (change,) = [c for c in report.safe_changes if c.element_fqn == ORDER]
        assert change.change_type == "field_renamed"
        assert "'shipping_address__city' renamed to 'shipping_address__town'" in (
            change.message
        )
        assert change.backward_safe is True

    @pytest.mark.parametrize(
        ("extra", "backward_safe"), [({}, False), ({"default": "x"}, True)]
    )
    def test_an_undeclared_attribute_rename_needs_a_default_for_avro(
        self, extra, backward_safe
    ):
        attribute = _field(required=True, **extra)
        report = _classify(
            self._ir({"city": attribute}),
            self._ir(
                {"town": attribute}, shipping_address__town="shipping_address_city"
            ),
        )
        (change,) = [c for c in report.safe_changes if c.change_type == "field_renamed"]
        assert change.backward_safe is backward_safe

    def test_a_renamed_field_compares_a_renamed_attribute(self):
        report = _classify(
            _order_ir(
                {"home": _holder()},
                models={MEMORY: _model()},
                value_objects={ADDRESS: {"city": _field(), "zip": _field()}},
            ),
            _order_ir(
                {"main": _holder()},
                models={MEMORY: _model(stored_names={"main__zip": "home_zip"})},
                value_objects={
                    ADDRESS: {"town": _field(renamed_from=["city"]), "zip": _field()}
                },
            ),
        )
        (change,) = [c for c in report.breaking_changes if c.element_fqn == ORDER]
        assert (change.change_type, change.field_name) == (
            "stored_name_changed",
            "home__city",
        )
        assert "from 'home_city' to 'main_town'" in change.message
        assert _about(report.safe_changes) == []

    def test_a_renamed_field_compares_each_attribute(self):
        def build(name: str, extra: dict, **names: str) -> dict:
            return _order_ir(
                {name: _holder(**extra)},
                models={MEMORY: _model(stored_names=names)},
                value_objects={ADDRESS: {"city": _field(), "zip": _field()}},
            )

        left = build("home", {})
        report = _classify(
            left, build("main", {}, main__city="home_city", main__zip="home_zip")
        )
        assert report.breaking_changes == []
        assert _about(report.safe_changes) == [("field_renamed", None)]

        # One shared column pairs the two fields, and the other column moves.
        report = _classify(left, build("main", {}, main__city="home_city"))
        assert _about(report.breaking_changes) == [("stored_name_changed", "home__zip")]
        assert report.safe_changes == []

    def test_a_plain_field_that_takes_a_column_name_is_no_rename(self):
        report = _classify(
            self._ir({"city": _field()}),
            _order_ir(
                {"shipping_address_city": _field()},
                models={MEMORY: _model()},
                value_objects={ADDRESS: {"city": _field()}},
            ),
        )
        assert _about(report.breaking_changes) == [
            ("field_removed", "shipping_address")
        ]

    def test_a_field_that_becomes_a_value_object_pairs_no_columns(self):
        """The model gives the attribute the old column, which still is no rename."""
        value_objects = {ADDRESS: {"city": _field(renamed_from=["address"])}}
        report = _classify(
            _order_ir(
                {"address": _field()},
                models={MEMORY: _model()},
                value_objects=value_objects,
            ),
            _order_ir(
                {"address": _holder()},
                models={MEMORY: _model(stored_names={"address__city": "address"})},
                value_objects=value_objects,
            ),
        )
        assert _about(report.breaking_changes) == [("field_type_changed", "address")]
        assert _about(report.safe_changes) == []

    def test_a_value_object_that_becomes_a_plain_field_pairs_no_columns(self):
        """The plain field takes the column that one attribute had."""
        value_objects = {ADDRESS: {"city": _field()}}
        report = _classify(
            _order_ir(
                {"address": _holder()},
                models={MEMORY: _model()},
                value_objects=value_objects,
            ),
            _order_ir(
                {"address": _field()},
                models={MEMORY: _model(stored_names={"address": "address_city"})},
                value_objects=value_objects,
            ),
        )
        assert _about(report.breaking_changes) == [("field_type_changed", "address")]
        assert _about(report.safe_changes) == []

    @pytest.mark.parametrize(
        "kind", ["value_object_list", "value_object_set", "value_object_dict"]
    )
    def test_a_renamed_key_of_stored_documents_is_breaking(self, kind):
        """No database model can keep the key, so the models are not consulted."""

        def build(attributes: dict) -> dict:
            return _order_ir(
                {"addresses": _holder(kind)},
                models={MEMORY: _model(), SQL: _model()},
                value_objects={ADDRESS: attributes},
            )

        report = _classify(
            build({"city": _field()}), build({"town": _field(renamed_from=["city"])})
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "addresses__city")
        ]
        assert report.breaking_changes[0].message == (
            "Field 'addresses' stores documents whose key 'city' changes to 'town' "
            "in AGGREGATE 'app.Order'"
        )

    def test_a_value_object_inside_another_is_a_document(self):
        def build(geo: dict) -> dict:
            return _order_ir(
                {"address": _holder()},
                value_objects={
                    ADDRESS: {"city": _field(), "geo": _holder(target="app.Geo")},
                    "app.Geo": geo,
                },
            )

        report = _classify(
            build({"lat": _field()}), build({"latitude": _field(renamed_from=["lat"])})
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "address__geo__lat")
        ]

    @pytest.mark.parametrize(
        "kind", ["value_object_list", "value_object_set", "value_object_dict"]
    )
    def test_a_collection_inside_a_value_object_is_a_document(self, kind):
        """The attribute that holds the collection is renamed as well."""

        def build(name: str, geo: dict, **extra: object) -> dict:
            return _order_ir(
                {"address": _holder()},
                value_objects={
                    ADDRESS: {name: _holder(kind, "app.Geo", **extra)},
                    "app.Geo": geo,
                },
            )

        report = _classify(
            build("points", {"lat": _field()}),
            build(
                "places",
                {"latitude": _field(renamed_from=["lat"])},
                renamed_from=["points"],
            ),
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "address__points"),
            ("stored_name_changed", "address__points__lat"),
        ]

    def test_a_removed_nested_value_object_has_no_keys_to_compare(self):
        def build(attributes: dict) -> dict:
            return _order_ir(
                {"address": _holder()},
                value_objects={ADDRESS: attributes, "app.Geo": {"lat": _field()}},
            )

        report = _classify(
            build({"city": _field(), "geo": _holder(target="app.Geo")}),
            build({"city": _field()}),
        )
        assert _about(report.breaking_changes) == []
        assert _about(report.breaking_changes, ADDRESS) == [("field_removed", "geo")]

    def test_value_objects_that_hold_each_other_are_visited_once(self):
        def build(attributes: dict) -> dict:
            return _order_ir(
                {"addresses": _holder("value_object_list")},
                value_objects={
                    ADDRESS: {
                        **attributes,
                        "geo": _holder("value_object_list", "app.Geo"),
                    },
                    "app.Geo": {"near": _holder("value_object_list")},
                },
            )

        report = _classify(
            build({"city": _field()}), build({"town": _field(renamed_from=["city"])})
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "addresses__city")
        ]

    def test_a_value_object_that_holds_itself_is_visited_once(self):
        def build(attributes: dict) -> dict:
            parent = _holder("value_object_list")
            return _order_ir(
                {"addresses": _holder("value_object_list")},
                value_objects={ADDRESS: {**attributes, "nearby": parent}},
            )

        report = _classify(
            build({"city": _field()}), build({"town": _field(renamed_from=["city"])})
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "addresses__city")
        ]

    @pytest.mark.parametrize("known_on_the_left", [True, False])
    def test_an_unknown_value_object_records_nothing(self, known_on_the_left):
        known = _order_ir(
            {"address": _holder()}, value_objects={ADDRESS: {"city": _field()}}
        )
        sides = [known, _order_ir({"address": _holder(target="app.Gone")})]
        if not known_on_the_left:
            sides.reverse()
        report = _classify(*sides)
        assert _about(report.breaking_changes) == []
        assert _about(report.safe_changes) == []

    def test_a_renamed_attribute_inside_a_stored_document_is_breaking(self):
        def build(geo: dict) -> dict:
            return _order_ir(
                {"addresses": _holder("value_object_list")},
                value_objects={
                    ADDRESS: {"geo": _holder(target="app.Geo")},
                    "app.Geo": geo,
                },
            )

        report = _classify(
            build({"lat": _field()}), build({"latitude": _field(renamed_from=["lat"])})
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "addresses__geo__lat")
        ]

    def test_a_value_object_outside_every_aggregate_is_found(self):
        def build(attributes: dict) -> dict:
            ir = _order_ir({"address": _holder()})
            ir["value_objects"] = {ADDRESS: {"fields": attributes}}
            return ir

        report = _classify(
            build({"city": _field()}), build({"town": _field(renamed_from=["city"])})
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "address__city")
        ]


class TestAnotherValueObject:
    """A field that gets another value object class compares the attributes of both."""

    @staticmethod
    def _ir(
        name: str, target: str, attributes: dict, holder: dict | None = None, **names
    ) -> dict:
        return _order_ir(
            {name: _holder(target=target, **(holder or {}))},
            models={MEMORY: _model(stored_names=names)},
            value_objects={target: attributes},
        )

    def test_a_field_that_keeps_its_name_reports_each_attribute(self):
        report = _classify(
            self._ir(
                "home",
                "app.A",
                {"city": _field(), "zip": _field(), "floor": _field("Integer")},
            ),
            self._ir(
                "home",
                "app.B",
                {
                    "city": _field(),
                    "need": _field(required=True),
                    "note": _field(),
                    "floor": _field(),
                },
            ),
        )
        assert _about(report.breaking_changes) == [
            ("field_removed", "home__zip"),
            ("field_type_changed", "home__floor"),
            ("required_field_added", "home__need"),
        ]
        assert _about(report.safe_changes) == [("optional_field_added", None)]
        assert report.breaking_changes[0].message == (
            "Field 'home__zip' removed from AGGREGATE 'app.Order'"
        )

    def test_a_renamed_attribute_is_neither_removed_nor_added(self):
        report = _classify(
            self._ir("home", "app.A", {"city": _field()}),
            self._ir("home", "app.B", {"town": _field(renamed_from=["city"])}),
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "home__city")
        ]
        assert _about(report.safe_changes) == []

    def test_an_attribute_removed_as_scheduled_is_safe(self):
        deprecated = {"since": "0.1.0", "removal": "0.3.0"}
        left = self._ir(
            "home", "app.A", {"city": _field(), "zip": _field(deprecated=deprecated)}
        )
        right = self._ir("home", "app.B", {"city": _field()})
        diff = diff_ir(left, right, current_version="0.3.0")
        report = classify_changes(diff, left, right, current_version="0.3.0")
        assert _about(report.breaking_changes) == []
        assert [c.change_type for c in report.safe_changes if c.element_fqn == ORDER]

    def test_a_rename_that_loses_a_required_attribute_breaks_old_readers(self):
        report = _classify(
            self._ir("home", "app.A", {"city": _field(), "zip": _field(required=True)}),
            self._ir(
                "main",
                "app.B",
                {"city": _field()},
                {"renamed_from": ["home"]},
                main__city="home_city",
            ),
        )
        (removal,) = (c for c in report.breaking_changes if c.element_fqn == ORDER)
        assert (removal.backward_safe, removal.forward_safe) == (True, False)

    def test_the_same_attributes_report_nothing(self):
        attributes = {"city": _field(), "zip": _field()}
        report = _classify(
            self._ir("home", "app.A", attributes),
            self._ir("home", "app.B", attributes),
        )
        assert _about(report.breaking_changes) == []
        assert _about(report.safe_changes) == []

    @pytest.mark.parametrize(
        ("holder", "alias", "verdict"),
        [
            ({"nullable": True}, ["home"], "FULL"),
            ({"required": True}, ["home"], "BACKWARD"),
            ({"required": True}, [], "NONE"),
        ],
    )
    def test_a_rename_that_loses_an_attribute_is_not_safe(self, holder, alias, verdict):
        report = _classify(
            self._ir(
                "home",
                "app.A",
                {"city": _field(), "zip": _field(nullable=True)},
                holder,
            ),
            self._ir(
                "main",
                "app.B",
                {"city": _field()},
                {**holder, "renamed_from": alias},
                main__city="home_city",
            ),
        )
        assert _about(report.breaking_changes) == [("field_removed", "home__zip")]
        assert _about(report.safe_changes) == []
        # Each side's own value object is an added and a removed element.
        (removal,) = (c for c in report.breaking_changes if c.element_fqn == ORDER)
        safety = CompatibilityReport(breaking_changes=[removal])
        assert safety.avro_verdict == verdict

    def test_a_rename_that_adds_an_optional_attribute_is_safe(self):
        report = _classify(
            self._ir("home", "app.A", {"city": _field()}),
            self._ir(
                "main",
                "app.B",
                {"city": _field(), "note": _field()},
                main__city="home_city",
            ),
        )
        assert _about(report.breaking_changes) == []
        assert _about(report.safe_changes) == [
            ("field_renamed", None),
            ("optional_field_added", None),
        ]

    def test_a_declared_rename_with_no_shared_attribute_is_not_safe(self):
        report = _classify(
            self._ir("home", "app.A", {"city": _field()}),
            self._ir("main", "app.B", {"need": _field()}, {"renamed_from": ["home"]}),
        )
        assert _about(report.breaking_changes) == [("field_removed", "home__city")]
        assert _about(report.safe_changes) == [("optional_field_added", None)]

    @staticmethod
    def _nested_ir(kind: str, target: str, geo: dict) -> dict:
        extra = {} if kind == "value_object" else {"content_type": target}
        return _order_ir(
            {"address": _holder()},
            value_objects={
                ADDRESS: {"geo": _holder(kind, target, **extra)},
                target: geo,
            },
        )

    def test_a_nested_value_object_reports_each_attribute(self):
        report = _classify(
            self._nested_ir("value_object", "app.A", {"lat": _field(), "z": _field()}),
            self._nested_ir(
                "value_object",
                "app.B",
                {
                    "latitude": _field(renamed_from=["lat"]),
                    "need": _field(required=True),
                },
            ),
        )
        assert _about(report.breaking_changes) == [
            ("stored_name_changed", "address__geo__lat"),
            ("field_removed", "address__geo__z"),
            ("required_field_added", "address__geo__need"),
        ]

    @pytest.mark.parametrize("known_on_the_left", [True, False])
    def test_a_nested_value_object_unknown_on_one_side_reports_nothing(
        self, known_on_the_left
    ):
        sides = [
            self._nested_ir("value_object", "app.A", {"lat": _field()}),
            self._nested_ir("value_object", "app.Gone", {}),
        ]
        if not known_on_the_left:
            sides.reverse()
        report = _classify(*sides)
        assert _about(report.breaking_changes) == []
        assert _about(report.safe_changes) == []

    def test_a_nested_value_object_that_keeps_an_attribute_reports_nothing(self):
        report = _classify(
            self._nested_ir("value_object", "app.A", {"lat": _field()}),
            self._nested_ir("value_object", "app.B", {"lat": _field()}),
        )
        assert _about(report.breaking_changes) == []
        assert _about(report.safe_changes) == []

    def test_a_value_object_that_stops_holding_itself_compares_the_new_class(self):
        def build(nearest: str) -> dict:
            return _order_ir(
                {"addresses": _holder("value_object_list")},
                value_objects={
                    ADDRESS: {"city": _field(), "nearest": _holder(target=nearest)},
                    "app.Geo": {"lat": _field()},
                },
            )

        report = _classify(build(ADDRESS), build("app.Geo"))
        assert _about(report.breaking_changes) == [
            ("field_removed", "addresses__nearest__city"),
            ("field_removed", "addresses__nearest__nearest"),
        ]

    def test_a_nested_collection_reports_its_value_type_alone(self):
        report = _classify(
            self._nested_ir("value_object_list", "app.A", {"lat": _field()}),
            self._nested_ir("value_object_list", "app.B", {"need": _field()}),
        )
        assert _about(report.breaking_changes) == []
        assert _about(report.breaking_changes, ADDRESS) == [
            ("field_type_changed", "geo")
        ]


@pytest.mark.no_test_domain
def test_an_ir_compared_with_itself_reports_nothing_and_stays_unchanged():
    ir = IRBuilder(_value_object_domain()).build()
    saved = copy.deepcopy(ir)

    report = _classify(ir, ir)

    assert report.breaking_changes == []
    assert report.safe_changes == []
    assert ir == saved


@pytest.mark.no_test_domain
def test_the_default_names_match_those_the_builder_records():
    """Adding a model reports only the name it changes, since every other name is the default."""
    ir = IRBuilder(_value_object_domain()).build()
    ((fqn, cluster),) = ir["clusters"].items()
    without_model = {
        **ir,
        "clusters": {fqn: {**cluster, "database_models": {}}},
    }

    report = _classify(without_model, ir)

    (change,) = report.breaking_changes
    assert "from 'address_street' to 'strt'" in change.message


def _child_list_ir(base: type) -> dict:
    """Return the IR of an ``Order`` with a list of ``Item`` and the identifier of *base*."""
    domain = Domain(name="Links", root_path=".")

    class Order(base, domain=domain):
        items: list["Item"] = field(default_factory=list)

    class Item(Entity, domain=domain, part_of=Order):
        sku: str | None = None

    domain.init(traverse=False)
    return IRBuilder(domain).build()


@pytest.mark.no_test_domain
def test_a_renamed_identifier_leaves_the_link_of_an_annotated_child():
    """The child stores the link as ``order_id``, whatever the identifier is called."""

    class ByCode(Aggregate, abstract=True):
        code: str = field(identifier=True, max_length=50)

    class ByNumber(Aggregate, abstract=True):
        number: str = field(identifier=True, max_length=50)

    left, right = _child_list_ir(ByCode), _child_list_ir(ByNumber)

    def link(ir: dict) -> str:
        (cluster,) = ir["clusters"].values()
        (item,) = cluster["entities"].values()
        return item["fields"]["order"]["linked_attribute"]

    assert (link(left), link(right)) == ("code", "number")
    report = _classify(left, right)
    assert "stored_name_changed" not in {c.change_type for c in report.breaking_changes}


def _modelled_child_ir(
    identifier: str, *, link: object = None, column: str | None = None
) -> dict:
    """Return the IR of a ``Product`` with *identifier* and a database model for its ``Part``.

    *link* replaces the annotated field that holds the parts, and *column*
    renames ``product_id``.
    """
    domain = Domain(name="ModelledLinks", root_path=".")

    class Part(Entity, part_of="Product"):
        name: str

    namespace: dict = {
        "__annotations__": {identifier: str},
        identifier: field(identifier=True, max_length=20),
    }
    if link is None:
        namespace["__annotations__"]["parts"] = list[Part]
        namespace["parts"] = field(default_factory=list)
    else:
        namespace["parts"] = link
    Product = type("Product", (Aggregate,), namespace)
    PartModel = type(
        "PartModel",
        (DatabaseModel,),
        {} if column is None else {"product_id": column},
        part_of=Part,
        database_type="memory",
    )
    domain.register(Product)
    domain.register(Part)
    domain.register(PartModel)
    domain.init(traverse=False)
    ir = IRBuilder(domain).build()
    domain.close()
    return ir


def _two_link_ir(
    identifier: str,
    *,
    annotated: bool = True,
    has_many: bool = True,
    annotated_first: bool = True,
    declares_link: bool = False,
    **columns: str,
) -> dict:
    """Return the IR of a ``Product`` that can hold its ``Part`` through two fields.

    *columns* are the renames in the database model of ``Part``. With
    *declares_link*, ``Part`` declares ``product_<identifier>`` as a field.
    """
    domain = Domain(name="TwoLinks", root_path=".")
    link = f"product_{identifier}"
    declared = {link: FieldSpec(str, max_length=20)} if declares_link else {}
    Part = type(
        "Part",
        (Entity,),
        {"name": FieldSpec(str, max_length=255), **declared},
        part_of="Product",
    )

    namespace: dict = {
        "__annotations__": {identifier: str},
        identifier: field(identifier=True, max_length=20),
    }
    if annotated and annotated_first:
        namespace["parts"] = field(default_factory=list)
    if has_many:
        namespace["spares"] = _HasMany("Part", via=link if declares_link else None)
    if annotated:
        namespace["__annotations__"]["parts"] = list[Part]
        namespace.setdefault("parts", field(default_factory=list))
    Product = type("Product", (Aggregate,), namespace)
    PartModel = type(
        "PartModel", (DatabaseModel,), columns, part_of=Part, database_type="memory"
    )
    domain.register(Product)
    domain.register(Part)
    domain.register(PartModel)
    domain.init(traverse=False)
    ir = IRBuilder(domain).build()
    domain.close()
    return ir


def _part_entry(ir: dict) -> dict:
    (part,) = (
        entity
        for cluster in ir["clusters"].values()
        for fqn, entity in cluster["entities"].items()
        if fqn.endswith("Part")
    )
    return part


def _product_reference(ir: dict) -> dict:
    return _part_entry(ir)["fields"]["product"]


def _without_links(ir: dict) -> dict:
    """Return a copy of *ir* whose references record no ``links``."""
    older = copy.deepcopy(ir)
    for entry in _part_entry(older)["fields"].values():
        entry.pop("links", None)
    return older


def _stored_name_changes(left: dict, right: dict) -> list[str]:
    return [
        change.message
        for change in _classify(left, right).breaking_changes
        if change.change_type == "stored_name_changed"
        and change.element_fqn.endswith("Part")
    ]


@pytest.mark.no_test_domain
class TestTheLinkOfAModelledChild:
    @pytest.mark.parametrize(
        ("column", "recorded"),
        [(None, None), ("ref", {"product_id": "ref"})],
    )
    def test_the_model_records_a_renamed_link_alone(self, column, recorded):
        ir = _modelled_child_ir("sku", column=column)

        assert _model_entry(ir, "PartModel").get("stored_names") == recorded
        validate(ir, load_schema())

    @pytest.mark.parametrize(
        ("old", "new"), [("sku", "code"), ("id", "sku"), ("sku", "id")]
    )
    def test_another_identifier_name_leaves_the_link(self, old, new):
        left, right = _modelled_child_ir(old), _modelled_child_ir(new)

        assert _stored_name_changes(left, right) == []

    @pytest.mark.parametrize("new", ["sku", "code"])
    def test_a_link_recorded_under_the_identifier_name_is_the_same_link(self, new):
        left = _without_links(_modelled_child_ir("sku"))
        _model_entry(left, "PartModel")["stored_names"] = {"product_sku": "product_id"}

        assert _stored_name_changes(left, _modelled_child_ir(new)) == []

    @pytest.mark.parametrize("identifier", ["sku", "id"])
    def test_a_rename_of_the_link_is_reported_once(self, identifier):
        (message,) = _stored_name_changes(
            _modelled_child_ir(identifier), _modelled_child_ir(identifier, column="ref")
        )

        assert "from 'product_id' to 'ref'" in message

    def test_the_link_of_a_has_many_child_follows_the_identifier(self):
        (message,) = _stored_name_changes(
            _modelled_child_ir("sku", link=_HasMany("Part")),
            _modelled_child_ir("code", link=_HasMany("Part")),
        )

        assert "from 'product_sku' to 'product_code'" in message

    def test_a_field_of_the_child_with_the_link_name_is_not_the_link(self):
        """``product_id`` is a field of ``Part``, so its rename says nothing of the link."""

        def build(column: str) -> dict:
            product = {
                "kind": "reference",
                "target": ORDER,
                "linked_attribute": "sku",
                "auto_generated": True,
            }
            model = _model("app.Part", stored_names={"product_id": column})
            return _order_ir(
                entities={
                    "app.Part": {"fields": {"product": product, "product_id": _field()}}
                },
                models={"app.PartModel": model},
            )

        report = _classify(build("product_id"), build("label"))

        assert _about(report.breaking_changes, "app.Part") == [
            ("stored_name_changed", "product_id")
        ]


@pytest.mark.no_test_domain
class TestAModelledChildWithTwoLinks:
    """``Product`` holds ``Part`` through ``product_id`` and ``product_<identifier>``."""

    @pytest.mark.parametrize("declares_link", [True, False])
    @pytest.mark.parametrize("annotated_first", [True, False])
    def test_the_reference_records_both_links(self, annotated_first, declares_link):
        ir = _two_link_ir(
            "sku", annotated_first=annotated_first, declares_link=declares_link
        )

        assert _product_reference(ir)["links"] == {
            "product_id": "product_id",
            "product_sku": "product_sku",
        }
        assert "stored_names" not in _model_entry(ir, "PartModel")
        validate(ir, load_schema())

    @pytest.mark.parametrize("annotated_first", [True, False])
    @pytest.mark.parametrize("link", ["product_id", "product_sku"])
    @pytest.mark.parametrize("old", [None, "old"])
    def test_a_new_stored_name_of_either_link_is_reported_once(
        self, link, old, annotated_first
    ):
        left = _two_link_ir(
            "sku", annotated_first=annotated_first, **({link: old} if old else {})
        )
        right = _two_link_ir("sku", annotated_first=annotated_first, **{link: "new"})

        (message,) = _stored_name_changes(left, right)

        assert f"from '{old or link}' to 'new'" in message

    def test_a_new_stored_name_of_a_declared_link_names_its_field(self):
        left = _two_link_ir("sku", declares_link=True, product_sku="old")
        right = _two_link_ir("sku", declares_link=True, product_sku="new")

        (message,) = _stored_name_changes(left, right)

        assert "Field 'product_sku' changes its stored name from 'old' to 'new'" in (
            message
        )

    def test_another_identifier_name_moves_only_the_has_many_link(self):
        (message,) = _stored_name_changes(_two_link_ir("sku"), _two_link_ir("code"))

        assert "from 'product_sku' to 'product_code'" in message

    @pytest.mark.parametrize("dropped", ["annotated", "has_many"])
    def test_a_second_link_leaves_the_first_in_place(self, dropped):
        one, both = _two_link_ir("sku", **{dropped: False}), _two_link_ir("sku")

        assert _stored_name_changes(one, both) == []
        assert _stored_name_changes(both, one) == []

    def test_a_second_link_leaves_a_renamed_first_link_in_place(self):
        one = _two_link_ir("sku", annotated=False, product_sku="ref")
        both = _two_link_ir("sku", product_sku="ref")

        assert _stored_name_changes(one, both) == []
        assert _stored_name_changes(both, one) == []


def _holding_ir(
    holders: dict[str, object],
    *,
    identifier: str = "sku",
    declared: tuple[str, ...] = (),
    columns: dict[str, str] | None = None,
    modelled: bool = True,
) -> dict:
    """Return the IR of a ``Product`` that holds ``Part`` through *holders*.

    A holder is a ``_HasMany``, or the ``via`` of an annotated list, which can be
    ``None``. *declared* names the fields of ``Part``, and *columns* are the
    renames in its database model, which *modelled* leaves out when it is false.
    """
    domain = Domain(name="Holding", root_path=".")
    Part = type(
        "Part",
        (Entity,),
        {name: FieldSpec(str, max_length=20) for name in ("name", *declared)},
        part_of="Product",
    )
    namespace: dict = {
        "__annotations__": {identifier: str},
        identifier: field(identifier=True, max_length=20),
    }
    for name, holder in holders.items():
        if isinstance(holder, _HasMany):
            namespace[name] = holder
        else:
            namespace["__annotations__"][name] = list[Part]
            options = {} if holder is None else {"via": holder}
            namespace[name] = field(default_factory=list, **options)
    Product = type("Product", (Aggregate,), namespace)
    domain.register(Product)
    domain.register(Part)
    if modelled:
        PartModel = type(
            "PartModel",
            (DatabaseModel,),
            dict(columns or {}),
            part_of=Part,
            database_type="memory",
        )
        domain.register(PartModel)
    domain.init(traverse=False)
    ir = IRBuilder(domain).build()
    domain.close()
    return ir


@pytest.mark.no_test_domain
class TestTheLinksOfAGeneratedReference:
    @pytest.mark.parametrize(
        ("holders", "declared", "links"),
        [
            ({"parts": None}, (), {"product_id": "product_id"}),
            ({"parts": _HasMany("Part")}, (), {"product_sku": "product_sku"}),
            ({"parts": "chief_id"}, (), {"product_sku": "chief_id"}),
            ({"parts": "chief_id"}, ("product_sku",), {"chief_id": "chief_id"}),
            (
                {"parts": None, "spares": "chief_id"},
                (),
                {"product_id": "product_id", "chief_id": "chief_id"},
            ),
            (
                {"parts": "product_id", "spares": _HasMany("Part")},
                (),
                {"product_id": "product_id", "product_sku": "product_sku"},
            ),
            (
                {"parts": _HasMany("Part", via="chief_id")},
                ("chief_id",),
                {"chief_id": "chief_id"},
            ),
        ],
    )
    def test_the_reference_records_the_attribute_of_each_link(
        self, holders, declared, links
    ):
        ir = _holding_ir(holders, declared=declared)

        assert _product_reference(ir)["links"] == links
        validate(ir, load_schema())

    def test_a_declared_reference_records_no_links(self):
        domain = Domain(name="Explicit", root_path=".")

        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=20)
            parts = _HasMany("Part")

        domain.register(Product)

        class Part(Entity, part_of=Product):
            name: str | None = field(max_length=20, default=None)
            product = _Reference(Product)

        domain.register(Part)

        domain.init(traverse=False)

        assert "links" not in _product_reference(IRBuilder(domain).build())
        domain.close()

    def test_a_link_with_a_via_beside_a_has_many_is_compared(self):
        holders = {"parts": "product_id", "spares": _HasMany("Part")}
        left = _holding_ir(holders)

        (renamed,) = _stored_name_changes(
            left, _holding_ir(holders, columns={"product_id": "ref"})
        )
        (moved,) = _stored_name_changes(left, _holding_ir(holders, identifier="code"))

        assert "from 'product_id' to 'ref'" in renamed
        assert "from 'product_sku' to 'product_code'" in moved

    def test_a_link_with_a_via_beside_one_with_no_via_is_compared(self):
        holders = {"parts": None, "spares": "chief_id"}
        left = _holding_ir(holders)

        (message,) = _stored_name_changes(
            left, _holding_ir(holders, columns={"chief_id": "ref"})
        )

        assert "from 'chief_id' to 'ref'" in message
        assert _stored_name_changes(left, _holding_ir(holders, identifier="code")) == []

    def test_a_link_that_moves_to_another_attribute_is_reported(self):
        (message,) = _stored_name_changes(
            _holding_ir({"parts": _HasMany("Part")}), _holding_ir({"parts": None})
        )

        assert "from 'product_sku' to 'product_id'" in message

    @pytest.mark.parametrize(
        ("columns", "changes"),
        [
            ({"zeta": "alpha", "eta": "beta"}, []),
            ({"zeta": "alpha"}, ["from 'beta' to 'eta'"]),
            ({"eta": "beta"}, ["from 'alpha' to 'zeta'"]),
        ],
    )
    def test_renamed_links_pair_by_stored_name_before_order(self, columns, changes):
        """``eta`` sorts before ``zeta``, so the order alone pairs it with ``alpha``."""
        left = _holding_ir({"parts": "alpha", "spares": "beta"})
        right = _holding_ir({"parts": "zeta", "spares": "eta"}, columns=columns)

        messages = _stored_name_changes(left, right)

        assert len(messages) == len(changes)
        for message, change in zip(messages, changes, strict=True):
            assert change in message

    @pytest.mark.parametrize(
        ("before", "after"),
        [
            ({"parts": _HasMany("Part", via="product_sku")}, {"spares": None}),
            ({"parts": None}, {"spares": _HasMany("Part", via="product_sku")}),
        ],
    )
    def test_a_field_added_beside_a_link_leaves_the_link(self, before, after):
        left = _holding_ir(before, declared=("product_sku",))
        right = _holding_ir({**before, **after}, declared=("product_sku",))

        assert _stored_name_changes(left, right) == []
        assert _stored_name_changes(right, left) == []

    @pytest.mark.parametrize("columns", [{}, {"product_sku": "serial"}])
    def test_a_plain_field_with_the_default_name_is_not_the_link(self, columns):
        left = _holding_ir({"parts": None})
        right = _holding_ir({"parts": None}, declared=("product_sku",), columns=columns)

        assert _stored_name_changes(left, right) == []
        assert _stored_name_changes(right, left) == []

    def test_a_plain_field_with_the_default_name_leaves_the_via_link(self):
        left = _holding_ir({"parts": "chief_id"})
        right = _holding_ir({"parts": "chief_id"}, declared=("product_sku",))

        assert _stored_name_changes(left, right) == []
        assert _stored_name_changes(right, left) == []

    def test_a_renamed_via_link_beside_a_field_with_its_default_name_is_reported(self):
        holders = {"parts": "chief_id"}
        declared = ("product_sku",)

        (message,) = _stored_name_changes(
            _holding_ir(holders, declared=declared),
            _holding_ir(holders, declared=declared, columns={"chief_id": "ref"}),
        )

        assert "from 'chief_id' to 'ref'" in message

    @pytest.mark.parametrize(
        "holder", [None, _HasMany("Part"), "chief_id"], ids=["plain", "has_many", "via"]
    )
    def test_the_first_database_model_changes_no_stored_name(self, holder):
        bare = _holding_ir({"parts": holder}, modelled=False)
        modelled = _holding_ir({"parts": holder})

        assert _stored_name_changes(bare, modelled) == []
        assert _stored_name_changes(modelled, bare) == []

    def test_a_link_declared_on_both_sides_is_compared_as_a_field(self):
        """Each ``via`` names a declared field, so neither column moves."""
        declared = ("first_id", "second_id")
        left = _holding_ir(
            {"parts": _HasMany("Part", via="first_id")}, declared=declared
        )
        right = _holding_ir(
            {"parts": _HasMany("Part", via="second_id")}, declared=declared
        )

        assert _stored_name_changes(left, right) == []

    def test_two_parents_whose_link_names_collide_are_told_apart(self):
        """The default link of ``Product`` is the link that ``ProductLine`` has."""

        def build(column: str | None = None) -> dict:
            domain = Domain(name="Colliding", root_path=".")

            class Part(Entity, part_of="Product"):
                name: str

            class ProductLine(Entity, part_of="Product"):
                label: str
                parts: list[Part] = field(default_factory=list)

            class Product(Aggregate):
                line_id: str = field(identifier=True, max_length=20)
                parts: list[Part] = field(default_factory=list)
                lines: list[ProductLine] = field(default_factory=list)

            columns = {} if column is None else {"product_line_id": column}
            PartModel = type(
                "PartModel",
                (DatabaseModel,),
                columns,
                part_of=Part,
                database_type="memory",
            )
            domain.register(Product)
            domain.register(ProductLine)
            domain.register(Part)
            domain.register(PartModel)
            domain.init(traverse=False)
            ir = IRBuilder(domain).build()
            domain.close()
            return ir

        (message,) = _stored_name_changes(build(), build("ref"))

        assert "Field 'product_line' changes" in message
        assert "from 'product_line_id' to 'ref'" in message

    @pytest.mark.parametrize("second", [None, "deputy_id"], ids=["plain", "via"])
    def test_a_second_link_leaves_a_renamed_via_link_in_place(self, second):
        columns = {"chief_id": "ref"}
        left = _holding_ir({"parts": "chief_id"}, columns=columns)
        right = _holding_ir({"parts": "chief_id", "spares": second}, columns=columns)

        assert _stored_name_changes(left, right) == []
        assert _stored_name_changes(right, left) == []

    def test_a_via_added_to_or_dropped_from_the_only_link_is_reported(self):
        without_via = _holding_ir({"parts": None})
        with_via = _holding_ir({"parts": "chief_id"})

        (added,) = _stored_name_changes(without_via, with_via)
        (dropped,) = _stored_name_changes(with_via, without_via)

        assert "from 'product_id' to 'chief_id'" in added
        assert "from 'chief_id' to 'product_id'" in dropped


@pytest.mark.no_test_domain
class TestAnIRThatRecordsNoLinks:
    @pytest.mark.parametrize(
        ("holders", "stored_names"),
        [
            ({"parts": None}, {"product_sku": "product_id"}),
            ({"parts": "chief_id"}, {"product_sku": "chief_id"}),
            ({"parts": _HasMany("Part")}, None),
        ],
    )
    def test_an_unchanged_domain_has_no_change(self, holders, stored_names):
        current = _holding_ir(holders)
        older = _without_links(current)
        entry = _model_entry(older, "PartModel")
        entry.pop("stored_names", None)
        if stored_names:
            entry["stored_names"] = stored_names

        assert _stored_name_changes(older, current) == []
        assert _stored_name_changes(current, older) == []

    def test_a_reference_has_only_the_link_named_for_the_parent_identifier(self):
        older = _without_links(_holding_ir({"parts": _HasMany("Part")}))
        newer = _holding_ir({"parts": None})

        (forward,) = _stored_name_changes(older, newer)
        (backward,) = _stored_name_changes(newer, older)

        assert "from 'product_sku' to 'product_id'" in forward
        assert "from 'product_id' to 'product_sku'" in backward

    def test_a_second_link_leaves_a_renamed_via_link_in_place(self):
        columns = {"chief_id": "ref"}
        older = _without_links(_holding_ir({"parts": "chief_id"}, columns=columns))
        newer = _holding_ir({"parts": "chief_id", "spares": None}, columns=columns)
        assert _model_entry(older, "PartModel")["stored_names"] == {
            "product_sku": "ref"
        }

        assert _stored_name_changes(older, newer) == []
        assert _stored_name_changes(newer, older) == []

    @pytest.mark.parametrize("second", [None, "deputy_id"], ids=["plain", "via"])
    def test_an_ir_at_an_older_schema_compares_no_stored_names(self, second):
        columns = {"chief_id": "ref"}
        older = _without_links(_holding_ir({"parts": "chief_id"}, columns=columns))
        older["ir_version"] = "0.3.0"
        del _model_entry(older, "PartModel")["stored_names"]
        newer = _holding_ir({"parts": "chief_id", "spares": second}, columns=columns)

        assert _stored_name_changes(older, newer) == []
        assert _stored_name_changes(newer, older) == []
