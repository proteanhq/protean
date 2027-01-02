from __future__ import annotations

import re
from collections.abc import Iterator

import pytest

from protean import (
    Aggregate,
    ApplicationService,
    Command,
    CommandHandler,
    DatabaseModel,
    Domain,
    DomainService,
    Entity,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Query,
    QueryHandler,
    Repository,
    Subscriber,
    ValueObject,
)
from protean.exceptions import ConfigurationError
from protean.fields import FieldSpec, auto, field
from protean.ir.builder import IRBuilder
from protean.ir.diff import (
    _check_deprecations,
    _classify_removal,
    breaking_change_messages,
    classify_changes,
    diff_ir,
)
from protean.ir.schema_version import parse_version_tuple
from protean.utils import _normalize_deprecated
from protean.utils.mixins import handle, read


class TestNormalizeDeprecated:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            pytest.param(None, None, id="none"),
            pytest.param(False, None, id="false"),
            pytest.param("0.15", {"since": "0.15"}, id="string_shorthand"),
            pytest.param({"since": "0.15"}, {"since": "0.15"}, id="dict_with_since"),
            pytest.param(
                {"since": "0.15", "removal": "0.18"},
                {"since": "0.15", "removal": "0.18"},
                id="dict_with_since_and_removal",
            ),
            pytest.param(
                {"since": "0.15", "removal": None},
                {"since": "0.15"},
                id="removal_none_means_no_removal_version",
            ),
            pytest.param(
                {"since": "0.15", "removal": "0.18", "note": "Use NewEvent"},
                {"since": "0.15", "removal": "0.18"},
                id="extra_keys_dropped",
            ),
        ],
    )
    def test_returns_normalized_block(
        self, value: object, expected: dict[str, str] | None
    ) -> None:
        assert _normalize_deprecated(value) == expected

    @pytest.mark.parametrize(
        ("value", "match"),
        [
            pytest.param({"removal": "0.18"}, "'since' key", id="dict_missing_since"),
            pytest.param(42, "Invalid `deprecated`", id="invalid_type"),
        ],
    )
    def test_invalid_value_raises(self, value: object, match: str) -> None:
        with pytest.raises(ConfigurationError, match=match):
            _normalize_deprecated(value)

    @pytest.mark.parametrize(
        ("value", "key"),
        [
            ({"since": "0.18", "removal": 0.20}, "removal"),
            ({"since": "0.18", "removal": 1}, "removal"),
            ({"since": 0.20}, "since"),
            ({"since": 15, "removal": "0.20"}, "since"),
        ],
    )
    def test_version_written_as_a_number_raises(
        self, value: dict[str, object], key: str
    ) -> None:
        with pytest.raises(ConfigurationError) as exc_info:
            _normalize_deprecated(value)

        message = str(exc_info.value)
        assert f"The `{key}` version of `deprecated=` is {value[key]!r}" in message
        assert f'"{key}": "0.20"' in message
        assert "0.20 arrives as 0.2" in message

    @pytest.mark.parametrize("version", [True, ["0", "20"]])
    def test_value_that_is_not_a_number_gets_no_number_hint(
        self, version: object
    ) -> None:
        with pytest.raises(ConfigurationError) as exc_info:
            _normalize_deprecated({"since": "0.15", "removal": version})

        message = str(exc_info.value)
        assert f"is {version!r}, which is not a string" in message
        assert "trailing zeros" not in message


class Order(Aggregate):
    pass


class OrderLegacyEvent(
    Event,
    part_of=Order,
    deprecated={"since": "0.15", "removal": "0.18"},
):
    pass


class LegacyCommand(Command, part_of=Order, deprecated="0.15"):
    pass


class LineItem(Entity, part_of=Order, deprecated="0.16"):
    pass


class Money(ValueObject, deprecated="0.15"):
    amount: float
    currency: str


class OrderDeprecatedShorthand(Aggregate, deprecated="0.15"):
    pass


class OrderDeprecatedWithRemoval(
    Aggregate, deprecated={"since": "0.15", "removal": "0.18"}
):
    pass


class DeprecatedOrderView(Projection, deprecated="0.15"):
    order_id: str = auto(identifier=True)


@pytest.mark.no_test_domain
class TestElementDeprecatedOption:
    @pytest.fixture(autouse=True)
    def setup_domain(self) -> Iterator[None]:
        self.domain = Domain(name="TestDeprecated")
        yield
        self.domain.close()

    @pytest.mark.parametrize(
        ("aggregate", "expected"),
        [
            pytest.param(OrderDeprecatedShorthand, {"since": "0.15"}, id="shorthand"),
            pytest.param(
                OrderDeprecatedWithRemoval,
                {"since": "0.15", "removal": "0.18"},
                id="full",
            ),
            pytest.param(Order, None, id="not_deprecated"),
        ],
    )
    def test_aggregate_deprecated(
        self, aggregate: type[Aggregate], expected: dict[str, str] | None
    ) -> None:
        self.domain.register(aggregate)

        assert aggregate.meta_.deprecated == expected

    def test_event_deprecated(self) -> None:

        self.domain.register(Order)

        self.domain.register(OrderLegacyEvent)

        assert OrderLegacyEvent.meta_.deprecated == {
            "since": "0.15",
            "removal": "0.18",
        }

    def test_command_deprecated(self) -> None:

        self.domain.register(Order)

        self.domain.register(LegacyCommand)

        assert LegacyCommand.meta_.deprecated == {"since": "0.15"}

    def test_entity_deprecated(self) -> None:

        self.domain.register(Order)

        self.domain.register(LineItem)

        assert LineItem.meta_.deprecated == {"since": "0.16"}

    def test_value_object_deprecated(self) -> None:

        self.domain.register(Money)

        assert Money.meta_.deprecated == {"since": "0.15"}

    def test_projection_deprecated(self) -> None:
        self.domain.register(DeprecatedOrderView)

        assert DeprecatedOrderView.meta_.deprecated == {"since": "0.15"}

    def test_invalid_deprecated_raises(self) -> None:
        with pytest.raises(ConfigurationError, match="Invalid `deprecated`"):

            class Order(Aggregate, deprecated=42):
                pass


class TestFieldDeprecated:
    @pytest.mark.parametrize(
        ("options", "expected"),
        [
            pytest.param({"deprecated": "0.15"}, {"since": "0.15"}, id="shorthand"),
            pytest.param(
                {"deprecated": {"since": "0.15", "removal": "0.18"}},
                {"since": "0.15", "removal": "0.18"},
                id="full",
            ),
            pytest.param({}, None, id="not_deprecated"),
        ],
    )
    def test_string_field_deprecated(
        self, options: dict[str, object], expected: dict[str, str] | None
    ) -> None:
        assert FieldSpec(str, **options).deprecated == expected

    def test_invalid_deprecated_raises(self) -> None:
        with pytest.raises(ConfigurationError, match="'since' key"):
            FieldSpec(str, deprecated={"removal": "0.18"})

    def test_deprecated_preserved_in_field_attribute(self) -> None:
        from protean.fields.association import _Reference

        field = _Reference("SomeClass", deprecated={"since": "0.15", "removal": "0.18"})
        assert field.deprecated == {"since": "0.15", "removal": "0.18"}


class TestFieldSpecDeprecated:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            pytest.param("0.15", {"since": "0.15"}, id="shorthand"),
            pytest.param(
                {"since": "0.15", "removal": "0.18"},
                {"since": "0.15", "removal": "0.18"},
                id="full",
            ),
        ],
    )
    def test_fieldspec_deprecated(
        self, value: str | dict[str, str], expected: dict[str, str]
    ) -> None:
        from protean.fields.spec import FieldSpec

        assert FieldSpec(str, deprecated=value).deprecated == expected

    def test_fieldspec_deprecated_in_json_schema_extra(self) -> None:
        from protean.fields.spec import FieldSpec

        fs = FieldSpec(str, deprecated={"since": "0.15", "removal": "0.18"})
        kwargs = fs.resolve_field_kwargs()
        extra = kwargs.get("json_schema_extra", {})
        assert extra.get("_deprecated") == {"since": "0.15", "removal": "0.18"}

    def test_fieldspec_not_deprecated_no_extra(self) -> None:
        from protean.fields.spec import FieldSpec

        fs = FieldSpec(str)
        kwargs = fs.resolve_field_kwargs()
        extra = kwargs.get("json_schema_extra", {})
        assert "_deprecated" not in extra


class OrderNotDeprecated(Aggregate, deprecated=False):
    pass


# `Field`, `FieldSpec` and the element decorator all call
# `_normalize_deprecated`, so they accept and reject the same inputs.
@pytest.mark.no_test_domain
class TestNormalizerParity:
    @pytest.fixture(autouse=True)
    def setup_domain(self) -> Iterator[None]:
        self.domain = Domain(name="TestNormalizerParity")
        yield
        self.domain.close()

    @pytest.mark.parametrize(
        "value",
        ["0.15", {"since": "0.15"}, {"since": "0.15", "removal": "0.18"}],
    )
    def test_acceptance_parity(self, value: str | dict[str, str]) -> None:
        from protean.fields.spec import FieldSpec

        fieldspec_result = FieldSpec(str, deprecated=value).deprecated

        class Order(Aggregate, deprecated=value):
            pass

        self.domain.register(Order)

        assert fieldspec_result == Order.meta_.deprecated

    @pytest.mark.parametrize("value", [{"removal": "0.18"}, True, 42])
    def test_rejection_parity(self, value: object) -> None:
        from protean.fields.spec import FieldSpec

        # `match="deprecated"` limits these to the normalizer's own errors, whose
        # messages both mention "deprecated". An unrelated ConfigurationError,
        # such as one from a reordered "unknown option" check, would not match
        # and would fail this test.
        with pytest.raises(ConfigurationError, match="deprecated"):
            FieldSpec(str, deprecated=value)

        with pytest.raises(ConfigurationError, match="deprecated"):
            FieldSpec(str, deprecated=value)

        with pytest.raises(ConfigurationError, match="deprecated"):

            class Order(Aggregate, deprecated=value):
                pass

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (
                {"since": "0.18", "removal": 0.20},
                "The `removal` version of `deprecated=` is 0.2",
            ),
            ({"since": 0.20}, "The `since` version of `deprecated=` is 0.2"),
        ],
    )
    def test_version_written_as_a_number_is_refused_everywhere(
        self, value: dict[str, object], expected: str
    ) -> None:
        from protean.fields.spec import FieldSpec

        with pytest.raises(ConfigurationError, match=re.escape(expected)):
            FieldSpec(str, deprecated=value)

        with pytest.raises(ConfigurationError, match=re.escape(expected)):
            FieldSpec(str, deprecated=value)

        with pytest.raises(ConfigurationError, match=re.escape(expected)):

            class Order(Aggregate, deprecated=value):
                pass

        with pytest.raises(ConfigurationError, match=re.escape(expected)):

            class OrderPlaced(Event, part_of="Order", deprecated=value):
                pass

    def test_deprecated_true_raises_actionable_message(self) -> None:
        with pytest.raises(ConfigurationError, match="Invalid `deprecated`"):
            FieldSpec(str, deprecated=True)

        with pytest.raises(ConfigurationError, match="Invalid `deprecated`"):

            class Order(Aggregate, deprecated=True):
                pass

    def test_deprecated_false_returns_none_everywhere(self) -> None:
        from protean.fields.spec import FieldSpec

        self.domain.register(OrderNotDeprecated)

        assert FieldSpec(str, deprecated=False).deprecated is None
        assert OrderNotDeprecated.meta_.deprecated is None

    def test_fieldspec_missing_since_raises_actionable_message(self) -> None:
        from protean.fields.spec import FieldSpec

        with pytest.raises(ConfigurationError, match="'since' key"):
            FieldSpec(str, deprecated={"removal": "0.18"})

    def test_configuration_error_is_not_a_value_error(self) -> None:
        # Callers that catch ValueError do not catch a field-level `deprecated`
        # error. This is a documented breaking change.
        assert not issubclass(ConfigurationError, ValueError)

    def test_clone_preserves_already_normalized_deprecated(self) -> None:
        # `Field._clone` passes the normalized dict back through the normalizer.
        # An unchanged result shows the normalizer is idempotent.
        # `String()` returns a `FieldSpec`, which has no `_clone`. `ValueObjectList`
        # is a `_Field` subclass. Its constructor needs no extra positional
        # arguments, so `_Field._clone` can rebuild it with `self.__class__(**kwargs)`.
        from protean.fields.basic import ValueObjectList

        field = ValueObjectList(deprecated={"since": "0.15", "removal": "0.18"})
        cloned = field._clone()
        assert cloned.deprecated == {"since": "0.15", "removal": "0.18"}

    def test_reference_field_invalid_deprecated_raises_configuration_error(
        self,
    ) -> None:
        # `_Reference` calls `_Field.__init__` in base.py directly. It is the only
        # `_Field` subclass in this parity suite. The other field-level checks
        # above go through `FieldSpec`.
        from protean.fields.association import _Reference

        with pytest.raises(ConfigurationError, match="deprecated"):
            _Reference("SomeClass", deprecated={"removal": "0.18"})


class DeprecatedOrder(
    Aggregate,
    deprecated={"since": "0.15", "removal": "0.18"},
):
    pass


class CleanOrder(Aggregate):
    pass


class EventOrder(Aggregate):
    pass


class LegacyEvent(Event, part_of=EventOrder, deprecated="0.15"):
    pass


class ContractOrder(Aggregate):
    pass


class LegacyPublishedEvent(
    Event,
    part_of=ContractOrder,
    published=True,
    deprecated={"since": "0.15", "removal": "0.18"},
):
    pass


class FieldOrder(Aggregate):
    name: str | None = None
    old_field: str | None = field(
        deprecated={"since": "0.14", "removal": "0.17"}, default=None
    )


@pytest.mark.no_test_domain
class TestIRBuilderDeprecated:
    @pytest.fixture(autouse=True)
    def setup_domain(self) -> Iterator[None]:
        self.domain = Domain(name="TestIR")
        yield
        self.domain.close()

    @staticmethod
    def _find_cluster(ir: dict, cls: type) -> dict:
        from protean.utils import fqn as get_fqn

        target_fqn = get_fqn(cls)
        return ir["clusters"][target_fqn]

    def test_aggregate_deprecated_in_ir(self) -> None:

        self.domain.register(DeprecatedOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, DeprecatedOrder)
        assert cluster["aggregate"]["deprecated"] == {
            "since": "0.15",
            "removal": "0.18",
        }

    def test_non_deprecated_aggregate_no_key(self) -> None:

        self.domain.register(CleanOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, CleanOrder)
        assert "deprecated" not in cluster["aggregate"]

    def test_event_deprecated_in_ir(self) -> None:

        self.domain.register(EventOrder)

        self.domain.register(LegacyEvent)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, EventOrder)
        event = next(iter(cluster["events"].values()))
        assert event["deprecated"] == {"since": "0.15"}

    def test_field_deprecated_in_ir(self) -> None:
        self.domain.register(FieldOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, FieldOrder)
        fields = cluster["aggregate"]["fields"]
        assert fields["old_field"]["deprecated"] == {
            "since": "0.14",
            "removal": "0.17",
        }
        assert "deprecated" not in fields["name"]

    def test_published_event_deprecated_in_contracts(self) -> None:

        self.domain.register(ContractOrder)

        self.domain.register(LegacyPublishedEvent)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        contracts = ir["contracts"]["events"]
        assert len(contracts) == 1
        assert contracts[0]["deprecated"] == {
            "since": "0.15",
            "removal": "0.18",
        }


class OrderConfirmed(Event, part_of=Order):
    pass


class OrderPlaced(
    Event,
    part_of=Order,
    deprecated={"since": "0.15", "removal": "0.18"},
    superseded_by=OrderConfirmed,
):
    pass


class OrderPlacedDeprecatedWithoutRemoval(
    Event,
    part_of=Order,
    deprecated="0.15",
    superseded_by="OrderConfirmed",
):
    pass


class OrderPlacedWithoutSupersededBy(Event, part_of=Order, deprecated="0.15"):
    pass


@pytest.mark.no_test_domain
class TestIRBuilderSupersededBy:
    @pytest.fixture(autouse=True)
    def setup_domain(self) -> Iterator[None]:
        self.domain = Domain(name="TestSuperseded")
        yield
        self.domain.close()

    @staticmethod
    def _find_cluster(ir: dict, cls: type) -> dict:
        from protean.utils import fqn as get_fqn

        return ir["clusters"][get_fqn(cls)]

    def test_superseded_by_class_emitted_as_fqn_and_named_in_diagnostic(
        self,
    ) -> None:
        from protean.utils import fqn as get_fqn

        self.domain.register(Order)

        self.domain.register(OrderConfirmed)

        self.domain.register(OrderPlaced)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        placed = next(
            e for e in cluster["events"].values() if "OrderPlaced" in e["fqn"]
        )
        assert placed["superseded_by"] == get_fqn(OrderConfirmed)

        dep_diags = [
            d
            for d in ir["diagnostics"]
            if d["code"] == "DEPRECATED_ELEMENT" and "OrderPlaced" in d["message"]
        ]
        assert len(dep_diags) == 1
        assert "superseded by" in dep_diags[0]["message"]
        assert "OrderConfirmed" in dep_diags[0]["message"]

    def test_superseded_by_string_emitted_verbatim(self) -> None:

        self.domain.register(Order)

        self.domain.register(OrderPlacedDeprecatedWithoutRemoval)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        placed = next(iter(cluster["events"].values()))
        assert placed["superseded_by"] == "OrderConfirmed"

    def test_no_successor_in_ir_or_diagnostic_when_unset(self) -> None:

        self.domain.register(Order)

        self.domain.register(OrderPlacedWithoutSupersededBy)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        placed = next(iter(cluster["events"].values()))
        assert "superseded_by" not in placed

        dep_diags = [d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_ELEMENT"]
        assert len(dep_diags) == 1
        assert "superseded by" not in dep_diags[0]["message"]


class DiagOrder(Aggregate, deprecated={"since": "0.15", "removal": "0.18"}):
    pass


class NoRemovalOrder(Aggregate, deprecated="0.15"):
    pass


class FieldDiagOrder(Aggregate):
    name: str | None = None
    old_field: str | None = field(
        deprecated={"since": "0.14", "removal": "0.17"}, default=None
    )


class CleanDiagOrder(Aggregate):
    pass


class MultiOrder(Aggregate, deprecated="0.14"):
    pass


class MultiLegacyEvent(Event, part_of=MultiOrder, deprecated="0.15"):
    pass


@pytest.mark.no_test_domain
class TestIRDiagnosticsDeprecated:
    @pytest.fixture(autouse=True)
    def setup_domain(self) -> Iterator[None]:
        self.domain = Domain(name="TestDiag")
        yield
        self.domain.close()

    def test_deprecated_element_diagnostic(self) -> None:

        self.domain.register(DiagOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        dep_diags = [d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_ELEMENT"]
        assert len(dep_diags) == 1
        assert "deprecated since v0.15" in dep_diags[0]["message"]
        assert "removal in v0.18" in dep_diags[0]["message"]

    def test_deprecated_element_without_removal(self) -> None:

        self.domain.register(NoRemovalOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        dep_diags = [d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_ELEMENT"]
        assert len(dep_diags) == 1
        assert "deprecated since v0.15" in dep_diags[0]["message"]
        assert "removal" not in dep_diags[0]["message"]

    def test_deprecated_field_diagnostic(self) -> None:
        self.domain.register(FieldDiagOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        field_diags = [d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_FIELD"]
        assert len(field_diags) == 1
        assert "FieldDiagOrder.old_field" in field_diags[0]["message"]
        assert "deprecated since v0.14" in field_diags[0]["message"]

    def test_no_deprecated_diagnostics_when_clean(self) -> None:

        self.domain.register(CleanDiagOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        dep_diags = [
            d
            for d in ir["diagnostics"]
            if d["code"] in ("DEPRECATED_ELEMENT", "DEPRECATED_FIELD")
        ]
        assert len(dep_diags) == 0

    def test_multiple_deprecated_elements(self) -> None:

        self.domain.register(MultiOrder)

        self.domain.register(MultiLegacyEvent)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        dep_diags = [d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_ELEMENT"]
        assert len(dep_diags) == 2


class TestClassifyRemoval:
    @pytest.mark.parametrize(
        ("deprecated", "current_version", "expected"),
        [
            pytest.param(None, None, "unexpected_removal", id="no_deprecation"),
            pytest.param(
                {"since": "0.15"}, None, "premature_removal", id="no_removal_version"
            ),
            pytest.param(
                {"since": "0.15", "removal": "0.18"},
                None,
                "premature_removal",
                id="removal_without_current_version",
            ),
            pytest.param(
                {"since": "0.15", "removal": "0.18"},
                "0.16",
                "premature_removal",
                id="current_before_removal",
            ),
            pytest.param(
                {"since": "0.15", "removal": "0.18"},
                "0.18",
                "expected_removal",
                id="current_at_removal",
            ),
            pytest.param(
                {"since": "0.15", "removal": "0.18"},
                "0.19",
                "expected_removal",
                id="current_after_removal",
            ),
        ],
    )
    def test_classifies_removal(
        self,
        deprecated: dict[str, str] | None,
        current_version: str | None,
        expected: str,
    ) -> None:
        assert _classify_removal(deprecated, current_version=current_version) == (
            expected
        )

    def test_versions_that_cannot_be_ordered_are_premature(self) -> None:
        # ``"1.x"`` parses to ``(1, "x")``. ``0`` and ``"x"`` are not both
        # numbers, so the removal cannot be confirmed as past due.
        result = _classify_removal(
            {"since": "0.15", "removal": "1.x"},
            current_version="1.0",
        )
        assert result == "premature_removal"

    @pytest.mark.parametrize(
        ("removal", "current_version", "expected"),
        [
            ("2.3.0", "2.3", "expected_removal"),
            ("2.3", "2.3.0", "expected_removal"),
            ("2.3", "2.2.9", "premature_removal"),
            ("2.3.1", "2.3", "premature_removal"),
            ("2.3", "v2.3", "premature_removal"),
            ("2.3", "2.3rc1", "premature_removal"),
            ("2.3", "2.3.rc1", "premature_removal"),
            ("2.3.rc1", "2.3", "premature_removal"),
            ("2.3", "2.3.post1", "premature_removal"),
            ("2.3", "2.4.post1", "expected_removal"),
        ],
    )
    def test_a_missing_segment_counts_as_zero(
        self, removal: str, current_version: str, expected: str
    ) -> None:
        deprecated = {"since": "2.0", "removal": removal}
        assert _classify_removal(deprecated, current_version) == expected

    @pytest.mark.parametrize(
        ("removal", "current_version", "expected"),
        [
            ("v10.0", "v9.9", "premature_removal"),
            ("v9.9", "v10.0", "premature_removal"),
            ("2.10rc1", "2.9rc1", "premature_removal"),
            ("not-a-version", "also-bad", "premature_removal"),
            ("also-bad", "not-a-version", "premature_removal"),
            ("v2.3", "v2.3", "expected_removal"),
            ("v2.3", "v2.4", "expected_removal"),
            ("2.3rc1", "2.3rc1", "expected_removal"),
        ],
    )
    def test_text_segments_that_differ_cannot_be_ordered(
        self, removal: str, current_version: str, expected: str
    ) -> None:
        deprecated = {"since": "2.0", "removal": removal}
        assert _classify_removal(deprecated, current_version) == expected

    @pytest.mark.parametrize("removal", ["", " "])
    @pytest.mark.parametrize("current_version", [None, "", " ", "9.0"])
    def test_a_blank_removal_version_counts_as_absent(
        self, removal: str, current_version: str | None
    ) -> None:
        deprecated = {"since": "2.0", "removal": removal}
        assert _classify_removal(deprecated, current_version) == "premature_removal"


def _element(element_type: str, fqn: str, **extra: object) -> dict:
    return {"element_type": element_type, "fqn": fqn, "fields": {}, **extra}


def _ir_with(path: str, deprecated: object) -> tuple[dict, str]:
    """Return an IR holding *deprecated* at *path*, and the subject an error names for it."""
    ir: dict = {
        "clusters": {},
        "projections": {},
        "flows": {},
        "contracts": {"events": []},
    }
    if path == "aggregate":
        aggregate = _element("AGGREGATE", "app.Order", deprecated=deprecated)
        ir["clusters"]["app.Order"] = {"aggregate": aggregate}
        return ir, "AGGREGATE 'app.Order'"
    if path == "aggregate field":
        aggregate = _element("AGGREGATE", "app.Order")
        aggregate["fields"]["legacy"] = {"kind": "standard", "deprecated": deprecated}
        ir["clusters"]["app.Order"] = {"aggregate": aggregate}
        return ir, "field 'legacy' of AGGREGATE 'app.Order'"
    if path == "entity field":
        entity = _element("ENTITY", "app.LineItem")
        entity["fields"]["legacy"] = {"kind": "standard", "deprecated": deprecated}
        ir["clusters"]["app.Order"] = {
            "aggregate": _element("AGGREGATE", "app.Order"),
            "entities": {"app.LineItem": entity},
        }
        return ir, "field 'legacy' of ENTITY 'app.LineItem'"
    if path in ("command field", "value object field"):
        section, element_type, fqn = {
            "command field": ("commands", "COMMAND", "app.PlaceOrder"),
            "value object field": ("value_objects", "VALUE_OBJECT", "app.Address"),
        }[path]
        element = _element(element_type, fqn)
        element["fields"]["legacy"] = {"kind": "standard", "deprecated": deprecated}
        ir["clusters"]["app.Order"] = {
            "aggregate": _element("AGGREGATE", "app.Order"),
            section: {fqn: element},
        }
        return ir, f"field 'legacy' of {element_type} '{fqn}'"
    if path == "published event":
        ir["contracts"]["events"].append(
            {
                "fqn": "app.OrderPlaced",
                "type": "App.OrderPlaced.v1",
                "deprecated": deprecated,
            }
        )
        return ir, "published event 'App.OrderPlaced.v1'"
    if path == "published event field":
        ir["contracts"]["events"].append(
            {
                "fqn": "app.OrderPlaced",
                "type": "App.OrderPlaced.v1",
                "fields": {"legacy": {"kind": "standard", "deprecated": deprecated}},
            }
        )
        return ir, "field 'legacy' of published event 'App.OrderPlaced.v1'"
    if path == "projection":
        ir["projections"]["app.Summary"] = {
            "projection": _element("PROJECTION", "app.Summary", deprecated=deprecated)
        }
        return ir, "PROJECTION 'app.Summary'"
    if path == "projector":
        ir["projections"]["app.Summary"] = {
            "projection": _element("PROJECTION", "app.Summary"),
            "projectors": {
                "app.SummaryProjector": _element(
                    "PROJECTOR", "app.SummaryProjector", deprecated=deprecated
                )
            },
        }
        return ir, "PROJECTOR 'app.SummaryProjector'"
    if path == "subscriber":
        ir["flows"]["subscribers"] = {
            "app.Payments": _element(
                "SUBSCRIBER", "app.Payments", deprecated=deprecated
            )
        }
        return ir, "SUBSCRIBER 'app.Payments'"
    if path == "unplaced value object":
        ir["value_objects"] = {
            "app.Address": _element(
                "VALUE_OBJECT", "app.Address", deprecated=deprecated
            )
        }
        return ir, "VALUE_OBJECT 'app.Address'"
    assert path == "domain service"
    ir["flows"]["domain_services"] = {
        "app.Pricing": _element("DOMAIN_SERVICE", "app.Pricing", deprecated=deprecated)
    }
    return ir, "DOMAIN_SERVICE 'app.Pricing'"


_PATHS = [
    "aggregate",
    "aggregate field",
    "entity field",
    "command field",
    "value object field",
    "unplaced value object",
    "published event",
    "published event field",
    "projection",
    "projector",
    "domain service",
    "subscriber",
]


class TestDiffChecksEveryDeprecatedBlock:
    @pytest.mark.parametrize("path", _PATHS)
    @pytest.mark.parametrize("side", ["left", "right"])
    def test_number_is_refused_when_nothing_is_removed(
        self, path: str, side: str
    ) -> None:
        bad, subject = _ir_with(path, {"since": "0.15", "removal": 0.2})
        good, _ = _ir_with(path, {"since": "0.15", "removal": "0.20"})
        left, right = (bad, good) if side == "left" else (good, bad)

        expected = f"The `removal` version of {subject} in the {side} IR is 0.2"
        with pytest.raises(ConfigurationError, match=re.escape(expected)):
            diff_ir(left, right)
        with pytest.raises(ConfigurationError, match=re.escape(expected)):
            classify_changes({}, left, right)

    @pytest.mark.parametrize(
        ("deprecated", "problem"),
        [
            ({"since": 0.2}, "The `since` version of {where} is 0.2"),
            ({"since": "0.15", "removal": 1}, "The `removal` version of {where} is 1"),
            (
                "0.15",
                "The `deprecated` value of {where} is '0.15', which is not an object",
            ),
            (
                False,
                "The `deprecated` value of {where} is False, which is not an object",
            ),
            (
                {"removal": "0.20"},
                "The `deprecated` value of {where} has no `since` version",
            ),
            ({}, "The `deprecated` value of {where} has no `since` version"),
        ],
    )
    def test_malformed_block_is_refused(self, deprecated: object, problem: str) -> None:
        ir, subject = _ir_with("aggregate field", deprecated)
        expected = problem.format(where=f"{subject} in the left IR")

        with pytest.raises(ConfigurationError, match=re.escape(expected)):
            diff_ir(ir, ir)

    @pytest.mark.parametrize("path", _PATHS)
    @pytest.mark.parametrize(
        "deprecated",
        [
            None,
            {"since": "0.15"},
            {"since": "0.15", "removal": None},
            {"since": "0.15", "removal": "0.20"},
        ],
    )
    def test_well_formed_block_is_accepted(self, path: str, deprecated: object) -> None:
        ir, _ = _ir_with(path, deprecated)

        assert diff_ir(ir, ir)["summary"]["has_changes"] is False
        assert not classify_changes({}, ir, ir).breaking_changes

    @pytest.mark.parametrize(
        "shape",
        [
            {"clusters": {"app.Order": {"aggregate": None, "entities": None}}},
            {"clusters": {"app.Order": {"entities": {"app.LineItem": None}}}},
            {"clusters": {"app.Order": {"aggregate": {"fields": None}}}},
            {"clusters": {"app.Order": {"aggregate": {"fields": ["id"]}}}},
            {"clusters": {"app.Order": {"aggregate": {"fields": {"id": "Auto"}}}}},
            {"projections": {"app.Summary": {"projectors": None}}},
            {"flows": {"domain_services": None}},
            {"contracts": {"events": ["app.OrderPlaced"]}},
        ],
    )
    def test_shape_that_is_not_an_object_is_left_to_the_diff(self, shape: dict) -> None:
        _check_deprecations(shape, "left")

    def test_field_named_deprecated_is_not_read_as_a_block(self) -> None:
        ir, _ = _ir_with("aggregate", None)
        ir["clusters"]["app.Order"]["aggregate"]["fields"]["deprecated"] = {
            "kind": "standard",
            "type": "Boolean",
        }

        assert diff_ir(ir, ir)["summary"]["has_changes"] is False

    @pytest.mark.parametrize("current_version", [0.2, 1])
    def test_current_version_written_as_a_number_is_refused(
        self, current_version: object
    ) -> None:
        ir, _ = _ir_with("aggregate", None)
        expected = f"current_version is {current_version!r}, which is not a string"

        with pytest.raises(ConfigurationError, match=re.escape(expected)):
            diff_ir(ir, ir, current_version=current_version)  # type: ignore[arg-type]
        with pytest.raises(ConfigurationError, match=re.escape(expected)):
            classify_changes({}, ir, ir, current_version=current_version)  # type: ignore[arg-type]


class TestDiffIRDeprecation:
    @staticmethod
    def _make_ir(events: list[dict]) -> dict:
        return {
            "clusters": {},
            "projections": {},
            "flows": {"domain_services": {}, "process_managers": {}, "subscribers": {}},
            "contracts": {"events": events},
            "diagnostics": [],
            "domain": {"name": "Test"},
        }

    def test_remove_non_deprecated_event_is_breaking(self) -> None:
        left = self._make_ir(
            [{"fqn": "app.OrderPlaced", "type": "App.OrderPlaced.v1", "fields": {}}]
        )
        right = self._make_ir([])

        result = diff_ir(left, right)
        breaking = result["contracts"].get("breaking_changes", [])
        assert len(breaking) == 1
        assert breaking[0]["classification"] == "unexpected_removal"

    def test_remove_deprecated_event_before_removal_is_breaking(self) -> None:
        left = self._make_ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {},
                    "deprecated": {"since": "0.15", "removal": "0.18"},
                }
            ]
        )
        right = self._make_ir([])

        result = diff_ir(left, right, current_version="0.16")
        breaking = result["contracts"].get("breaking_changes", [])
        assert len(breaking) == 1
        assert breaking[0]["classification"] == "premature_removal"

    def test_remove_deprecated_event_at_removal_is_safe(self) -> None:
        left = self._make_ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {},
                    "deprecated": {"since": "0.15", "removal": "0.18"},
                }
            ]
        )
        right = self._make_ir([])

        result = diff_ir(left, right, current_version="0.18")
        breaking = result["contracts"].get("breaking_changes", [])
        assert len(breaking) == 0
        expected = result["contracts"].get("expected_removals", [])
        assert len(expected) == 1
        assert expected[0]["classification"] == "expected_removal"
        assert result["summary"]["has_breaking_changes"] is False

    def test_remove_deprecated_field_before_removal_is_breaking(self) -> None:
        left = self._make_ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {
                        "old_field": {
                            "kind": "standard",
                            "type": "String",
                            "deprecated": {"since": "0.14", "removal": "0.17"},
                        }
                    },
                }
            ]
        )
        right = self._make_ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {},
                }
            ]
        )

        result = diff_ir(left, right, current_version="0.15")
        breaking = result["contracts"].get("breaking_changes", [])
        assert len(breaking) == 1
        assert breaking[0]["classification"] == "premature_removal"
        assert breaking[0]["field"] == "old_field"

    def test_remove_deprecated_field_at_removal_is_safe(self) -> None:
        left = self._make_ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {
                        "old_field": {
                            "kind": "standard",
                            "type": "String",
                            "deprecated": {"since": "0.14", "removal": "0.17"},
                        }
                    },
                }
            ]
        )
        right = self._make_ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {},
                }
            ]
        )

        result = diff_ir(left, right, current_version="0.17")
        breaking = result["contracts"].get("breaking_changes", [])
        assert len(breaking) == 0
        expected = result["contracts"].get("expected_removals", [])
        assert len(expected) == 1

    def test_type_change_of_a_deprecated_event_past_removal_is_still_breaking(
        self,
    ) -> None:
        deprecated = {"since": "0.15", "removal": "0.18"}
        left = self._make_ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v1",
                    "fields": {},
                    "deprecated": deprecated,
                }
            ]
        )
        right = self._make_ir(
            [
                {
                    "fqn": "app.OrderPlaced",
                    "type": "App.OrderPlaced.v2",
                    "fields": {},
                    "deprecated": deprecated,
                }
            ]
        )

        result = diff_ir(left, right, current_version="0.19")
        breaking = result["contracts"].get("breaking_changes", [])
        assert len(breaking) == 1
        assert breaking[0]["type"] == "contract_type_changed"


_DUE = {"since": "2.0", "removal": "2.3"}
_FACTS = " (deprecated since v2.0, scheduled for removal in v2.3)"
_HINT = (
    ". Pass the version you are releasing with --current-version to check it "
    "against the removal version"
)


def _removal_pair(kind: str, deprecated: dict | None) -> tuple[dict, dict, str]:
    """Return an IR, the same IR after one removal, and how its message starts."""
    marked = {"deprecated": deprecated} if deprecated else {}
    event = {"fqn": "app.OrderPlaced", "type": "App.OrderPlaced.v1", "fields": {}}
    legacy = {"legacy": {"kind": "standard", "type": "String", **marked}}
    order = _element("AGGREGATE", "app.Order")

    def ir(**sections: object) -> dict:
        return {"clusters": {}, "contracts": {"events": []}, **sections}

    if kind == "published event":
        return (
            ir(contracts={"events": [{**event, **marked}]}),
            ir(),
            "Published event 'App.OrderPlaced.v1' was removed",
        )
    if kind == "published event field":
        return (
            ir(contracts={"events": [{**event, "fields": legacy}]}),
            ir(contracts={"events": [event]}),
            "Field 'legacy' removed from published event 'App.OrderPlaced.v1'",
        )
    if kind == "element":
        return (
            ir(clusters={"app.Order": {"aggregate": {**order, **marked}}}),
            ir(),
            "AGGREGATE 'app.Order' was removed",
        )
    assert kind == "field"
    return (
        ir(clusters={"app.Order": {"aggregate": {**order, "fields": legacy}}}),
        ir(clusters={"app.Order": {"aggregate": order}}),
        "Field 'legacy' removed from AGGREGATE 'app.Order'",
    )


class TestBreakingRemovalMessage:
    @pytest.mark.parametrize(
        "kind", ["published event", "published event field", "element", "field"]
    )
    @pytest.mark.parametrize(
        ("deprecated", "current_version", "note"),
        [
            pytest.param(_DUE, None, _FACTS + _HINT, id="no_current_version"),
            pytest.param(_DUE, "2.2", _FACTS, id="before_removal"),
            pytest.param(
                {"since": "2.0"},
                None,
                " (deprecated since v2.0, no removal version set)",
                id="no_removal_version",
            ),
            pytest.param(
                {"since": "2.0"},
                "9.0",
                " (deprecated since v2.0, no removal version set)",
                id="no_removal_version_at_a_later_version",
            ),
            pytest.param(
                {"since": "2.0", "removal": " "},
                "9.0",
                " (deprecated since v2.0, no removal version set)",
                id="blank_removal_version",
            ),
            pytest.param(
                _DUE,
                "v2.3",
                f"{_FACTS}. The current version 'v2.3' cannot be compared with "
                "'2.3', because the first segments that differ are not both numbers",
                id="version_with_a_prefix",
            ),
            pytest.param(None, None, "", id="not_deprecated"),
            pytest.param(None, "9.0", "", id="not_deprecated_at_a_later_version"),
        ],
    )
    def test_names_the_option_only_when_it_can_change_the_rating(
        self,
        kind: str,
        deprecated: dict | None,
        current_version: str | None,
        note: str,
    ) -> None:
        left, right, subject = _removal_pair(kind, deprecated)
        diff = diff_ir(left, right, current_version=current_version)
        report = classify_changes(diff, left, right, current_version=current_version)
        assert breaking_change_messages(diff, report) == [subject + note]


class TestParseVersionTuple:
    @pytest.mark.parametrize(
        ("version", "expected"),
        [
            pytest.param("0.15", (0, 15), id="two_segment"),
            pytest.param("1.2.3", (1, 2, 3), id="three_segment"),
            pytest.param("1.2.3rc1", (1, 2, "3rc1"), id="non_numeric_segment"),
            pytest.param("  0.15  ", (0, 15), id="leading_trailing_whitespace"),
        ],
    )
    def test_parses_version(self, version: str, expected: tuple) -> None:
        assert parse_version_tuple(version) == expected

    def test_comparison_ordering(self) -> None:
        assert parse_version_tuple("0.17") < parse_version_tuple("0.18")
        assert parse_version_tuple("0.18") == parse_version_tuple("0.18")
        assert parse_version_tuple("0.19") > parse_version_tuple("0.18")

    def test_comparison_three_segment_vs_two(self) -> None:
        assert parse_version_tuple("0.18") < parse_version_tuple("0.18.1")


class MoneyOfOrder(ValueObject, part_of=Order, deprecated="0.15"):
    amount: float
    currency: str


class PlaceOrder(
    Command,
    part_of=Order,
    deprecated={"since": "0.15", "removal": "0.18"},
):
    pass


class PlaceOrderWithoutDeprecated(Command, part_of=Order):
    pass


class OrderCommandHandler(CommandHandler, part_of=Order, deprecated="0.16"):
    @handle(PlaceOrderWithoutDeprecated)
    def handle_place(self, cmd):
        pass


class OrderPlacedWithoutDeprecated(Event, part_of=Order):
    pass


class OrderEventHandler(EventHandler, part_of=Order, deprecated="0.16"):
    @handle(OrderPlacedWithoutDeprecated)
    def handle_placed(self, event):
        pass


class OrderRepo(Repository, part_of=Order, deprecated="0.16"):
    pass


class OrderModel(DatabaseModel, part_of=Order, deprecated="0.16"):
    pass


class OrderService(ApplicationService, part_of=Order, deprecated="0.16"):
    pass


class OrderView(Projection, deprecated="0.16"):
    order_id: str = auto(identifier=True)


class Inventory(Aggregate):
    pass


class PricingService(
    DomainService,
    part_of=[Order, Inventory],
    deprecated="0.16",
):
    pass


class OrderSubscriber(
    Subscriber,
    broker="default",
    stream="orders",
    deprecated="0.16",
):
    def __call__(self, payload):
        pass


class PMOrder(Aggregate):
    pass


class PMOrderPlaced(Event, part_of=PMOrder):
    order_id: str
    total: float


class OrderFulfillment(
    ProcessManager,
    stream_categories=["pm_order"],
    deprecated="0.16",
):
    order_id: str | None = None

    @handle(PMOrderPlaced, start=True, correlate="order_id")
    def on_order_placed(self, event):
        self.order_id = event.order_id


class OrderDashboard(Projection):
    order_id: str = auto(identifier=True)


class OrderDashboardProjector(
    Projector,
    projector_for=OrderDashboard,
    aggregates=[Order],
    deprecated="0.16",
):
    @handle(OrderPlacedWithoutDeprecated)
    def on_order_placed(self, event):
        pass


class OrderViewWithoutDeprecated(Projection):
    order_id: str = auto(identifier=True)


class GetOrder(Query, part_of=OrderViewWithoutDeprecated, deprecated="0.16"):
    order_id: str


class GetOrderWithoutDeprecated(Query, part_of=OrderViewWithoutDeprecated):
    order_id: str


class OrderQueryHandler(
    QueryHandler, part_of=OrderViewWithoutDeprecated, deprecated="0.16"
):
    @read(GetOrderWithoutDeprecated)
    def by_order(self, query):
        pass


@pytest.mark.no_test_domain
class TestIRBuilderDeprecatedAllElements:
    @pytest.fixture(autouse=True)
    def setup_domain(self) -> Iterator[None]:
        self.domain = Domain(name="TestAllElements")
        yield
        self.domain.close()

    @staticmethod
    def _find_cluster(ir: dict, cls: type) -> dict:
        from protean.utils import fqn as get_fqn

        return ir["clusters"][get_fqn(cls)]

    def test_entity_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(LineItem)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        entity = next(iter(cluster["entities"].values()))
        assert entity["deprecated"] == {"since": "0.16"}

    def test_value_object_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(MoneyOfOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        vo = next(iter(cluster["value_objects"].values()))
        assert vo["deprecated"] == {"since": "0.15"}

    def test_command_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(PlaceOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        cmd = next(iter(cluster["commands"].values()))
        assert cmd["deprecated"] == {"since": "0.15", "removal": "0.18"}

    def test_command_handler_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(PlaceOrderWithoutDeprecated)

        self.domain.register(OrderCommandHandler)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        handler = next(iter(cluster["command_handlers"].values()))
        assert handler["deprecated"] == {"since": "0.16"}

    def test_event_handler_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(OrderPlacedWithoutDeprecated)

        self.domain.register(OrderEventHandler)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        handler = next(iter(cluster["event_handlers"].values()))
        assert handler["deprecated"] == {"since": "0.16"}

    def test_repository_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(OrderRepo)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        repo = next(iter(cluster["repositories"].values()))
        assert repo["deprecated"] == {"since": "0.16"}

    def test_database_model_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(OrderModel)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        model = next(iter(cluster["database_models"].values()))
        assert model["deprecated"] == {"since": "0.16"}

    def test_application_service_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(OrderService)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        cluster = self._find_cluster(ir, Order)
        svc = next(iter(cluster["application_services"].values()))
        assert svc["deprecated"] == {"since": "0.16"}

    def test_projection_deprecated_in_ir(self) -> None:

        self.domain.register(OrderView)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        proj = next(iter(ir["projections"].values()))
        assert proj["projection"]["deprecated"] == {"since": "0.16"}

    def test_domain_service_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(Inventory)

        self.domain.register(PricingService)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        ds = next(iter(ir["flows"]["domain_services"].values()))
        assert ds["deprecated"] == {"since": "0.16"}

    def test_subscriber_deprecated_in_ir(self) -> None:

        self.domain.register(OrderSubscriber)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        sub = next(iter(ir["flows"]["subscribers"].values()))
        assert sub["deprecated"] == {"since": "0.16"}

    def test_process_manager_deprecated_in_ir(self) -> None:

        self.domain.register(PMOrder)

        self.domain.register(PMOrderPlaced)

        self.domain.register(OrderFulfillment)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        pm = next(iter(ir["flows"]["process_managers"].values()))
        assert pm["deprecated"] == {"since": "0.16"}

    def test_projector_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(OrderPlacedWithoutDeprecated)

        self.domain.register(OrderDashboard)

        self.domain.register(OrderDashboardProjector)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        proj = next(iter(ir["projections"].values()))
        projector = next(iter(proj["projectors"].values()))
        assert projector["deprecated"] == {"since": "0.16"}

    def test_query_deprecated_in_ir(self) -> None:

        self.domain.register(OrderViewWithoutDeprecated)

        self.domain.register(GetOrder)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        proj = next(iter(ir["projections"].values()))
        query = next(iter(proj["queries"].values()))
        assert query["deprecated"] == {"since": "0.16"}

    def test_query_handler_deprecated_in_ir(self) -> None:

        self.domain.register(OrderViewWithoutDeprecated)

        self.domain.register(GetOrderWithoutDeprecated)

        self.domain.register(OrderQueryHandler)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        proj = next(iter(ir["projections"].values()))
        qh = next(iter(proj["query_handlers"].values()))
        assert qh["deprecated"] == {"since": "0.16"}


class OldView(Projection, deprecated="0.15"):
    view_id: str = auto(identifier=True)


class OldService(DomainService, part_of=[Order, Inventory], deprecated="0.16"):
    pass


class OrderWithOldField(Aggregate):
    old_field: str | None = field(deprecated="0.14", default=None)


class LineItemDeprecatedWithRemoval(
    Entity,
    part_of=Order,
    deprecated={"since": "0.16", "removal": "0.19"},
):
    pass


@pytest.mark.no_test_domain
class TestIRDiagnosticsDeprecatedExtended:
    @pytest.fixture(autouse=True)
    def setup_domain(self) -> Iterator[None]:
        self.domain = Domain(name="TestDiagExt")
        yield
        self.domain.close()

    def test_deprecated_projection_diagnostic(self) -> None:

        self.domain.register(OldView)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        dep_diags = [d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_ELEMENT"]
        assert len(dep_diags) == 1
        assert "deprecated since v0.15" in dep_diags[0]["message"]

    def test_deprecated_domain_service_diagnostic(self) -> None:

        self.domain.register(Order)

        self.domain.register(Inventory)

        self.domain.register(OldService)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        dep_diags = [d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_ELEMENT"]
        assert len(dep_diags) == 1
        assert "deprecated since v0.16" in dep_diags[0]["message"]

    def test_deprecated_field_without_removal_diagnostic(self) -> None:

        self.domain.register(OrderWithOldField)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        field_diags = [d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_FIELD"]
        assert len(field_diags) == 1
        assert "deprecated since v0.14" in field_diags[0]["message"]
        assert "removal" not in field_diags[0]["message"]

    def test_deprecated_entity_diagnostic(self) -> None:

        self.domain.register(Order)

        self.domain.register(LineItemDeprecatedWithRemoval)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        dep_diags = [d for d in ir["diagnostics"] if d["code"] == "DEPRECATED_ELEMENT"]
        assert len(dep_diags) == 1
        assert "deprecated since v0.16" in dep_diags[0]["message"]
        assert "removal in v0.19" in dep_diags[0]["message"]


class OrderWithName(Aggregate):
    name: str | None = None
    old_name: str | None = field(
        deprecated={"since": "0.14", "removal": "0.17"}, default=None
    )


class PlaceOrderWithOldField(Command, part_of=Order):
    old_field: str | None = field(deprecated="0.14", default=None)


class OrderPlacedPublished(Event, part_of=Order, published=True):
    old_field: str | None = field(
        deprecated={"since": "0.14", "removal": "0.17"}, default=None
    )


@pytest.mark.no_test_domain
class TestIRBuilderFieldDeprecatedResolvedField:
    @pytest.fixture(autouse=True)
    def setup_domain(self) -> Iterator[None]:
        self.domain = Domain(name="TestRFDeprecated")
        yield
        self.domain.close()

    def test_resolved_field_deprecated_in_ir(self) -> None:

        self.domain.register(OrderWithName)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        from protean.utils import fqn as get_fqn

        cluster = ir["clusters"][get_fqn(OrderWithName)]
        fields = cluster["aggregate"]["fields"]
        assert fields["old_name"]["deprecated"] == {
            "since": "0.14",
            "removal": "0.17",
        }
        assert "deprecated" not in fields["name"]

    def test_command_field_deprecated_in_ir(self) -> None:

        self.domain.register(Order)

        self.domain.register(PlaceOrderWithOldField)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        from protean.utils import fqn as get_fqn

        cluster = ir["clusters"][get_fqn(Order)]
        cmd = next(iter(cluster["commands"].values()))
        assert cmd["fields"]["old_field"]["deprecated"] == {"since": "0.14"}

    def test_event_field_deprecated_in_published_contract(self) -> None:

        self.domain.register(Order)

        self.domain.register(OrderPlacedPublished)

        self.domain.init(traverse=False)
        ir = IRBuilder(self.domain).build()

        contracts = ir["contracts"]["events"]
        assert len(contracts) == 1
        assert contracts[0]["fields"]["old_field"]["deprecated"] == {
            "since": "0.14",
            "removal": "0.17",
        }
