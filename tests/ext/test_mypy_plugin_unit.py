"""These tests call the plugin's helper functions directly to reach edge cases that a full mypy run rarely triggers."""

from unittest.mock import MagicMock

import pytest
from mypy.nodes import SymbolTable

from protean.ext import mypy_plugin
from protean.ext.mypy_plugin import _BASE_KINDS, ProteanPlugin


class TestBaseKinds:
    def test_each_name_is_an_exported_base(self):
        """A stale name turns the plugin off for that kind and raises no error."""
        import protean

        exported = {
            f"{cls.__module__}.{cls.__qualname__}"
            for cls in vars(protean).values()
            if isinstance(cls, type) and hasattr(cls, "element_type")
        }
        assert len(exported) == 19
        assert set(_BASE_KINDS) == exported

    def test_pydantic_bases_are_known_bases(self):
        assert mypy_plugin._PYDANTIC_BASE_FQNS
        assert set(_BASE_KINDS) >= mypy_plugin._PYDANTIC_BASE_FQNS


class TestCustomizeClassMroCallback:
    def test_class_without_a_protean_base_is_left_as_it_is(self):
        from mypy.nodes import TypeInfo
        from mypy.options import Options

        ctx = _class_ctx("class Order(Mixin, abstract=True):")
        ctx.cls.info = TypeInfo(SymbolTable(), ctx.cls, "shop")
        ctx.cls.info.mro = [ctx.cls.info]
        body = list(ctx.cls.defs.body)

        hook = ProteanPlugin(Options()).get_customize_class_mro_hook("shop.Order")
        assert hook is not None
        hook(ctx)

        assert not ctx.cls.info.names
        assert ctx.cls.defs.body == body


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
        base: str = "protean.core.aggregate.Aggregate",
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

        body = _class_body_statements("class Order:\n    name = field()\n")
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
