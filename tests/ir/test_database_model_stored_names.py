"""The ``stored_names`` key of a database model entry, and the diff rules that read it."""

from collections.abc import Iterator

import pytest
from jsonschema import ValidationError, validate

from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField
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
        name = String(max_length=50)

    class CustomerModel(
        DatabaseModel, part_of=Customer, database_type="memory", domain=domain
    ):
        name = "full_name"

    domain.init(traverse=False)
    return domain


def _plain_domain() -> Domain:
    domain = Domain(name="NoRenames", root_path=".")

    class Customer(Aggregate, domain=domain):
        name = String(max_length=50)

    class CustomerModel(DatabaseModel, part_of=Customer, domain=domain):
        pass

    domain.init(traverse=False)
    return domain


def _value_object_domain() -> Domain:
    domain = Domain(name="ValueObjectNames", root_path=".")

    class Address(ValueObject, domain=domain):
        street = String(max_length=50, referenced_as="strt")
        city = String(max_length=50)

    class Shop(Aggregate, domain=domain):
        address = ValueObjectField(Address)

    class ShopModel(DatabaseModel, part_of=Shop, domain=domain):
        pass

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

    def test_a_value_object_referenced_as_is_recorded(self):
        ir = IRBuilder(_value_object_domain()).build()

        entry = _model_entry(ir, "ShopModel")
        assert entry["stored_names"] == {"address__street": "strt"}
        validate(instance=ir, schema=load_schema())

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
        name = String(max_length=50)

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
            _order_ir({"name": _field()}),
            _order_ir({"full_name": _field(renamed_from=["name"])}),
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
        extra = {"required": True} if required else {}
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

    def test_a_renamed_child_association_keeps_the_alias_rule(self):
        """The parent stores no column for a child, so no stored name decides."""
        report = _classify(
            _order_ir({"items": {"kind": "has_many"}}),
            _order_ir({"lines": {"kind": "has_many", "renamed_from": ["items"]}}),
        )
        assert report.breaking_changes == []
        assert _about(report.safe_changes) == [("field_renamed", None)]

    @pytest.mark.parametrize(
        ("declared", "required", "verdict"),
        [(False, True, "NONE"), (True, True, "BACKWARD"), (False, False, "FULL")],
    )
    def test_the_avro_verdict_of_a_kept_stored_name(self, declared, required, verdict):
        extra = {"required": True} if required else {}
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


class TestChangedStoredName:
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

    def test_a_changed_table_name_with_no_model_is_breaking(self):
        report = _classify(
            _order_ir(schema_name="order"), _order_ir(schema_name="purchase")
        )
        assert _about(report.breaking_changes) == [("stored_name_changed", None)]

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
            self._ir({"city": _field()}),
            self._ir(
                {"town": _field(renamed_from=["city"])},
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
        report = _classify(
            _order_ir(
                {"address": _field()}, value_objects={ADDRESS: {"city": _field()}}
            ),
            _order_ir(
                {"address": _holder()}, value_objects={ADDRESS: {"city": _field()}}
            ),
        )
        assert "stored_name_changed" not in {
            c.change_type for c in report.breaking_changes
        }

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

    def test_an_unknown_value_object_records_nothing(self):
        left = _order_ir({"address": _holder(target="app.Gone")})
        report = _classify(left, _order_ir({"address": _holder(target="app.Gone")}))
        assert report.breaking_changes == []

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


@pytest.mark.no_test_domain
def test_the_default_names_match_those_the_builder_records():
    """Adding a model reports only the ``referenced_as`` name, since every other name is the default."""
    ir = IRBuilder(_value_object_domain()).build()
    ((fqn, cluster),) = ir["clusters"].items()
    without_model = {
        **ir,
        "clusters": {fqn: {**cluster, "database_models": {}}},
    }

    report = _classify(without_model, ir)

    (change,) = report.breaking_changes
    assert "from 'address_street' to 'strt'" in change.message
