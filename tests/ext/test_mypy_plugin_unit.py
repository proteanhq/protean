"""These tests call the plugin's helper functions directly to reach edge cases that a full mypy run rarely triggers."""

import os
import warnings
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from mypy.nodes import SymbolTable

from protean.ext import mypy_plugin
from protean.ext.mypy_plugin import (
    _REEXPORT_MAP,
    DECORATOR_BASE_CLASS_MAP,
    FIELD_TYPE_MAP,
    ProteanPlugin,
    _custom_field_hook,
    _extract_decorator_name,
    _extract_decorator_name_from_expr,
    _field_factory_hook,
    _get_kwarg_bool,
    _has_default,
    _resolve_custom_fullname,
)


class TestReexportMap:
    def test_reexport_map_built(self):
        assert len(_REEXPORT_MAP) > 0
        assert "protean.fields.String" in _REEXPORT_MAP
        assert _REEXPORT_MAP["protean.fields.String"] == "protean.fields.simple.String"

    def test_all_canonical_names_have_reexport(self):
        for canonical in FIELD_TYPE_MAP:
            parts = canonical.split(".")
            if len(parts) >= 4:
                reexported = f"{parts[0]}.{parts[1]}.{parts[-1]}"
                assert reexported in _REEXPORT_MAP


class TestProteanPluginGetFunctionHook:
    def _make_plugin(self):
        from mypy.options import Options

        options = Options()
        return ProteanPlugin(options)

    def _make_ctx(self, type_name="builtins.str"):
        ctx = MagicMock()
        mock_type = MagicMock(name=type_name)
        ctx.api.named_generic_type.return_value = mock_type
        ctx.default_return_type = MagicMock(name="default_return")
        ctx.arg_names = []
        ctx.args = []
        return ctx, mock_type

    def test_canonical_name_returns_hook(self):
        plugin = self._make_plugin()
        hook = plugin.get_function_hook("protean.fields.simple.String")
        assert hook is not None

    def test_canonical_hook_invocation_required(self):
        from mypy.nodes import NameExpr

        plugin = self._make_plugin()
        hook = plugin.get_function_hook("protean.fields.simple.String")
        ctx, mock_type = self._make_ctx()
        # With required=True the hook returns the base type with no Optional.
        true_expr = NameExpr("True")
        true_expr.name = "True"
        ctx.arg_names = [["required"]]
        ctx.args = [[true_expr]]
        result = hook(ctx)
        assert result is mock_type

    def test_reexport_name_returns_hook(self):
        plugin = self._make_plugin()
        hook = plugin.get_function_hook("protean.fields.String")
        assert hook is not None

    def test_reexport_hook_invocation_required(self):
        from mypy.nodes import NameExpr

        plugin = self._make_plugin()
        hook = plugin.get_function_hook("protean.fields.String")
        ctx, mock_type = self._make_ctx()
        true_expr = NameExpr("True")
        true_expr.name = "True"
        ctx.arg_names = [["required"]]
        ctx.args = [[true_expr]]
        result = hook(ctx)
        assert result is mock_type

    def test_unknown_name_returns_none(self):
        plugin = self._make_plugin()
        hook = plugin.get_function_hook("unknown.module.Unknown")
        assert hook is None


class TestFieldFactoryHook:
    def test_type_not_available_fallback(self):
        ctx = MagicMock()
        ctx.api.named_generic_type.side_effect = KeyError("not found")
        ctx.default_return_type = MagicMock(name="default_return")
        ctx.arg_names = []
        ctx.args = []

        result = _field_factory_hook(ctx, "builtins.str", False)
        assert result is ctx.default_return_type

    def test_assertion_error_fallback(self):
        ctx = MagicMock()
        ctx.api.named_generic_type.side_effect = AssertionError("assertion failed")
        ctx.default_return_type = MagicMock(name="default_return")
        ctx.arg_names = []
        ctx.args = []

        result = _field_factory_hook(ctx, "builtins.int", False)
        assert result is ctx.default_return_type


class TestGetKwargBool:
    def _make_ctx(self, arg_names, args):
        ctx = MagicMock()
        ctx.arg_names = arg_names
        ctx.args = args
        return ctx

    def test_true_value(self):
        expr = MagicMock()
        expr.__class__.__name__ = "NameExpr"
        from mypy.nodes import NameExpr

        name_expr = NameExpr("True")
        name_expr.name = "True"

        ctx = self._make_ctx([["required"]], [[name_expr]])
        result = _get_kwarg_bool(ctx, "required", default=False)
        assert result is True

    def test_false_value(self):
        from mypy.nodes import NameExpr

        name_expr = NameExpr("False")
        name_expr.name = "False"

        ctx = self._make_ctx([["required"]], [[name_expr]])
        result = _get_kwarg_bool(ctx, "required", default=True)
        assert result is False

    def test_non_name_expr_returns_default(self):
        expr = MagicMock()
        ctx = self._make_ctx([["required"]], [[expr]])
        result = _get_kwarg_bool(ctx, "required", default=False)
        assert result is False

    def test_missing_arg_returns_default(self):
        ctx = self._make_ctx([["other"]], [[MagicMock()]])
        result = _get_kwarg_bool(ctx, "required", default=True)
        assert result is True


class TestHasDefault:
    def _ctx(self, name: str, expr: object) -> MagicMock:
        ctx = MagicMock()
        ctx.arg_names = [[name]]
        ctx.args = [[expr]]
        return ctx

    def test_present_default(self):
        from mypy.nodes import StrExpr

        assert _has_default(self._ctx("default", StrExpr("x"))) is True

    def test_default_none_is_not_a_default(self):
        from mypy.nodes import NameExpr

        assert _has_default(self._ctx("default", NameExpr("None"))) is False

    def test_missing_default(self):
        from mypy.nodes import NameExpr

        assert _has_default(self._ctx("required", NameExpr("True"))) is False


class TestExtractDecoratorName:
    def test_all_15_decorators_canonical_prefix(self):
        for name in DECORATOR_BASE_CLASS_MAP:
            fullname = f"protean.domain.Domain.{name}"
            assert _extract_decorator_name(fullname) == name

    def test_all_15_decorators_init_prefix(self):
        for name in DECORATOR_BASE_CLASS_MAP:
            fullname = f"protean.domain.__init__.Domain.{name}"
            assert _extract_decorator_name(fullname) == name

    def test_unknown_method_returns_none(self):
        assert _extract_decorator_name("protean.domain.Domain.unknown_method") is None

    def test_unknown_prefix_returns_none(self):
        assert _extract_decorator_name("other.module.Domain.aggregate") is None

    def test_empty_string_returns_none(self):
        assert _extract_decorator_name("") is None

    def test_partial_prefix_returns_none(self):
        assert _extract_decorator_name("protean.domain.Domain") is None


class TestExtractDecoratorNameFromExpr:
    def test_member_expr_known_decorator(self):
        from mypy.nodes import MemberExpr, NameExpr

        receiver = NameExpr("domain")
        expr = MemberExpr(receiver, "aggregate")
        assert _extract_decorator_name_from_expr(expr) == "aggregate"

    def test_call_expr_wrapping_member_expr(self):
        from mypy.nodes import CallExpr, MemberExpr, NameExpr

        receiver = NameExpr("domain")
        member = MemberExpr(receiver, "aggregate")
        call = CallExpr(member, [], [], [])
        assert _extract_decorator_name_from_expr(call) == "aggregate"

    def test_unknown_method_name_returns_none(self):
        from mypy.nodes import MemberExpr, NameExpr

        receiver = NameExpr("domain")
        expr = MemberExpr(receiver, "not_a_decorator")
        assert _extract_decorator_name_from_expr(expr) is None

    def test_name_expr_returns_none(self):
        from mypy.nodes import NameExpr

        expr = NameExpr("aggregate")
        assert _extract_decorator_name_from_expr(expr) is None

    def test_all_15_decorators_via_member_expr(self):
        from mypy.nodes import MemberExpr, NameExpr

        for name in DECORATOR_BASE_CLASS_MAP:
            receiver = NameExpr("domain")
            expr = MemberExpr(receiver, name)
            assert _extract_decorator_name_from_expr(expr) == name


class TestDecoratorBaseClassMap:
    def test_has_18_entries(self):
        assert len(DECORATOR_BASE_CLASS_MAP) == 18

    def test_all_expected_decorators_present(self):
        expected = {
            "aggregate",
            "entity",
            "value_object",
            "command",
            "event",
            "domain_service",
            "command_handler",
            "event_handler",
            "application_service",
            "subscriber",
            "projection",
            "projector",
            "query",
            "query_handler",
            "upcaster",
            "process_manager",
            "repository",
            "database_model",
        }
        assert set(DECORATOR_BASE_CLASS_MAP.keys()) == expected

    def test_base_class_fqns_follow_naming_convention(self):
        for fqn in DECORATOR_BASE_CLASS_MAP.values():
            assert fqn.startswith("protean.core."), (
                f"{fqn} doesn't start with protean.core."
            )
            assert ".Base" in fqn, f"{fqn} doesn't contain '.Base'"

    def test_aggregate_maps_correctly(self):
        assert (
            DECORATOR_BASE_CLASS_MAP["aggregate"]
            == "protean.core.aggregate.BaseAggregate"
        )

    def test_entity_maps_correctly(self):
        assert DECORATOR_BASE_CLASS_MAP["entity"] == "protean.core.entity.BaseEntity"


class TestGetClassDecoratorHook:
    def _make_plugin(self):
        from mypy.options import Options

        options = Options()
        return ProteanPlugin(options)

    def test_known_decorator_returns_hook(self):
        plugin = self._make_plugin()
        hook = plugin.get_class_decorator_hook("protean.domain.Domain.aggregate")
        assert hook is not None
        assert callable(hook)

    def test_all_15_decorators_return_hooks(self):
        plugin = self._make_plugin()
        for name in DECORATOR_BASE_CLASS_MAP:
            hook = plugin.get_class_decorator_hook(f"protean.domain.Domain.{name}")
            assert hook is not None, f"No hook returned for {name}"

    def test_unknown_fullname_returns_none(self):
        plugin = self._make_plugin()
        hook = plugin.get_class_decorator_hook("unknown.module.SomeClass")
        assert hook is None

    def test_get_customize_class_mro_hook_returns_callback(self):
        plugin = self._make_plugin()
        hook = plugin.get_customize_class_mro_hook("any.class.Name")
        assert hook is not None
        assert callable(hook)


class TestIsSubclass:
    def test_is_subclass_when_present(self):
        from protean.ext.mypy_plugin import _is_subclass

        info = MagicMock()
        base_info = MagicMock()
        base_info.fullname = "protean.core.aggregate.BaseAggregate"
        mro_entry = MagicMock()
        mro_entry.fullname = "protean.core.aggregate.BaseAggregate"
        info.mro = [mro_entry]
        assert _is_subclass(info, base_info) is True

    def test_is_subclass_when_absent(self):
        from protean.ext.mypy_plugin import _is_subclass

        info = MagicMock()
        base_info = MagicMock()
        base_info.fullname = "protean.core.aggregate.BaseAggregate"
        mro_entry = MagicMock()
        mro_entry.fullname = "builtins.object"
        info.mro = [mro_entry]
        assert _is_subclass(info, base_info) is False

    def test_is_subclass_empty_mro(self):
        from protean.ext.mypy_plugin import _is_subclass

        info = MagicMock()
        base_info = MagicMock()
        base_info.fullname = "protean.core.aggregate.BaseAggregate"
        info.mro = []
        assert _is_subclass(info, base_info) is False


class TestMakeSymbolTableNode:
    def test_creates_mdef_node(self):
        from mypy.nodes import MDEF, Var

        from protean.ext.mypy_plugin import _make_symbol_table_node

        var = Var("test_var")
        node = _make_symbol_table_node(var)
        assert node.kind == MDEF
        assert node.node is var


class TestMaybeInjectAutoId:
    def test_skips_non_auto_id_decorators(self):
        from protean.ext.mypy_plugin import _maybe_inject_auto_id

        ctx = MagicMock()
        info = MagicMock()
        info.names = {}
        info.mro = [info]
        _maybe_inject_auto_id(ctx, info, "command")
        assert "id" not in info.names

    def test_skips_when_id_already_present(self):
        from protean.ext.mypy_plugin import _maybe_inject_auto_id

        ctx = MagicMock()
        info = MagicMock()
        info.names = {"id": MagicMock()}
        info.mro = [info]
        _maybe_inject_auto_id(ctx, info, "aggregate")
        # ``named_type`` builds the type of an injected id. No call to it means
        # the original id stays.
        ctx.api.named_type.assert_not_called()

    def test_injects_id_for_aggregate(self):
        from unittest.mock import patch

        from protean.ext.mypy_plugin import _maybe_inject_auto_id

        ctx = MagicMock()
        ctx.api.named_type.return_value = MagicMock()
        info = MagicMock()
        info.names = {}
        info.fullname = "test.MyAggregate"
        mro_entry = MagicMock()
        mro_entry.names = {}
        info.mro = [mro_entry]

        # A real Var and symbol table node trigger mypy's internal validation.
        mock_sym = MagicMock()
        with (
            patch("protean.ext.mypy_plugin.Var") as MockVar,
            patch(
                "protean.ext.mypy_plugin._make_symbol_table_node", return_value=mock_sym
            ),
        ):
            MockVar.return_value = MagicMock()
            _maybe_inject_auto_id(ctx, info, "aggregate")
            assert "id" in info.names
            MockVar.assert_called_once()

    def test_injects_id_for_entity(self):
        from unittest.mock import patch

        from protean.ext.mypy_plugin import _maybe_inject_auto_id

        ctx = MagicMock()
        ctx.api.named_type.return_value = MagicMock()
        info = MagicMock()
        info.names = {}
        info.fullname = "test.MyEntity"
        mro_entry = MagicMock()
        mro_entry.names = {}
        info.mro = [mro_entry]

        mock_sym = MagicMock()
        with (
            patch("protean.ext.mypy_plugin.Var") as MockVar,
            patch(
                "protean.ext.mypy_plugin._make_symbol_table_node", return_value=mock_sym
            ),
        ):
            MockVar.return_value = MagicMock()
            _maybe_inject_auto_id(ctx, info, "entity")
            assert "id" in info.names
            MockVar.assert_called_once()

    def test_injects_id_for_projection(self):
        from unittest.mock import patch

        from protean.ext.mypy_plugin import _maybe_inject_auto_id

        ctx = MagicMock()
        ctx.api.named_type.return_value = MagicMock()
        info = MagicMock()
        info.names = {}
        info.fullname = "test.MyProjection"
        mro_entry = MagicMock()
        mro_entry.names = {}
        info.mro = [mro_entry]

        mock_sym = MagicMock()
        with (
            patch("protean.ext.mypy_plugin.Var") as MockVar,
            patch(
                "protean.ext.mypy_plugin._make_symbol_table_node", return_value=mock_sym
            ),
        ):
            MockVar.return_value = MagicMock()
            _maybe_inject_auto_id(ctx, info, "projection")
            assert "id" in info.names
            MockVar.assert_called_once()


class TestInjectBaseClass:
    def test_returns_when_base_sym_is_none(self):
        from protean.ext.mypy_plugin import _inject_base_class

        ctx = MagicMock()
        ctx.api.lookup_fully_qualified_or_none.return_value = None
        ctx.cls.info = MagicMock()
        _inject_base_class(ctx, "protean.core.aggregate.BaseAggregate", "aggregate")

    def test_returns_when_base_sym_node_not_typeinfo(self):
        from protean.ext.mypy_plugin import _inject_base_class

        ctx = MagicMock()
        base_sym = MagicMock()
        base_sym.node = "not a TypeInfo"
        ctx.api.lookup_fully_qualified_or_none.return_value = base_sym
        ctx.cls.info = MagicMock()
        _inject_base_class(ctx, "protean.core.aggregate.BaseAggregate", "aggregate")


class TestCustomizeClassMroCallback:
    def test_no_decorators_does_nothing(self):
        from protean.ext.mypy_plugin import _customize_class_mro_callback

        ctx = MagicMock()
        ctx.cls.decorators = []
        _customize_class_mro_callback(ctx)

    def test_non_matching_decorator_does_nothing(self):
        from mypy.nodes import NameExpr

        from protean.ext.mypy_plugin import _customize_class_mro_callback

        ctx = MagicMock()
        # The callback matches only a ``MemberExpr`` such as ``domain.aggregate``.
        ctx.cls.decorators = [NameExpr("some_decorator")]
        _customize_class_mro_callback(ctx)
        ctx.api.lookup_fully_qualified_or_none.assert_not_called()


class TestCustomFieldHook:
    def test_reexported_name_resolves_to_canonical(self):
        assert (
            _resolve_custom_fullname("protean.fields.Custom")
            == "protean.fields.simple.Custom"
        )

    def test_unrelated_name_does_not_resolve(self):
        assert _resolve_custom_fullname("protean.fields.simple.String") is None

    def test_missing_first_argument_falls_back(self):
        ctx = MagicMock()
        ctx.args = []
        ctx.arg_types = []
        ctx.default_return_type = MagicMock(name="default_return")

        assert _custom_field_hook(ctx) is ctx.default_return_type

    def test_unresolvable_first_argument_falls_back(self):
        from mypy.types import AnyType, TypeOfAny

        ctx = MagicMock()
        ctx.args = [[MagicMock()]]
        ctx.arg_types = [[AnyType(TypeOfAny.special_form)]]
        ctx.default_return_type = MagicMock(name="default_return")

        assert _custom_field_hook(ctx) is ctx.default_return_type

    def test_type_type_argument_is_unwrapped(self):
        """``Custom(Color)`` passed as type[Color] resolves to ``Color | None``."""
        from mypy.nodes import Block, ClassDef, TypeInfo
        from mypy.types import Instance, NoneType, TypeType, UnionType

        class_def = ClassDef("Color", Block([]))
        class_def.fullname = "somewhere.Color"
        info = TypeInfo(SymbolTable(), class_def, "somewhere")
        color = Instance(info, [])

        ctx = MagicMock()
        ctx.args = [[MagicMock()]]
        ctx.arg_types = [[TypeType(color)]]
        ctx.arg_names = []

        result = _custom_field_hook(ctx)
        assert isinstance(result, UnionType)
        assert color in result.items
        assert any(isinstance(item, NoneType) for item in result.items)


def _class_body_statements(source: str) -> dict[str, object]:
    """Parse ``source`` with mypy's parser and key the class body by first name."""
    from mypy.errors import Errors
    from mypy.nodes import AssignmentStmt, ClassDef, NameExpr
    from mypy.options import Options
    from mypy.parse import parse

    options = Options()
    tree = parse(source, "fixture.py", "fixture", Errors(options), options, eager=True)
    class_def = tree.defs[0]
    assert isinstance(class_def, ClassDef)
    statements: dict[str, object] = {}
    for stmt in class_def.defs.body:
        assert isinstance(stmt, AssignmentStmt)
        first = stmt.lvalues[0]
        key = first.name if isinstance(first, NameExpr) else "tuple"
        statements[key] = stmt
    return statements


class TestIsRejectedFieldAnnotation:
    """Which class-body annotations count as annotation-only field declarations."""

    _SOURCE = """
class Order:
    with_kwargs: String(required=True, max_length=50)
    no_kwargs: String()
    association: HasMany(LineItem)
    plain_type: int
    string_annotation: "int"
    bare_field_name: String
    typed_annotation: str = String(required=True)
    arithmetic: 1 + 2
    builtin_call: str()
    first, second = 1, 2
"""

    def _check(self, name: str) -> bool:
        from protean.ext.mypy_plugin import _is_rejected_field_annotation

        return _is_rejected_field_annotation(_class_body_statements(self._SOURCE)[name])

    def test_field_call_with_keywords_is_rejected_field(self):
        assert self._check("with_kwargs") is True

    def test_field_call_without_keywords_is_rejected_field(self):
        assert self._check("no_kwargs") is True

    def test_association_call_is_rejected_field(self):
        assert self._check("association") is True

    def test_plain_type_annotation_is_left_alone(self):
        assert self._check("plain_type") is False

    def test_string_annotation_is_left_alone(self):
        assert self._check("string_annotation") is False

    def test_bare_field_name_is_left_alone(self):
        """``name: String`` is handled by the type-analyze hook instead."""
        assert self._check("bare_field_name") is False

    def test_typed_annotation_is_left_alone(self):
        assert self._check("typed_annotation") is False

    def test_invalid_expression_without_a_call_is_left_alone(self):
        assert self._check("arithmetic") is False

    def test_call_to_a_non_field_without_keywords_is_left_alone(self):
        assert self._check("builtin_call") is False

    def test_tuple_target_is_left_alone(self):
        assert self._check("tuple") is False

    def test_non_assignment_is_not_a_field(self):
        from protean.ext.mypy_plugin import _is_rejected_field_annotation

        assert _is_rejected_field_annotation(object()) is False


class TestIsClassVar:
    """Which unanalyzed annotations count as ``ClassVar``."""

    def _check(self, annotation: object, node_fullname: str | None = "", found=True):
        from protean.ext.mypy_plugin import _is_class_var

        ctx = MagicMock()
        if not found:
            ctx.api.lookup_qualified.return_value = None
        elif node_fullname is None:
            ctx.api.lookup_qualified.return_value.node = None
        else:
            ctx.api.lookup_qualified.return_value.node.fullname = node_fullname
        return _is_class_var(ctx, annotation)

    def test_aliased_typing_class_var_counts(self):
        from mypy.types import UnboundType

        assert self._check(UnboundType("CV"), "typing.ClassVar") is True

    def test_typing_extensions_class_var_counts(self):
        from mypy.types import UnboundType

        assert self._check(UnboundType("ClassVar"), "typing_extensions.ClassVar")

    def test_other_name_does_not_count(self):
        from mypy.types import UnboundType

        assert self._check(UnboundType("str"), "builtins.str") is False

    def test_unresolved_name_does_not_count(self):
        from mypy.types import UnboundType

        assert self._check(UnboundType("Missing"), found=False) is False

    def test_name_without_a_node_does_not_count(self):
        from mypy.types import UnboundType

        assert self._check(UnboundType("Pending"), node_fullname=None) is False

    def test_union_annotation_does_not_count(self):
        from mypy.types import UnboundType, UnionType

        union = UnionType([UnboundType("str"), UnboundType("None")])
        assert self._check(union, "typing.ClassVar") is False


class TestParentInit:
    """Which parent ``__init__`` a class inherits, and what its keywords are."""

    def _entry(
        self, fullname: str, init: object = None, synthesized: bool = False
    ) -> MagicMock:
        from mypy.nodes import MDEF, SymbolTableNode

        entry = MagicMock()
        entry.fullname = fullname
        entry.names = {} if init is None else {"__init__": SymbolTableNode(MDEF, init)}
        entry.metadata = {"protean": {"synthesized_init": True}} if synthesized else {}
        return entry

    def _init(self, kinds: list, names: list[str], typed: bool = True) -> object:
        from mypy.nodes import Block, ClassDef, FuncDef, SymbolTable, TypeInfo
        from mypy.types import AnyType, CallableType, Instance, TypeOfAny

        func = FuncDef("__init__", [], Block([]))
        if typed:
            any_type = AnyType(TypeOfAny.special_form)
            function_info = TypeInfo(
                SymbolTable(), ClassDef("function", Block([])), "builtins"
            )
            func.type = CallableType(
                [any_type] * len(kinds),
                kinds,
                names,
                any_type,
                Instance(function_info, []),
            )
        return func

    def _nearest(self, *entries: MagicMock) -> MagicMock | None:
        from protean.ext.mypy_plugin import _nearest_parent_init

        info = MagicMock()
        info.mro = [MagicMock(), *entries]
        found = _nearest_parent_init(info)
        return None if found is None else found[0]

    def _keywords(self, init: object) -> list[str]:
        from mypy.nodes import MDEF, SymbolTableNode

        from protean.ext.mypy_plugin import _init_keywords

        return [name for name, _ in _init_keywords(SymbolTableNode(MDEF, init))]

    def test_parent_without_its_own_init_is_skipped(self):
        from mypy.nodes import ARG_NAMED_OPT, ARG_POS

        mixin = self._entry("app.Mixin")
        parent = self._entry(
            "app.Auditable",
            self._init([ARG_POS, ARG_NAMED_OPT], ["self", "changed_by"]),
            synthesized=True,
        )
        assert self._nearest(mixin, parent) is parent

    def test_nearest_parent_wins(self):
        from mypy.nodes import ARG_NAMED_OPT, ARG_POS

        handmade = self._entry(
            "app.Handmade", self._init([ARG_POS, ARG_NAMED_OPT], ["self", "left"])
        )
        grandparent = self._entry(
            "app.Tracked",
            self._init([ARG_POS, ARG_NAMED_OPT], ["self", "changed_at"]),
            synthesized=True,
        )
        assert self._nearest(handmade, grandparent) is handmade

    def test_walk_stops_at_framework_classes(self):
        from mypy.nodes import ARG_NAMED_OPT, ARG_POS

        base = self._entry(
            "protean.core.aggregate.BaseAggregate",
            self._init([ARG_POS, ARG_NAMED_OPT], ["self", "internal"]),
        )
        assert self._nearest(base) is None

    def test_no_parent_init_below_an_unmarked_mro(self):
        assert self._nearest(self._entry("app.Mixin")) is None

    def _generated(self, *entries: MagicMock) -> list[str]:
        from protean.ext.mypy_plugin import _generated_init_keywords

        info = MagicMock()
        info.mro = [MagicMock(), *entries]
        keywords, _ = _generated_init_keywords(info)
        return [name for name, _ in keywords]

    def test_generated_keywords_come_from_every_generated_parent(self):
        from mypy.nodes import ARG_NAMED_OPT, ARG_POS, MDEF, SymbolTableNode

        left = self._entry(
            "app.Left",
            self._init([ARG_POS, ARG_NAMED_OPT], ["self", "left"]),
            synthesized=True,
        )
        right = self._entry("app.Right")
        right.names = {
            "__init__": SymbolTableNode(
                MDEF,
                self._init(
                    [ARG_POS, ARG_NAMED_OPT, ARG_NAMED_OPT], ["self", "right", "left"]
                ),
                plugin_generated=True,
            )
        }
        assert self._generated(left, right) == ["left", "right"]

    def test_generated_keywords_skip_hand_written_and_missing_inits(self):
        from mypy.nodes import ARG_NAMED_OPT, ARG_POS

        mixin = self._entry("app.Mixin")
        handmade = self._entry(
            "app.Handmade", self._init([ARG_POS, ARG_NAMED_OPT], ["self", "left"])
        )
        base = self._entry(
            "protean.core.aggregate.BaseAggregate",
            self._init([ARG_POS, ARG_NAMED_OPT], ["self", "internal"]),
            synthesized=True,
        )
        assert self._generated(mixin, handmade, base) == []

    def test_nearer_init_false_name_drops_a_farther_keyword(self):
        from mypy.nodes import ARG_NAMED_OPT, ARG_POS

        from protean.ext.mypy_plugin import _generated_init_keywords

        child = self._entry(
            "app.Child",
            self._init([ARG_POS, ARG_NAMED_OPT], ["self", "extra"]),
            synthesized=True,
        )
        child.metadata["protean"]["init_false_names"] = ["name"]
        parent = self._entry(
            "app.Parent",
            self._init([ARG_POS, ARG_NAMED_OPT], ["self", "name"]),
            synthesized=True,
        )
        info = MagicMock()
        info.mro = [MagicMock(), child, parent]
        keywords, excluded = _generated_init_keywords(info)
        assert [name for name, _ in keywords] == ["extra"]
        assert excluded == {"name"}

    def test_nearest_parent_taking_a_keyword_decides_if_it_is_required(self):
        from mypy.nodes import ARG_NAMED, ARG_NAMED_OPT, ARG_POS, Var

        from protean.ext.mypy_plugin import _generated_init_required_names

        unreadable = self._entry("app.Unreadable", Var("__init__"), synthesized=True)
        near = self._entry(
            "app.Near",
            self._init([ARG_POS, ARG_NAMED, ARG_NAMED_OPT], ["self", "name", "size"]),
            synthesized=True,
        )
        far = self._entry(
            "app.Far",
            self._init(
                [ARG_POS, ARG_NAMED_OPT, ARG_NAMED, ARG_NAMED],
                ["self", "name", "size", "level"],
            ),
            synthesized=True,
        )
        info = MagicMock()
        info.mro = [MagicMock(), unreadable, near, far]
        assert _generated_init_required_names(info) == {"name", "level"}

    def test_keywords_follow_the_signature(self):
        from mypy.nodes import ARG_NAMED_OPT, ARG_POS

        init = self._init(
            [ARG_POS, ARG_NAMED_OPT, ARG_NAMED_OPT],
            ["self", "changed_by", "changed_at"],
        )
        assert self._keywords(init) == ["changed_by", "changed_at"]

    def test_fieldless_init_has_no_keywords(self):
        from mypy.nodes import ARG_POS

        assert self._keywords(self._init([ARG_POS], ["self"])) == []

    def test_untyped_init_has_no_keywords(self):
        from mypy.nodes import ARG_POS

        assert self._keywords(self._init([ARG_POS], ["self"], typed=False)) == []


class TestInitSynthesisGuards:
    """Class-body statements that ``__init__`` and HasMany synthesis pass over."""

    _SOURCE = """
class Order:
    left = right = String()
    first, second = String(), String()
"""

    _HAS_MANY_SOURCE = """
class Order:
    left = right = HasMany(Item)
    first, second = HasMany(Item)
"""

    def _statements(self, source: str = _SOURCE) -> dict[str, object]:
        return _class_body_statements(source)

    def test_chained_assignment_is_not_a_factory_field(self):
        from protean.ext.mypy_plugin import _factory_field

        assert _factory_field(MagicMock(), self._statements()["left"]) is None

    def test_tuple_assignment_is_not_a_factory_field(self):
        from protean.ext.mypy_plugin import _factory_field

        assert _factory_field(MagicMock(), self._statements()["tuple"]) is None

    def test_chained_assignment_is_not_a_has_many_field(self):
        from protean.ext.mypy_plugin import _has_many_field_name

        assert (
            _has_many_field_name(self._statements(self._HAS_MANY_SOURCE)["left"])
            is None
        )

    def test_tuple_assignment_is_not_a_has_many_field(self):
        from protean.ext.mypy_plugin import _has_many_field_name

        assert (
            _has_many_field_name(self._statements(self._HAS_MANY_SOURCE)["tuple"])
            is None
        )

    def test_factory_whose_type_is_unavailable_is_not_a_field(self):
        from protean.ext.mypy_plugin import _factory_field

        statements = _class_body_statements("class Order:\n    name = String()\n")
        ctx = MagicMock()
        ctx.api.named_type.side_effect = AssertionError
        assert _factory_field(ctx, statements["name"]) is None

    def test_debug_mode_reports_each_examined_call(self, monkeypatch, capsys):
        from protean.ext import mypy_plugin

        statements = _class_body_statements("class Order:\n    note = unknown()\n")
        monkeypatch.setattr(mypy_plugin, "_DEBUG", True)

        assert mypy_plugin._factory_field(MagicMock(), statements["note"]) is None
        assert (
            "[protean-mypy-debug]   note: callee=NameExpr, fullname=None"
            in capsys.readouterr().err
        )


class TestDeclaresOwnInit:
    """Whether the class, rather than a parent, already defines ``__init__``."""

    def _info_with_init(self, owner_is_class: bool):
        from mypy.nodes import (
            MDEF,
            Block,
            ClassDef,
            FuncDef,
            SymbolTableNode,
            TypeInfo,
        )

        info = TypeInfo(SymbolTable(), ClassDef("Order", Block([])), "app")
        parent = TypeInfo(SymbolTable(), ClassDef("Base", Block([])), "app")
        init = FuncDef("__init__", [], Block([]))
        init.info = info if owner_is_class else parent
        info.names["__init__"] = SymbolTableNode(MDEF, init)
        return info

    def _ctx(self) -> MagicMock:
        ctx = MagicMock()
        ctx.cls.defs.body = []
        return ctx

    def test_init_recorded_on_the_class_counts(self):
        from protean.ext.mypy_plugin import _declares_own_init

        assert _declares_own_init(self._ctx(), self._info_with_init(True)) is True

    def test_init_inherited_from_a_parent_does_not_count(self):
        from protean.ext.mypy_plugin import _declares_own_init

        assert _declares_own_init(self._ctx(), self._info_with_init(False)) is False


class TestSimpleFieldInitTypeUnavailable:
    """The __init__ parameter type is dropped when mypy cannot build it."""

    def _resolve(self, type_fqn: str, error: type[Exception]):
        from mypy.nodes import CallExpr, NameExpr

        from protean.ext.mypy_plugin import _simple_field_init_type

        ctx = MagicMock()
        ctx.api.named_type.side_effect = error
        call = CallExpr(NameExpr("String"), [], [], [])
        return _simple_field_init_type(ctx, "protean.fields.String", call, type_fqn)

    def test_list_type_unavailable(self):
        assert self._resolve("builtins.list", AssertionError) is None

    def test_dict_type_unavailable(self):
        assert self._resolve("builtins.dict", AssertionError) is None

    def test_plain_type_unavailable(self):
        assert self._resolve("builtins.str", AssertionError) is None


class TestCheckClassKeywords:
    """When the keyword check adds its ``__init_subclass__`` call to a class body."""

    def _info(self, module: str, name: str, mro: list[object]) -> object:
        from mypy.nodes import Block, ClassDef, SymbolTable, TypeInfo

        defn = ClassDef(name, Block([]))
        defn.fullname = f"{module}.{name}"
        info = TypeInfo(SymbolTable(), defn, module)
        info.mro = [info, *mro]
        return info

    def _ctx(
        self,
        source: str,
        base: str = "protean.core.aggregate.BaseAggregate",
        metaclass: str = "pydantic._internal._model_construction.ModelMetaclass",
    ) -> MagicMock:
        from mypy.errors import Errors
        from mypy.nodes import MDEF, ClassDef, SymbolTableNode
        from mypy.options import Options
        from mypy.parse import parse
        from mypy.types import Instance

        options = Options()
        tree = parse(
            source, "fixture.py", "fixture", Errors(options), options, eager=True
        )
        class_def = tree.defs[0]
        assert isinstance(class_def, ClassDef)

        meta_module, meta_name = metaclass.rsplit(".", 1)
        meta_info = self._info(meta_module, meta_name, [])
        base_module, base_name = base.rsplit(".", 1)
        base_info = self._info(base_module, base_name, [])
        base_info.names["__init_subclass__"] = SymbolTableNode(MDEF, None)
        base_info.declared_metaclass = Instance(meta_info, [])
        class_def.info = self._info("fixture", class_def.name, [base_info])

        ctx = MagicMock()
        ctx.cls = class_def
        return ctx

    def _added_calls(self, ctx: MagicMock) -> list[object]:
        from protean.ext.mypy_plugin import _is_init_subclass_call

        return [stmt for stmt in ctx.cls.defs.body if _is_init_subclass_call(stmt)]

    def test_call_holds_the_keywords_at_the_class_line(self):
        from mypy.nodes import ARG_NAMED

        from protean.ext.mypy_plugin import _check_class_keywords

        ctx = self._ctx(
            "\n\nclass Order(Aggregate, metaclass=M, stream_categroy='x'):\n    pass\n"
        )
        _check_class_keywords(ctx)

        calls = self._added_calls(ctx)
        assert len(calls) == 1
        call = calls[0].expr
        assert call.arg_names == ["stream_categroy"]
        assert call.arg_kinds == [ARG_NAMED]
        assert (calls[0].line, call.line, call.callee.line) == (3, 3, 3)

    def test_second_run_adds_no_second_call(self):
        from protean.ext.mypy_plugin import _check_class_keywords

        ctx = self._ctx("class Order(Aggregate, stream_categroy='x'):\n    pass\n")
        _check_class_keywords(ctx)
        _check_class_keywords(ctx)

        assert len(self._added_calls(ctx)) == 1

    def test_class_without_keywords_gets_no_call(self):
        from protean.ext.mypy_plugin import _check_class_keywords

        ctx = self._ctx("class Order(Aggregate):\n    pass\n")
        _check_class_keywords(ctx)

        assert self._added_calls(ctx) == []

    def test_metaclass_keyword_alone_gets_no_call(self):
        from protean.ext.mypy_plugin import _check_class_keywords

        ctx = self._ctx("class Order(Aggregate, metaclass=M):\n    pass\n")
        _check_class_keywords(ctx)

        assert self._added_calls(ctx) == []

    def test_class_without_bases_gets_no_call(self):
        from protean.ext.mypy_plugin import _check_class_keywords

        ctx = self._ctx("class Order(metaclass=M, stream_categroy='x'):\n    pass\n")
        _check_class_keywords(ctx)

        assert self._added_calls(ctx) == []

    def test_class_outside_the_pydantic_kinds_gets_no_call(self):
        from protean.ext.mypy_plugin import _check_class_keywords

        ctx = self._ctx(
            "class Flag(IntFlag, boundary=STRICT):\n    pass\n",
            base="enum.IntFlag",
            metaclass="enum.EnumType",
        )
        _check_class_keywords(ctx)

        assert self._added_calls(ctx) == []

    @pytest.mark.parametrize("metaclass", ["builtins.type", "abc.ABCMeta"])
    def test_class_with_a_type_metaclass_is_left_to_mypy(self, metaclass):
        from protean.ext.mypy_plugin import _check_class_keywords

        ctx = self._ctx(
            "class Order(Aggregate, stream_categroy='x'):\n    pass\n",
            metaclass=metaclass,
        )
        _check_class_keywords(ctx)

        assert self._added_calls(ctx) == []

    def test_class_with_a_metaclass_conflict_gets_no_call(self):
        from mypy.types import Instance

        from protean.ext.mypy_plugin import _check_class_keywords

        ctx = self._ctx("class Order(Aggregate, stream_categroy='x'):\n    pass\n")
        type_info = self._info("builtins", "type", [])
        other_meta = self._info("fixture", "OtherMeta", [type_info])
        ctx.cls.info.declared_metaclass = Instance(other_meta, [])
        assert ctx.cls.info.calculate_metaclass_type() is None

        _check_class_keywords(ctx)

        assert self._added_calls(ctx) == []

    def test_class_with_no_init_subclass_in_its_mro_gets_no_call(self):
        from protean.ext.mypy_plugin import _check_class_keywords

        ctx = self._ctx("class Order(Aggregate, stream_categroy='x'):\n    pass\n")
        ctx.cls.info.mro[1].names.clear()
        _check_class_keywords(ctx)

        assert self._added_calls(ctx) == []

    def test_other_statements_are_not_added_calls(self):
        from protean.ext.mypy_plugin import _is_init_subclass_call

        body = _class_body_statements("class Order:\n    name = String()\n")
        assert _is_init_subclass_call(body["name"]) is False


def _class_ctx(header: str) -> MagicMock:
    """Return a hook context whose ``cls`` is the class that ``header`` opens."""
    from mypy.errors import Errors
    from mypy.options import Options
    from mypy.parse import parse

    options = Options()
    tree = parse(
        f"{header}\n    pass\n",
        "fixture.py",
        "fixture",
        Errors(options),
        options,
        eager=True,
    )
    ctx = MagicMock()
    ctx.cls = tree.defs[0]
    return ctx


class TestClassFormSkipsAutoId:
    """Which class headers turn off the automatic ``id``."""

    def _ctx(self, header: str) -> MagicMock:
        return _class_ctx(header)

    def test_abstract_true(self):
        from protean.ext.mypy_plugin import _class_form_skips_auto_id

        assert _class_form_skips_auto_id(
            self._ctx("class B(Aggregate, abstract=True):")
        )

    def test_auto_add_id_field_false(self):
        from protean.ext.mypy_plugin import _class_form_skips_auto_id

        assert _class_form_skips_auto_id(
            self._ctx("class B(Aggregate, auto_add_id_field=False):")
        )

    def test_keywords_that_keep_the_id(self):
        from protean.ext.mypy_plugin import _class_form_skips_auto_id

        assert not _class_form_skips_auto_id(
            self._ctx("class B(Aggregate, abstract=False):")
        )
        assert not _class_form_skips_auto_id(
            self._ctx("class B(Aggregate, auto_add_id_field=True):")
        )
        assert not _class_form_skips_auto_id(self._ctx("class B(Aggregate):"))


class TestDecoratorSkipsAutoId:
    """Which decorator calls turn off the automatic ``id``."""

    def test_abstract_projection(self):
        from protean.ext.mypy_plugin import _decorator_skips_auto_id

        assert _decorator_skips_auto_id(
            _class_ctx("@domain.projection(abstract=True)\nclass B:")
        )

    def test_auto_add_id_field_false(self):
        from protean.ext.mypy_plugin import _decorator_skips_auto_id

        assert _decorator_skips_auto_id(
            _class_ctx("@domain.aggregate(auto_add_id_field=False)\nclass B:")
        )

    def test_decorators_that_keep_the_id(self):
        from protean.ext.mypy_plugin import _decorator_skips_auto_id

        assert not _decorator_skips_auto_id(
            _class_ctx("@domain.aggregate(abstract=True)\nclass B:")
        )
        assert not _decorator_skips_auto_id(_class_ctx("@domain.projection\nclass B:"))

    def test_a_call_that_is_not_a_protean_decorator_is_skipped(self):
        from protean.ext.mypy_plugin import _decorator_skips_auto_id

        assert not _decorator_skips_auto_id(
            _class_ctx("@dataclass(abstract=True)\nclass B:")
        )


class TestBodyAnnotatesIdentifier:
    """How the plugin finds ``identifier=True`` on an annotation-only field."""

    _IDENTIFIER = "class Order:\n    pid: Identifier(identifier=True)\n"

    def _ctx(self, checked: str, path: Path) -> MagicMock:
        """Return a context for the class in *checked*, whose module file is *path*."""
        from mypy.errors import Errors
        from mypy.nodes import Block, ClassDef, TypeInfo
        from mypy.options import Options
        from mypy.parse import parse

        options = Options()
        tree = parse(checked, str(path), "shop", Errors(options), options, eager=True)
        ctx = MagicMock()
        ctx.cls = tree.defs[0]
        assert isinstance(ctx.cls, ClassDef)
        ctx.cls.info = TypeInfo(SymbolTable(), ctx.cls, "shop")
        ctx.cls.info.mro = [ctx.cls.info]
        ctx.cls.info._fullname = "shop.Order"
        str_info = TypeInfo(SymbolTable(), ClassDef("str", Block([])), "builtins")
        str_info._fullname = "builtins.str"
        ctx.str_info = str_info
        ctx.api.modules = {"shop": tree}
        return ctx

    def _declares(self, checked: str, path: Path) -> bool:
        from protean.ext.mypy_plugin import _body_declares_identifier

        return _body_declares_identifier(self._ctx(checked, path))

    def _written(self, tmp_path: Path, source: str) -> Path:
        path = tmp_path / "shop.py"
        path.write_bytes(source.encode())
        return path

    def test_missing_source_file_keeps_the_added_id(self, tmp_path):
        from mypy.types import Instance

        from protean.ext.mypy_plugin import (
            _init_keywords,
            _maybe_inject_auto_id,
            _synthesize_init,
        )

        ctx = self._ctx(self._IDENTIFIER, tmp_path / "missing.py")
        str_type = Instance(ctx.str_info, [])
        ctx.api.named_type.return_value = str_type
        info = ctx.cls.info

        _maybe_inject_auto_id(ctx, info, "aggregate")
        _synthesize_init(ctx, "aggregate")

        assert info.names["id"].node.type == str_type
        keywords = dict(_init_keywords(info.names["__init__"]))
        assert list(keywords) == ["pid", "id"]
        assert keywords["id"] == str_type

    def test_readable_source_adds_no_id(self, tmp_path):
        from protean.ext.mypy_plugin import _maybe_inject_auto_id

        ctx = self._ctx(self._IDENTIFIER, self._written(tmp_path, self._IDENTIFIER))
        _maybe_inject_auto_id(ctx, ctx.cls.info, "aggregate")
        assert "id" not in ctx.cls.info.names

    def test_module_missing_from_the_build_is_no_identifier(self, tmp_path):
        from protean.ext.mypy_plugin import _body_declares_identifier

        ctx = self._ctx(self._IDENTIFIER, self._written(tmp_path, self._IDENTIFIER))
        assert _body_declares_identifier(ctx) is True
        ctx.api.modules = {}
        assert _body_declares_identifier(ctx) is False

    @pytest.mark.parametrize(
        "on_disk",
        [
            pytest.param("class Order(:\n", id="does-not-parse"),
            pytest.param("\n" + _IDENTIFIER, id="other-line"),
            pytest.param(_IDENTIFIER.replace("pid", "key"), id="other-name"),
        ],
    )
    def test_source_that_differs_is_no_identifier(self, tmp_path, on_disk):
        path = self._written(tmp_path, on_disk)
        assert self._declares(self._IDENTIFIER, path) is False

    @pytest.mark.parametrize("error", [RecursionError, MemoryError])
    def test_source_nested_too_deep_for_python_is_no_identifier(
        self, tmp_path, monkeypatch, error
    ):
        def too_deep(source: bytes) -> frozenset[tuple[int, str]]:
            raise error

        path = self._written(tmp_path, self._IDENTIFIER)
        assert self._declares(self._IDENTIFIER, path) is True
        monkeypatch.setattr(mypy_plugin, "_annotated_identifiers", too_deep)
        assert self._declares(self._IDENTIFIER, path) is False

    @pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
    def test_named_pipe_is_not_read(self, tmp_path, monkeypatch):
        class UnreadablePath(type(tmp_path)):
            def read_bytes(self) -> bytes:
                raise AssertionError(f"{self} was read")

        path = tmp_path / "shop.py"
        os.mkfifo(path)
        monkeypatch.setattr(mypy_plugin, "Path", UnreadablePath)
        assert self._declares(self._IDENTIFIER, path) is False

    def test_parenthesised_target_is_no_identifier(self, tmp_path):
        source = self._IDENTIFIER.replace("pid", "(pid)")
        assert self._declares(source, self._written(tmp_path, source)) is False

    def test_annotated_attribute_elsewhere_is_ignored(self, tmp_path):
        source = self._IDENTIFIER + (
            "    def rename(self, key):\n"
            "        self.key: Identifier(identifier=True) = key\n"
        )
        assert self._declares(source, self._written(tmp_path, source)) is True

    @pytest.mark.parametrize(
        ("arguments", "expected"),
        [
            ("identifier=True", True),
            ("max_length=10, identifier=True", True),
            ("identifier=False", False),
            ("identifier=IS_ID", False),
            ("identifier=1", False),
            ("required=True", False),
            ("**options", False),
        ],
    )
    def test_only_the_literal_true_counts(self, tmp_path, arguments, expected):
        source = f"class Order:\n    pid: Identifier({arguments})\n"
        assert self._declares(source, self._written(tmp_path, source)) is expected

    @pytest.mark.parametrize("newline", ["\n", "\r\n"])
    def test_multi_line_call_matches_on_its_first_line(self, tmp_path, newline):
        source = newline.join(
            [
                "class Order:",
                "    name: String(max_length=10)",
                "    pid: Identifier(",
                "        identifier=True,",
                "    )",
                "",
            ]
        )
        assert self._declares(source, self._written(tmp_path, source)) is True

    def test_invalid_escape_in_the_source_emits_no_warning(self, tmp_path):
        source = self._IDENTIFIER + 'PATTERN = "\\d"\n'
        path = self._written(tmp_path, source)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            assert self._declares(source, path) is True
        assert [str(w.message) for w in caught] == []

    def test_rewritten_file_changes_the_result(self, tmp_path):
        path = self._written(tmp_path, self._IDENTIFIER)
        assert self._declares(self._IDENTIFIER, path) is True

        source = self._IDENTIFIER.replace("True", "False")
        self._written(tmp_path, source)
        assert self._declares(source, path) is False
