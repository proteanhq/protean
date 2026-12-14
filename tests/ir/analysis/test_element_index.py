import ast
from dataclasses import FrozenInstanceError
from pathlib import Path
from textwrap import dedent
from types import SimpleNamespace

import pytest

from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.fields import Identifier
from protean.ir.analysis import ElementIndex, MethodRole, SourceProvider
from protean.ir.builder import IRBuilder
from tests.ir.support import behavioral_domain
from tests.ir.support.behavioral_domain import elements, helpers

pytestmark = pytest.mark.no_test_domain

#: The fixture elements' module under the name Python resolves. The package walk
#: gives the same file a different name.
ELEMENTS_MODULE = elements.__name__
HELPERS_MODULE = helpers.__name__
#: The same two files under their walked names. The walk builds a module name from
#: the path relative to the root directory's parent, so the package's walked name
#: is a top-level ``behavioral_domain``.
WALKED_ELEMENTS = "behavioral_domain.elements"
WALKED_HELPERS = "behavioral_domain.helpers"

TEST_MODULE = __name__

PACKAGE_ROOT = str(Path(behavioral_domain.__file__).parent)


class Duplicate:
    """A module-level decoy that a same-named class inside a function never resolves to."""

    def module_level_marker(self) -> None:
        pass


class Rebuilt:
    """A module-level decoy for the rebuilt element test.

    ``derive_element_class`` flattens a rebuilt element's ``__qualname__`` to the bare
    class name, so a function-local ``Rebuilt`` registered through a decorator carries
    this class's qualname.
    """

    def decoy(self) -> None:
        pass


class Fieldless:
    """A module-level decoy for a rebuilt element with no methods, which the index cannot tell apart from this class."""

    def decoy(self) -> None:
        pass


class Wrapped:
    """A module-level decoy for a rebuilt element whose only functions are wrapped in a ``classmethod`` or ``property`` descriptor."""

    def decoy(self) -> None:
        pass


# Function scope: inline tests register the same classes in their own domains.
@pytest.fixture
def domain():
    domain = Domain(name="Behavioral", root_path=PACKAGE_ROOT)
    domain.register(elements.Wallet, event_sourced=True)
    domain.register(elements.WalletOpened, part_of=elements.Wallet)
    domain.register(elements.FundsDeposited, part_of=elements.Wallet)
    domain.register(elements.OpenWallet, part_of=elements.Wallet)
    domain.register(elements.CloseWallet, part_of=elements.Wallet)
    domain.register(elements.Purse)
    domain.register(elements.WalletRepository, part_of=elements.Purse)
    domain.register(elements.WalletEventSourcedRepository, part_of=elements.Wallet)
    domain.register(elements.WalletCommandHandler, part_of=elements.Wallet)
    domain.register(elements.WalletEventHandler, part_of=elements.Wallet)
    domain.register(elements.WalletProcessManager)
    domain.register(elements.WalletView)
    domain.register(
        elements.WalletProjector,
        projector_for=elements.WalletView,
        aggregates=[elements.Wallet],
    )
    domain.init(traverse=False)
    yield domain
    domain.close()


@pytest.fixture
def index(domain):
    """Build a new index for each test, so caching assertions start from zero."""
    return ElementIndex(domain)


class TestElementResolution:
    def test_repository_element_resolves_to_its_class_and_method_nodes(self, index):
        node = index.element_class_node(elements.WalletRepository)

        assert isinstance(node, ast.ClassDef)
        assert node.name == "WalletRepository"

        methods = index.element_methods(elements.WalletRepository)
        assert [m.name for m in methods] == ["_cache_key", "find_by_label"]
        assert all(m.node in node.body for m in methods)
        assert methods[1].node.lineno > node.lineno

    def test_methods_belong_to_the_class_that_wrote_them(self, index):
        names = [m.name for m in index.element_methods(elements.Wallet)]

        assert names == [
            "__str__",
            "_normalize",
            "balance_non_negative",
            "deposited",
            "describe",
            "label",
            "opened",
            "rename",
        ]
        # ``evaluate`` belongs to the nested ``Policy`` class.
        assert "evaluate" not in names

    def test_nested_class_is_reachable_under_its_dotted_qualname(self, index):
        node = index.class_node(WALKED_ELEMENTS, "Wallet.Policy")

        assert node is not None
        assert node.name == "Policy"
        assert [m.name for m in index.methods(WALKED_ELEMENTS, "Wallet.Policy")] == [
            "evaluate"
        ]

    def test_missing_class_yields_nothing_from_every_surface(self, index):
        assert index.class_node(WALKED_ELEMENTS, "NoSuchClass") is None
        assert index.methods(WALKED_ELEMENTS, "NoSuchClass") == ()

    def test_a_registered_subclass_is_not_rebuilt_and_keeps_its_names(self, domain):
        # Protean does not rebuild an element that already subclasses its base.
        # Its ``(__module__, __qualname__)`` still names it.
        record = domain._domain_registry._elements["AGGREGATE"][
            f"{ELEMENTS_MODULE}.Wallet"
        ]

        assert record.cls is elements.Wallet
        assert record.cls.__module__ == ELEMENTS_MODULE
        assert record.cls.__qualname__ == "Wallet"
        assert ElementIndex(domain).element_class_node(record.cls) is not None


class TestPackageScope:
    def test_helper_module_class_is_indexed_with_no_roles(self, index, domain):
        keys = [(c.module, c.qualname) for c in index.classes()]

        assert (WALKED_HELPERS, "LabelFormatter") in keys
        assert index.roles(helpers.LabelFormatter) == {}

    def test_classes_are_sorted_by_module_then_qualname(self, index):
        keys = [(c.module, c.qualname) for c in index.classes()]

        assert len(keys) > 0, "the fixture package must contribute classes"
        assert keys == sorted(keys)

    def test_classes_reports_the_package_only(self, index):
        # ``classes()`` leaves out an element resolved on demand from outside the package,
        # so its result does not depend on lookup order.
        before = [(c.module, c.qualname) for c in index.classes()]
        assert index.element_class_node(elements.Wallet) is not None

        assert [(c.module, c.qualname) for c in index.classes()] == before
        assert all(module != ELEMENTS_MODULE for module, _ in before)

    def test_both_resolution_doors_answer_with_separate_nodes(self, index):
        # The walked name and the importable name are two module names for one file.
        # The provider parses the file once per name, so the two nodes share a position
        # and are different objects. A rule that matches entries across the two names
        # compares ``(module, qualname, lineno)``, because node identity differs.
        walked = index.class_entry(WALKED_ELEMENTS, "Wallet")
        resolved = index.class_entry(ELEMENTS_MODULE, "Wallet")

        assert walked is not None and resolved is not None
        assert walked.node.lineno == resolved.node.lineno
        assert walked.node is not resolved.node

    def test_a_lookup_parses_the_walked_file_without_walking_the_package(
        self, domain, monkeypatch
    ):
        provider = SourceProvider(domain)
        calls = []
        real_iter_trees = provider.iter_trees

        def spy_iter_trees():
            calls.append("walk")
            return real_iter_trees()

        monkeypatch.setattr(provider, "iter_trees", spy_iter_trees)
        index = ElementIndex(domain, provider)

        entry = index.class_entry(WALKED_ELEMENTS, "Wallet")

        assert calls == []
        assert entry is not None
        assert provider.origin(WALKED_ELEMENTS) == str(
            dict(provider._walk())[WALKED_ELEMENTS]
        )


class TestRoleTags:
    @pytest.mark.parametrize(
        ("element", "method", "role"),
        [
            pytest.param(
                elements.WalletCommandHandler,
                "open_wallet",
                MethodRole.COMMAND_HANDLER_METHOD,
                id="command-handler-method",
            ),
            pytest.param(
                elements.WalletRepository,
                "find_by_label",
                MethodRole.REPOSITORY_METHOD,
                id="repository-method",
            ),
            # ``EVENT_SOURCED_REPOSITORY`` is a separate element type from
            # ``REPOSITORY`` and carries the same role.
            pytest.param(
                elements.WalletEventSourcedRepository,
                "find_snapshot",
                MethodRole.REPOSITORY_METHOD,
                id="event-sourced-repository-method",
            ),
            # A process manager handles events with ``@handle``. The vocabulary has
            # no separate tag for it, so it shares the event-handler role.
            pytest.param(
                elements.WalletProcessManager,
                "on_opened",
                MethodRole.EVENT_HANDLER_METHOD,
                id="process-manager-handler",
            ),
            # Underscore keeps a method out of the two *name*-derived roles
            # only. Protean registers a decorated private method as a handler,
            # so the index says it is one.
            pytest.param(
                elements.WalletEventHandler,
                "_audit",
                MethodRole.EVENT_HANDLER_METHOD,
                id="private-decorated-handler",
            ),
        ],
    )
    def test_a_method_is_tagged_with_its_role(self, index, element, method, role):
        assert index.role_of(element, method) is role

    def test_aggregate_behavior_and_apply_are_not_swapped(self, index):
        assert index.roles(elements.Wallet) == {
            "rename": MethodRole.AGGREGATE_BEHAVIOR,
            "opened": MethodRole.EVENT_APPLY,
            "deposited": MethodRole.EVENT_APPLY,
        }

    def test_apply_wins_over_a_decorator_beside_it(self, index):
        # An unrelated decorator beside ``@apply`` keeps the method in the vocabulary.
        method = index.element_class_entry(elements.Wallet).method("deposited")

        assert method.decorators == ("apply", "audited")
        assert index.role_of(elements.Wallet, "deposited") is MethodRole.EVENT_APPLY

    def test_invariants_properties_and_classmethods_are_not_behavior(self, index):
        # The shallow decorator rule reads only the last name segment, so it reads
        # ``@invariant.post`` as ``post``. The index leaves the method untagged, because
        # a wrong tag costs more than no tag.
        for name in ("balance_non_negative", "label", "describe", "__str__"):
            assert index.role_of(elements.Wallet, name) is None

    def test_on_reads_as_handle_off_the_projector_too(self, index):
        # ``on`` is the same function as ``handle``, so a command handler method decorated
        # with ``on`` gets the command-handler tag.
        entry = index.element_class_entry(elements.WalletCommandHandler)

        assert entry.method("close_wallet").decorators == ("on",)
        assert (
            index.role_of(elements.WalletCommandHandler, "close_wallet")
            is MethodRole.COMMAND_HANDLER_METHOD
        )

    def test_projector_on_and_handle_are_the_same_role(self, index):
        assert index.roles(elements.WalletProjector) == {
            "opened": MethodRole.PROJECTOR_ON_EVENT,
            "deposited": MethodRole.PROJECTOR_ON_EVENT,
        }

    def test_async_handler_is_tagged_like_a_sync_one(self, index):
        method = index.element_class_entry(elements.WalletEventHandler).method(
            "on_deposit"
        )

        assert isinstance(method.node, ast.AsyncFunctionDef)
        assert (
            index.role_of(elements.WalletEventHandler, "on_deposit")
            is MethodRole.EVENT_HANDLER_METHOD
        )

    def test_private_methods_carry_no_role(self, index):
        assert index.role_of(elements.Wallet, "_normalize") is None
        assert index.role_of(elements.WalletRepository, "_cache_key") is None

    def test_unreducible_decorator_leaves_the_method_untagged(self, index):
        # The index cannot reduce a subscripted decorator to a name, so it drops that
        # decorator.
        method = index.element_class_entry(elements.WalletCommandHandler).method(
            "audit"
        )

        assert method is not None
        assert method.decorators == ()
        assert index.role_of(elements.WalletCommandHandler, "audit") is None

    def test_unregistered_class_carries_no_roles(self, index):
        assert index.roles(helpers.LabelFormatter) == {}
        assert index.role_of(helpers.LabelFormatter, "format") is None

    def test_internal_elements_are_not_tagged(self, index, domain):
        # Protean registers its own machinery as elements, such as an aggregate and a
        # repository per provider for the outbox. If the index tagged those methods, a
        # rule would report framework code.
        internal = [
            record.cls
            for records in domain._domain_registry._elements.values()
            for record in records.values()
            if record.internal
        ]

        assert len(internal) > 0, "expected the framework to register internals"
        for cls in internal:
            assert index.roles(cls) == {}

    def test_undecorated_methods_on_handler_classes_carry_no_role(self, index):
        assert index.role_of(elements.WalletEventHandler, "summarise") is None
        assert index.role_of(elements.WalletProjector, "describe") is None

    def test_element_types_without_roles_tag_nothing(self, index):
        for cls in (elements.WalletOpened, elements.OpenWallet, elements.WalletView):
            assert index.roles(cls) == {}
        # ``WalletView.label`` is a public method in the class body. The index leaves it
        # untagged because a projection has no role vocabulary.
        assert index.element_class_entry(elements.WalletView).method("label")
        assert index.role_of(elements.WalletView, "label") is None

    def test_unknown_method_name_has_no_role(self, index):
        assert index.role_of(elements.Wallet, "does_not_exist") is None


class TestQualnameBinding:
    def test_function_local_class_does_not_bind_to_its_module_level_twin(self, index):
        # An index that matched on the last qualname segment would return the
        # module-level ``Duplicate``, the wrong class.

        class Duplicate:
            def local_marker(self) -> None:
                pass

        entry = index.element_class_entry(Duplicate)

        assert entry is not None
        assert entry.qualname.endswith(".<locals>.Duplicate")
        assert [m.name for m in entry.methods] == ["local_marker"]

    def test_qualname_whose_function_is_absent_resolves_to_nothing(self, index):
        assert index.class_entry(TEST_MODULE, "Duplicate") is not None
        assert index.class_entry(TEST_MODULE, "no_such_fn.<locals>.Duplicate") is None

    @pytest.mark.parametrize(
        "cls",
        [
            # A dynamically built class can have an empty name. The index refuses such a
            # class first, because a match on an empty final name segment finds no class.
            pytest.param(type("", (), {"__module__": TEST_MODULE}), id="empty"),
            # CPython refuses a non-string ``__qualname__`` on a real class, but
            # ``element_class_entry`` only requires something with
            # ``__module__``/``__qualname__`` attributes, so a test double can
            # carry one. It must be refused before the ``"." in qualname``
            # check, which would otherwise raise ``TypeError`` on it.
            pytest.param(
                SimpleNamespace(__module__=TEST_MODULE, __qualname__=42),
                id="non-string",
            ),
        ],
    )
    def test_class_with_an_unusable_qualname_is_skipped(self, index, cls):
        assert index.element_class_entry(cls) is None
        assert index.element_methods(cls) == ()


class TestRebuiltElements:
    # Protean rebuilds a registered class that does not subclass its base with
    # ``type()``. ``type()`` resets ``__qualname__`` to the bare class name. The index
    # still finds the class's own definition.

    @staticmethod
    def _domain():
        return Domain(name="Rebuilt", root_path=PACKAGE_ROOT)

    def test_a_rebuilt_element_does_not_bind_to_its_module_level_twin(self):
        domain = self._domain()

        @domain.aggregate
        class Rebuilt:
            rebuilt_id = Identifier(identifier=True)

            def real_behavior(self) -> None:
                pass

        domain.init(traverse=False)
        index = ElementIndex(domain)
        entry = index.element_class_entry(Rebuilt)

        # Protean reset the qualname to the bare class name at registration, so the
        # module-level ``Rebuilt`` in this file could match by mistake.
        assert Rebuilt.__qualname__ == "Rebuilt"
        assert Rebuilt.__module__ == TEST_MODULE
        assert entry is not None
        assert entry.qualname.endswith(".<locals>.Rebuilt")
        assert [m.name for m in entry.methods] == ["real_behavior"]
        assert index.roles(Rebuilt) == {"real_behavior": MethodRole.AGGREGATE_BEHAVIOR}

    def test_an_element_written_inside_a_class_body_resolves(self):
        domain = self._domain()

        class Enclosing:
            @domain.aggregate
            class Ledger:
                ledger_id = Identifier(identifier=True)

                def post_entry(self) -> None:
                    pass

        domain.init(traverse=False)
        entry = ElementIndex(domain).element_class_entry(Enclosing.Ledger)

        assert entry is not None
        assert entry.qualname.endswith(".Enclosing.Ledger")

    def test_a_rebuilt_element_is_pinned_through_descriptors(self):
        # A ``classmethod`` or ``property`` wraps its function in a descriptor. The index
        # reads the function through the descriptor. Without that step, the index finds
        # no methods to compare and matches the module-level decoy.
        domain = self._domain()

        @domain.aggregate
        class Wrapped:
            wrapped_id = Identifier(identifier=True)

            @classmethod
            def build(cls) -> None:
                pass

            @property
            def shown(self) -> str:
                return "shown"

        domain.init(traverse=False)
        entry = ElementIndex(domain).element_class_entry(Wrapped)

        assert entry is not None
        assert entry.qualname.endswith(".<locals>.Wrapped")
        assert [m.name for m in entry.methods] == ["build", "shown"]

    def test_an_ambiguous_rebuilt_element_with_no_methods_resolves_to_nothing(self):
        # The two ``Fieldless`` classes have the same module and qualname. The index
        # cannot tell them apart and returns ``None``.
        domain = self._domain()

        @domain.aggregate
        class Fieldless:
            fieldless_id = Identifier(identifier=True)

        domain.init(traverse=False)
        index = ElementIndex(domain)

        assert index.element_class_entry(Fieldless) is None
        assert index.element_methods(Fieldless) == ()
        assert index.roles(Fieldless) == {}


class TestFailOpen:
    def test_element_without_source_is_skipped_without_error(self):
        ghost = type(
            "Ghost", (BaseAggregate,), {"__module__": "protean_no_such_module_xyz"}
        )
        domain = Domain(name="GhostDomain", root_path=PACKAGE_ROOT)
        try:
            domain.register(ghost)
            domain.init(traverse=False)
            index = ElementIndex(domain)

            assert index.element_class_node(ghost) is None
            assert index.element_methods(ghost) == ()
            assert index.role_of(ghost, "anything") is None
            assert index.roles(ghost) == {}
        finally:
            domain.close()

    def test_class_with_a_non_string_module_is_skipped(self, index):
        # A dynamically built class can carry a non-string ``__module__``. The index never
        # passes it to the provider as a module name.
        odd = type("Odd", (), {"__module__": 42})

        assert index.element_class_node(odd) is None
        assert index.element_methods(odd) == ()
        assert index.roles(odd) == {}

    def test_unparseable_module_is_skipped_and_the_package_still_indexes(
        self, tmp_path
    ):
        package = tmp_path / "brokenpkg"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "good.py").write_text("class Good:\n    pass\n", encoding="utf-8")
        (package / "bad.py").write_text("class Broken(\n", encoding="utf-8")

        index = ElementIndex(Domain(name="Broken", root_path=str(package)))
        keys = [(c.module, c.qualname) for c in index.classes()]

        assert keys == [("brokenpkg.good", "Good")]

    def test_class_with_an_unhashable_metaclass_has_no_role(self, index):
        # A metaclass can set ``__hash__ = None``, so the registered-element map cannot
        # look the class up. The index treats it as an element the domain does not know.

        class UnhashableMeta(type):
            __hash__ = None

        unhashable = UnhashableMeta("Unhashable", (), {"method": lambda self: None})
        with pytest.raises(TypeError):
            hash(unhashable)

        assert index.role_of(unhashable, "method") is None
        assert index.roles(unhashable) == {}

    def test_empty_root_path_yields_an_empty_index(self):
        index = ElementIndex(Domain(name="NoRoot", root_path=""))

        assert index.classes() == ()
        assert index.class_entry("brokenpkg.good", "Good") is None


class TestRepr:
    def test_a_class_entry_names_its_module_and_qualname(self, index):
        entry = index.class_entry(WALKED_ELEMENTS, "Wallet")

        assert repr(entry) == f"<ClassEntry {WALKED_ELEMENTS}:Wallet>"

    def test_a_method_entry_names_its_method_and_line(self, index):
        method = index.class_entry(WALKED_ELEMENTS, "Wallet").method("rename")

        assert repr(method) == f"<MethodEntry rename line {method.node.lineno}>"


class TestSourceShapes:
    # ``behavioral_domain`` holds none of these shapes, so each test writes its own
    # source.

    @staticmethod
    def _index_for(tmp_path, source):
        package = tmp_path / "shapespkg"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "mod.py").write_text(dedent(source), encoding="utf-8")
        return ElementIndex(Domain(name="Shapes", root_path=str(package)))

    def test_first_definition_of_a_duplicated_class_wins(self, tmp_path):
        # The first definition wins, so the index is the same in any walk order.
        index = self._index_for(
            tmp_path,
            """
            class Twice:
                def first(self): ...

            class Twice:
                def second(self): ...
            """,
        )

        assert [m.name for m in index.methods("shapespkg.mod", "Twice")] == ["first"]

    def test_first_definition_of_a_duplicated_method_wins(self, tmp_path):
        index = self._index_for(
            tmp_path,
            """
            class Once:
                @alpha
                def same(self): ...

                @beta
                def same(self): ...
            """,
        )
        method = index.class_entry("shapespkg.mod", "Once").method("same")

        assert method.decorators == ("alpha",)

    def test_dotted_decorator_reads_as_its_last_segment(self, tmp_path):
        index = self._index_for(
            tmp_path,
            """
            class Handler:
                @protean.handle
                def act(self): ...

                @protean.mixins.handle(Thing)
                def react(self): ...
            """,
        )
        entry = index.class_entry("shapespkg.mod", "Handler")

        assert entry.method("act").decorators == ("handle",)
        assert entry.method("react").decorators == ("handle",)

    def test_class_declared_inside_a_conditional_is_indexed(self, tmp_path):
        index = self._index_for(
            tmp_path,
            """
            if True:
                class Conditional:
                    def here(self): ...
            """,
        )

        assert index.class_node("shapespkg.mod", "Conditional") is not None

    def test_classes_in_try_with_and_else_bodies_are_indexed(self, tmp_path):
        index = self._index_for(
            tmp_path,
            """
            import contextlib

            try:
                class InTry: ...
            except ImportError:
                class InExcept: ...
            else:
                class InElse: ...
            finally:
                class InFinally: ...

            with contextlib.nullcontext():
                class InWith: ...

            for _ in range(1):
                class InFor: ...
            """,
        )
        found = {c.qualname for c in index.classes()}

        assert found == {
            "InTry",
            "InExcept",
            "InElse",
            "InFinally",
            "InWith",
            "InFor",
        }

    def test_class_nested_inside_a_method_gets_both_segments(self, tmp_path):
        index = self._index_for(
            tmp_path,
            """
            class Outer:
                def build(self):
                    class Inner:
                        def deep(self): ...
                    return Inner
            """,
        )

        assert [c.qualname for c in index.classes()] == [
            "Outer",
            "Outer.build.<locals>.Inner",
        ]
        assert [m.name for m in index.methods("shapespkg.mod", "Outer")] == ["build"]
        assert [
            m.name for m in index.methods("shapespkg.mod", "Outer.build.<locals>.Inner")
        ] == ["deep"]

    def test_methods_wrapped_in_a_conditional_are_still_methods(self, tmp_path):
        index = self._index_for(
            tmp_path,
            """
            from typing import TYPE_CHECKING

            class Wrapped:
                def plain(self): ...

                if TYPE_CHECKING:
                    def conditional(self): ...

                try:
                    def guarded(self): ...
                except ImportError:
                    pass

                class Nested:
                    def not_mine(self): ...
            """,
        )

        assert [m.name for m in index.methods("shapespkg.mod", "Wrapped")] == [
            "conditional",
            "guarded",
            "plain",
        ]

    def test_a_deeply_nested_expression_does_not_break_the_walk(self, tmp_path):
        # The walk descends statements only. If the walk descended into expressions, one
        # long arithmetic expression would pass the recursion limit. The whole package's
        # index would then be lost.
        index = self._index_for(
            tmp_path,
            "x = " + "+".join("1" for _ in range(2000)) + "\n\nclass After: ...\n",
        )

        assert [c.qualname for c in index.classes()] == ["After"]


class TestCachingAndDeterminism:
    def test_the_package_is_walked_once(self, domain, monkeypatch):
        provider = SourceProvider(domain)
        walks = []
        real_iter_trees = provider.iter_trees
        monkeypatch.setattr(
            provider,
            "iter_trees",
            lambda: (walks.append(1), real_iter_trees())[1],
        )
        index = ElementIndex(domain, provider)

        index.classes()
        index.classes()
        index.element_class_node(elements.Wallet)
        index.class_entry(WALKED_HELPERS, "LabelFormatter")

        assert walks == [1]

    def test_repeated_lookups_return_the_same_node(self, index):
        first = index.element_class_node(elements.Wallet)
        second = index.element_class_node(elements.Wallet)

        assert first is second

    def test_an_on_demand_module_is_indexed_once(self, domain, monkeypatch):
        # The provider caches trees, and re-indexing a cached tree on each lookup would
        # rebuild every entry.
        provider = SourceProvider(domain)
        asked = []
        real_tree = provider.tree
        monkeypatch.setattr(
            provider,
            "tree",
            lambda name: (asked.append(name), real_tree(name))[1],
        )
        index = ElementIndex(domain, provider)

        index.element_class_node(elements.Wallet)
        index.element_class_node(elements.WalletRepository)
        index.role_of(elements.Wallet, "rename")

        assert asked == [ELEMENTS_MODULE]

    def test_the_registry_is_read_once(self):
        # The index snapshots the element map on the first role query, one index per
        # build. An element registered after the build starts is not part of that build.
        partial = Domain(name="Snapshot", root_path=PACKAGE_ROOT)
        try:
            partial.register(elements.Wallet, event_sourced=True)
            partial.register(elements.WalletOpened, part_of=elements.Wallet)
            partial.register(elements.FundsDeposited, part_of=elements.Wallet)
            partial.register(elements.Purse)
            partial.init(traverse=False)
            index = ElementIndex(partial)
            assert index.role_of(elements.Wallet, "rename") is not None

            partial.register(elements.WalletRepository, part_of=elements.Purse)

            assert index.roles(elements.WalletRepository) == {}
            assert ElementIndex(partial).roles(elements.WalletRepository) == {
                "find_by_label": MethodRole.REPOSITORY_METHOD
            }
        finally:
            partial.close()

    def test_entries_cannot_be_rewritten_under_a_later_rule(self, index):
        # Every rule in a build shares these entries, so a mutable entry would let one
        # rule change the entries the next rule reads.
        entry = index.element_class_entry(elements.Wallet)
        method = entry.method("rename")

        with pytest.raises(FrozenInstanceError):
            entry.node = None
        with pytest.raises(FrozenInstanceError):
            method.decorators = ("handle",)

    def test_two_independent_builds_agree(self, domain):
        def snapshot(index):
            return [
                (c.module, c.qualname, tuple(m.name for m in c.methods))
                for c in index.classes()
            ]

        assert snapshot(ElementIndex(domain)) == snapshot(ElementIndex(domain))


class TestBuilderWiring:
    def test_index_is_created_once_and_shares_the_builders_provider(self, domain):
        builder = IRBuilder(domain)

        assert builder.index is builder.index
        # The index and the builder share the provider, so the provider parses the file
        # once and the index returns a node of the cached tree.
        tree = builder.source.tree(ELEMENTS_MODULE)
        node = builder.index.element_class_node(elements.Wallet)
        assert any(child is node for child in ast.walk(tree))

    def test_build_consumes_the_index_through_the_filter_path_rule(self, domain):
        # The ``UNINDEXED_FILTER_PATH`` rule reads method bodies through the behavioral
        # view, so a build creates the shared index. The builder creates it once, on
        # demand, and shares it with the view.
        builder = IRBuilder(domain)
        builder.build()

        assert builder._index is not None
        assert builder._view is not None
        assert builder._view._index is builder._index
