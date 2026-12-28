import ast
import dataclasses
from pathlib import Path
from textwrap import dedent, indent

import pytest

from protean import Domain
from protean.ir.analysis import (
    ComparisonFact,
    ElementIndex,
    FactCatalog,
    ReceiverRole,
    SourceProvider,
    SymbolResolver,
    ValueRef,
)
from protean.ir.builder import IRBuilder
from tests.ir.support import behavioral_domain
from tests.ir.support.behavioral_domain import behavior

pytestmark = pytest.mark.no_test_domain

#: The behavior module under the name Python resolves. Fully qualified names (FQNs)
#: built from the walked name do not match what the registry recorded.
BEHAVIOR_MODULE = behavior.__name__

PACKAGE_ROOT = str(Path(behavioral_domain.__file__).parent)


def _make_pkg(tmp_path, source):
    root = tmp_path / "pkg"
    root.mkdir(parents=True, exist_ok=True)
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "mod.py").write_text(dedent(source), encoding="utf-8")
    return root


def _walked_catalog(root):
    """Return a catalog and its index, with ``pkg`` cached under its walked names.

    The package walk reads the files from disk, so trees and symbol tables are keyed
    under the walked module names and nothing is imported. A test fetches a method
    node through the index without walking again.
    """
    domain = Domain(name="Facts", root_path=str(root))
    provider = SourceProvider(domain)
    dict(provider.iter_trees())
    index = ElementIndex(domain, provider)
    resolver = SymbolResolver(domain, provider)
    return FactCatalog(domain, provider, index, resolver), index


def _method_facts(catalog, index, module, qualname, method_name):
    entry = index.class_entry(module, qualname)
    assert entry is not None, f"{module}:{qualname} must be indexed"
    method = entry.method(method_name)
    assert method is not None, f"{qualname}.{method_name} must be a method"
    return catalog.method_facts(module, method.node)


# Function scope: inline tests register the same classes in their own domains.
@pytest.fixture
def order_domain():
    domain = Domain(name="Behavioral", root_path=PACKAGE_ROOT)
    domain.register(behavior.Order)
    domain.register(behavior.OrderShipped)
    domain.register(behavior.OrderRepository)
    domain.init(traverse=False)
    yield domain
    domain.close()


@pytest.fixture
def order_catalog(order_domain):
    return FactCatalog(order_domain)


class TestAttributeFacts:
    def test_a_write_and_a_read_are_told_apart(self, order_catalog):
        facts = order_catalog.element_facts(behavior.Order)["ship"]

        assert len(facts.attributes) > 0, "ship must record attribute facts"
        writes = {a.name for a in facts.attributes if a.is_write}
        reads = {a.name for a in facts.attributes if not a.is_write}

        assert "status" in writes
        assert "status" not in reads
        assert "total" in reads
        assert "total" not in writes

    def test_the_receiver_of_a_self_attribute_is_self(self, order_catalog):
        facts = order_catalog.element_facts(behavior.Order)["ship"]

        status = next(a for a in facts.attributes if a.name == "status")

        assert status.receiver == "self"

    def test_an_augmented_assignment_is_a_write(self, order_catalog):
        # ``self.stock += 1`` reads and writes ``self.stock``. The grammar models its
        # target as a store, so the fact is a write, the half that a lost-write rule reads.
        facts = order_catalog.element_facts(behavior.Order)["restock"]

        stock = [a for a in facts.attributes if a.name == "stock"]

        assert len(stock) == 1
        assert stock[0].is_write is True

    def test_a_delete_is_a_write_and_is_told_apart(self, tmp_path):
        # The grammar models ``del self.status`` as a store, so it is a write.
        # ``is_delete`` lets a rule that reads a write as a stored value leave it out.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        self.status = "x"
                        del self.marker
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        by_name = {a.name: a for a in facts.attributes}

        assert by_name["marker"].is_write is True
        assert by_name["marker"].is_delete is True
        assert by_name["status"].is_write is True
        assert by_name["status"].is_delete is False

    def test_a_subscript_write_reads_the_container(self, tmp_path):
        # The grammar stores into the subscript of ``self.items[0] = 5`` and loads
        # ``self.items``, so the fact is a read of ``items``. A mutation rule built on these
        # facts has to allow for this documented limit.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        self.items[0] = 5
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        items = [a for a in facts.attributes if a.name == "items"]

        assert len(items) == 1
        assert items[0].is_write is False

    def test_a_nested_attribute_write_reads_the_container(self, tmp_path):
        # ``self.a.b = 1`` writes ``b`` with no plain-name receiver and reads ``a``, so no
        # ``self.a`` write exists. This is a documented limit of the grammar's ctx.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        self.a.b = 1
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        by_name = {a.name: a for a in facts.attributes}

        assert by_name["b"].is_write is True
        assert by_name["b"].receiver is None
        assert by_name["a"].is_write is False

    def test_a_call_method_name_is_not_an_attribute_fact(self, order_catalog):
        # ``filter`` in ``self._dao.filter`` names the call and is no data access.
        # The catalog still records ``self._dao`` as an attribute fact.
        facts = order_catalog.element_facts(behavior.OrderRepository)["active"]

        names = {a.name for a in facts.attributes}

        assert "filter" not in names
        assert "_dao" in names


class TestCallFacts:
    def test_a_repository_query_resolves_its_role_and_field(self, order_catalog):
        facts = order_catalog.element_facts(behavior.OrderRepository)["active"]

        query = next(c for c in facts.calls if c.method == "filter")

        assert query.receiver_role is ReceiverRole.REPOSITORY_QUERY
        assert "status" in query.field_names

    def test_a_raise_call_is_classified(self, order_catalog):
        facts = order_catalog.element_facts(behavior.Order)["ship"]

        raises = [c for c in facts.calls if c.method == "raise_"]

        assert len(raises) == 1
        assert raises[0].receiver_role is ReceiverRole.RAISE_

    def test_a_query_field_from_an_inline_q(self, order_catalog):
        facts = order_catalog.element_facts(behavior.OrderRepository)["by_reference"]

        query = next(c for c in facts.calls if c.method == "find")

        assert query.receiver_role is ReceiverRole.REPOSITORY_QUERY
        assert "reference" in query.field_names

    def test_a_unit_of_work_receiver_is_classified(self, order_catalog):
        facts = order_catalog.element_facts(behavior.OrderRepository)["in_transaction"]

        commit = next(c for c in facts.calls if c.method == "commit")

        assert commit.receiver_role is ReceiverRole.UNIT_OF_WORK

    def test_a_dynamic_keyword_query_names_no_field(self, order_catalog):
        facts = order_catalog.element_facts(behavior.OrderRepository)["dynamic"]

        query = next(c for c in facts.calls if c.method == "filter")

        assert query.dynamic_kwargs is True
        assert query.field_names == ()

    def test_the_whole_query_surface_recognises_and_extracts_fields(self, tmp_path):
        # The corpus covers ``filter`` and ``find`` only. Each other query method on
        # ``self._dao`` is a ``REPOSITORY_QUERY`` and names its keyword field.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Repo:
                    def run(self):
                        self._dao.get(order_id="1")
                        self._dao.find_by(email="a@b.c")
                        self._dao.add(item="x")
                        self._dao.exclude(status="void")
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Repo", "run")

        assert len(facts.calls) >= 4
        by_method = {c.method: c for c in facts.calls}
        for name, field in (
            ("get", "order_id"),
            ("find_by", "email"),
            ("add", "item"),
            ("exclude", "status"),
        ):
            call = by_method[name]
            assert call.receiver_role is ReceiverRole.REPOSITORY_QUERY, name
            assert field in call.field_names, name

    def test_resolvable_callee_and_receiver_fqns_are_reported(self, tmp_path):
        # The fixture corpus calls only methods on ``self``, so its facts leave both fully
        # qualified name fields ``None``. ``helper()`` resolves its callee's fully
        # qualified name. ``os.getcwd()`` resolves the fully qualified names of its
        # receiver and its callee.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                import os

                def helper():
                    pass

                class Service:
                    def run(self):
                        helper()
                        os.getcwd()
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        helper = next(c for c in facts.calls if c.method == "helper")
        getcwd = next(c for c in facts.calls if c.method == "getcwd")

        assert helper.callee_fqn == "pkg.mod.helper"
        assert helper.receiver_fqn is None
        assert getcwd.callee_fqn == "os.getcwd"
        assert getcwd.receiver_fqn == "os"

    def test_a_unit_of_work_name_receiver_is_classified(self, tmp_path):
        # ``UnitOfWork.commit()`` on the imported class gets ``UNIT_OF_WORK`` from the
        # resolved FQN. The corpus covers only the inline ``UnitOfWork()`` construction.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                from protean.core.unit_of_work import UnitOfWork

                class Service:
                    def run(self):
                        UnitOfWork.commit()
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        commit = next(c for c in facts.calls if c.method == "commit")

        assert commit.receiver_role is ReceiverRole.UNIT_OF_WORK

    def test_a_non_q_positional_call_in_a_query_contributes_no_field(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        self._dao.find(build(), status="new")
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        query = next(c for c in facts.calls if c.method == "find")

        assert query.field_names == ("status",)

    def test_a_computed_callee_has_no_method_name(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self, funcs):
                        funcs[0]()
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert len(facts.calls) == 1
        call = facts.calls[0]
        assert call.method is None
        assert call.callee_fqn is None
        assert call.receiver_role is ReceiverRole.UNKNOWN


class TestConstructionFacts:
    def test_constructing_a_registered_aggregate_is_a_construction(self, order_catalog):
        facts = order_catalog.element_facts(behavior.OrderRepository)["seed"]

        assert len(facts.constructions) == 1
        construction = facts.constructions[0]

        assert construction.fqn == f"{BEHAVIOR_MODULE}.Order"
        assert "status" in construction.field_names
        # ``Order(order_id=..., status=...)`` passes no positional argument, so
        # its keyword names are the whole field set.
        assert construction.positional_template is False

    def test_a_construction_is_not_also_a_call(self, order_catalog):
        facts = order_catalog.element_facts(behavior.OrderRepository)["seed"]

        assert len(facts.constructions) == 1
        assert [c.method for c in facts.calls if c.method == "Order"] == []

    def test_a_plain_non_domain_call_yields_no_construction(self, order_catalog):
        # Only a domain-element callee makes a construction. A query call on
        # ``self._dao`` is a call fact alone.
        facts = order_catalog.element_facts(behavior.OrderRepository)["active"]

        assert len(facts.calls) > 0
        assert facts.constructions == ()

    def test_a_spread_construction_is_dynamic_and_names_no_field(self, order_catalog):
        facts = order_catalog.element_facts(behavior.OrderRepository)["seed_dynamic"]

        assert len(facts.constructions) == 1
        construction = facts.constructions[0]

        assert construction.fqn == f"{BEHAVIOR_MODULE}.Order"
        assert construction.dynamic_kwargs is True
        assert construction.field_names == ()

    def test_a_template_construction_names_a_positional_argument(self, order_catalog):
        # A positional argument raises ``TypeError`` at runtime, and the catalog cannot
        # see the keys it holds. ``positional_template`` marks the keyword names as an
        # incomplete field set.
        facts = order_catalog.element_facts(behavior.OrderRepository)["seed_template"]

        assert len(facts.constructions) == 1
        construction = facts.constructions[0]

        assert construction.positional_template is True
        assert construction.dynamic_kwargs is False
        assert construction.field_names == ("status",)

    def test_a_nested_construction_is_recorded(self, order_catalog):
        facts = order_catalog.element_facts(behavior.Order)["ship"]

        assert len(facts.constructions) == 1
        assert facts.constructions[0].fqn == f"{BEHAVIOR_MODULE}.OrderShipped"


class TestReceiverConservatism:
    def test_a_variable_held_repo_is_left_unknown(self, tmp_path):
        # Only dataflow can tell what a local variable holds. The role stays ``UNKNOWN``.
        # The catalog still records the field and does not call the receiver a repository.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        repo = get_repo()
                        repo.filter(status="active")
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        query = next(c for c in facts.calls if c.method == "filter")

        assert query.receiver_role is ReceiverRole.UNKNOWN
        assert "status" in query.field_names

    @pytest.mark.parametrize(
        ("body", "method"),
        [
            # A chain rooted at a local variable is as unresolvable as the bare
            # variable.
            pytest.param(
                'repo = get_repo()\n        repo.query.filter(status="active")',
                "filter",
                id="attribute-chain-rooted-at-a-variable",
            ),
            # A method named ``add`` on a plain variable is not statically a
            # repository, so it is not misclassified as a query.
            pytest.param(
                "items = collect()\n        items.add(value=1)",
                "add",
                id="variable-held-object-named-add",
            ),
            # A method on an arbitrary call result is less knowable than a
            # variable: its callee resolves to nothing.
            pytest.param(
                'get_repo().filter(status="active")',
                "filter",
                id="call-result",
            ),
            # A subscript has no static root to recognize.
            pytest.param(
                'handlers[0].filter(status="active")',
                "filter",
                id="subscript",
            ),
        ],
    )
    def test_a_receiver_with_no_recognizable_root_is_left_unknown(
        self, tmp_path, body, method
    ):
        source = f"class Service:\n    def run(self, handlers):\n        {body}\n"
        catalog, index = _walked_catalog(_make_pkg(tmp_path, source))
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        call = next(c for c in facts.calls if c.method == method)

        assert call.receiver_role is ReceiverRole.UNKNOWN

    def test_a_self_receiver_calling_a_non_query_method_is_left_unknown(self, tmp_path):
        # The role comes from the method name. ``compute`` is not a query method and not
        # ``raise_``.
        source = "class Service:\n    def run(self):\n        self.compute()\n"
        catalog, index = _walked_catalog(_make_pkg(tmp_path, source))
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        call = next(c for c in facts.calls if c.method == "compute")

        assert call.receiver_role is ReceiverRole.UNKNOWN

    def test_a_self_rooted_generic_method_is_a_known_false_positive(self, tmp_path):
        # This test pins a documented precision limit.
        # ``self.cache.get(...)`` has the same method name as a query on a recognized
        # ``self`` receiver. The catalog tags it ``REPOSITORY_QUERY`` until type
        # information can tell the two apart. The tag is stable. A consumer has to allow for
        # this false positive.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        self.cache.get("k")
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        get = next(c for c in facts.calls if c.method == "get")

        assert get.receiver_role is ReceiverRole.REPOSITORY_QUERY

    def test_a_programmatically_composed_q_names_no_field(self, tmp_path):
        # The catalog reads field names only from an inline ``Q(field=...)``, and a ``Q``
        # held in a variable gives none.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self, dao, q):
                        self._dao.find(q)
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        query = next(c for c in facts.calls if c.method == "find")

        assert query.receiver_role is ReceiverRole.REPOSITORY_QUERY
        assert query.field_names == ()

    def test_fields_are_extracted_even_when_the_receiver_is_unknown(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                from protean.utils.query import Q

                class Service:
                    def run(self, repo):
                        repo.find(Q(reference="r"), status="new")
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        query = next(c for c in facts.calls if c.method == "find")

        assert query.receiver_role is ReceiverRole.UNKNOWN
        assert set(query.field_names) == {"reference", "status"}


class TestScope:
    def test_a_call_in_a_nested_function_is_not_this_methods_fact(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        self.outer()

                        def inner():
                            self.hidden()
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        methods = {c.method for c in facts.calls}

        assert "outer" in methods
        assert "hidden" not in methods

    def test_a_call_in_a_comprehension_is_this_methods_fact(self, tmp_path):
        # The catalog treats a comprehension as part of the method, so it records a call
        # inside one.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self, rows):
                        return [transform(row) for row in rows]
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert "transform" in {c.method for c in facts.calls}


def _comparisons(tmp_path, body):
    """Return the comparison facts of ``Service.run`` whose body is ``body``.

    The module defines ``OrderStatus`` so that a ``.value`` operand resolves.
    """
    source = (
        "from enum import Enum\n\n\n"
        "class OrderStatus(Enum):\n"
        '    SHIPPED = "shipped"\n\n\n'
        "class Service:\n"
        "    def run(self, order, a):\n" + indent(dedent(body).strip(), " " * 8) + "\n"
    )
    catalog, index = _walked_catalog(_make_pkg(tmp_path, source))
    return _method_facts(catalog, index, "pkg.mod", "Service", "run").comparisons


def _only(comparisons) -> ComparisonFact:
    assert len(comparisons) == 1, comparisons
    return comparisons[0]


class TestComparisonFacts:
    def test_a_text_comparison_records_name_receiver_operator_operand_and_line(
        self, tmp_path
    ):
        fact = _only(_comparisons(tmp_path, 'return self.status == "shipped"'))

        assert fact.name == "status"
        assert fact.receiver == "self"
        assert fact.operator == "=="
        assert fact.operands == ("shipped",)
        # The body starts on line 10 of the generated module.
        assert fact.location.line == 10

    def test_an_int_literal_is_an_operand(self, tmp_path):
        fact = _only(_comparisons(tmp_path, "return self.priority == 2"))

        assert fact.name == "priority"
        assert fact.receiver == "self"
        assert fact.operator == "=="
        assert fact.operands == (2,)
        assert type(fact.operands[0]) is int
        assert fact.location.line == 10

    @pytest.mark.parametrize(
        "body", ["return self.flag == True", "return self.ratio == 1.5"]
    )
    def test_a_bool_or_float_literal_is_no_operand(self, tmp_path, body):
        assert _comparisons(tmp_path, body) == ()

    def test_not_equal_is_recorded(self, tmp_path):
        assert (
            _only(_comparisons(tmp_path, 'return self.status != "x"')).operator == "!="
        )

    @pytest.mark.parametrize(
        ("body", "operator"),
        [
            ('return self.status in ("a", "b")', "in"),
            ('return self.status in ["a", "b"]', "in"),
            ('return self.status not in {"a", "b"}', "not in"),
        ],
    )
    def test_a_membership_test_records_each_container_item(
        self, tmp_path, body, operator
    ):
        fact = _only(_comparisons(tmp_path, body))

        assert fact.operator == operator
        assert sorted(fact.operands) == ["a", "b"]
        assert fact.complete is True

    def test_a_mixed_container_keeps_text_int_and_value_items(self, tmp_path):
        fact = _only(
            _comparisons(
                tmp_path,
                'return self.status in ("a", 1, 1.5, None, a, OrderStatus.SHIPPED.value)',
            )
        )

        assert fact.operands == ("a", 1, ValueRef("pkg.mod.OrderStatus.SHIPPED"))
        assert fact.complete is False

    def test_a_starred_item_makes_the_container_incomplete(self, tmp_path):
        fact = _only(_comparisons(tmp_path, 'return self.status in ("a", *a)'))

        assert fact.operands == ("a",)
        assert fact.complete is False

    def test_a_negative_int_literal_is_an_operand(self, tmp_path):
        fact = _only(_comparisons(tmp_path, "return self.priority == -1"))

        assert fact.operands == (-1,)

    @pytest.mark.parametrize(
        "body",
        [
            'return self.status == -"x"',
            "return self.flag == -True",
            "return self.status == +1",
            "return self.status == make().MEMBER.value",
        ],
    )
    def test_other_expressions_are_no_operand(self, tmp_path, body):
        assert _comparisons(tmp_path, body) == ()

    def test_a_container_on_the_left_of_in_gives_no_fact(self, tmp_path):
        assert _comparisons(tmp_path, 'return ("a",) in self.status') == ()

    def test_a_container_with_no_recognized_item_gives_no_fact(self, tmp_path):
        assert _comparisons(tmp_path, "return self.status in (a, 1.5)") == ()

    def test_membership_in_a_name_gives_no_fact(self, tmp_path):
        assert _comparisons(tmp_path, "return self.status in a") == ()

    def test_a_container_compared_by_equality_gives_no_fact(self, tmp_path):
        assert _comparisons(tmp_path, 'return self.status == ("a",)') == ()

    def test_a_value_operand_records_the_resolved_fqn(self, tmp_path):
        fact = _only(
            _comparisons(tmp_path, "return self.status == OrderStatus.SHIPPED.value")
        )

        assert fact.name == "status"
        assert fact.operands == (ValueRef("pkg.mod.OrderStatus.SHIPPED"),)

    def test_an_unresolved_value_root_records_none(self, tmp_path):
        fact = _only(
            _comparisons(tmp_path, "return self.status == Unknown.MEMBER.value")
        )

        assert fact.operands == (ValueRef(None),)

    @pytest.mark.parametrize(
        "body",
        [
            "OrderStatus = a\nreturn self.status == OrderStatus.SHIPPED.value",
            "return [self.status == OrderStatus.SHIPPED.value for OrderStatus in a]",
        ],
    )
    def test_a_value_root_the_method_binds_records_none(self, tmp_path, body):
        assert _only(_comparisons(tmp_path, body)).operands == (ValueRef(None),)

    def test_a_parameter_shadows_a_module_name_in_a_value_operand(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class OrderStatus:
                    pass

                class Service:
                    def run(self, OrderStatus):
                        return self.status == OrderStatus.SHIPPED.value
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert _only(facts.comparisons).operands == (ValueRef(None),)

    def test_a_method_local_import_resolves_a_value_operand(self, tmp_path):
        fact = _only(
            _comparisons(
                tmp_path,
                """
                from other import OrderStatus
                return self.status == OrderStatus.SHIPPED.value
                """,
            )
        )

        assert fact.operands == (ValueRef("other.OrderStatus.SHIPPED"),)

    @pytest.mark.parametrize(
        ("body", "rebound"),
        [
            ('return self.status == "x"', False),
            ('return order.status == "x"', False),
            ('return [self.status == "x" for item in a]', False),
            ('return [self.status == "x" for self in a]', True),
            ('self = a\nreturn self.status == "x"', True),
            ('from other import self\nreturn self.status == "x"', True),
            ('return "x" == self.status or [self for self in a]', False),
        ],
    )
    def test_a_rebound_receiver_is_marked(self, tmp_path, body, rebound):
        assert _only(_comparisons(tmp_path, body)).rebound_receiver is rebound

    def test_the_attribute_may_sit_on_the_right(self, tmp_path):
        fact = _only(_comparisons(tmp_path, 'return "shipped" == self.status'))

        assert fact.name == "status"
        assert fact.receiver == "self"
        assert fact.operands == ("shipped",)

    def test_a_chain_records_only_the_recognized_pair(self, tmp_path):
        fact = _only(_comparisons(tmp_path, 'return a == self.status == "x"'))

        assert fact.name == "status"
        assert fact.operands == ("x",)

    @pytest.mark.parametrize(
        "body",
        [
            "return self.status == self.kind",
            "return a == self.status",
            'return self.status < "x"',
            'return self.status is "x"',
            'return a == "x"',
        ],
    )
    def test_a_pair_with_no_attribute_and_operand_gives_no_fact(self, tmp_path, body):
        assert _comparisons(tmp_path, body) == ()

    def test_a_non_self_receiver_is_recorded_by_name(self, tmp_path):
        fact = _only(_comparisons(tmp_path, 'return order.status == "x"'))

        assert fact.receiver == "order"

    def test_the_own_value_of_a_field_has_no_plain_receiver(self, tmp_path):
        fact = _only(_comparisons(tmp_path, 'return self.status.value == "x"'))

        assert fact.name == "value"
        assert fact.receiver is None

    @pytest.mark.parametrize(
        "body",
        [
            """
            def inner():
                return self.status == "x"
            return inner
            """,
            'return lambda: self.status == "x"',
        ],
    )
    def test_a_comparison_in_a_nested_scope_is_not_this_methods_fact(
        self, tmp_path, body
    ):
        assert _comparisons(tmp_path, body) == ()

    def test_a_comparison_leaves_attribute_and_call_facts_unchanged(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        return self.status == self.compute("x")
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert [(a.name, a.is_write) for a in facts.attributes] == [("status", False)]
        assert [c.method for c in facts.calls] == ["compute"]
        assert facts.comparisons == ()


def _callee_fqns(tmp_path, source, method="run"):
    catalog, index = _walked_catalog(_make_pkg(tmp_path, source))
    facts = _method_facts(catalog, index, "pkg.mod", "Service", method)
    return [c.callee_fqn for c in facts.calls]


class TestMethodLocalImports:
    def test_a_local_import_resolves_a_later_use(self, tmp_path):
        fqns = _callee_fqns(
            tmp_path,
            """
            class Service:
                def run(self):
                    from acme.events import Closed

                    Closed(account_id=1)
            """,
        )

        assert fqns == ["acme.events.Closed"]

    def test_a_local_module_import_resolves_an_attribute_chain(self, tmp_path):
        fqns = _callee_fqns(
            tmp_path,
            """
            class Service:
                def run(self):
                    import acme.events as ev

                    ev.Closed()
            """,
        )

        assert fqns == ["acme.events.Closed"]

    def test_a_use_before_the_import_does_not_resolve(self, tmp_path):
        # Python treats the name as local for the whole function. A use above the import
        # resolves to neither the import nor the module binding.
        fqns = _callee_fqns(
            tmp_path,
            """
            from acme.legacy import Closed

            class Service:
                def run(self):
                    Closed(account_id=1)
                    from acme.events import Closed
            """,
        )

        assert fqns == [None]

    def test_a_sibling_method_does_not_see_the_import(self, tmp_path):
        source = """
            class Service:
                def run(self):
                    from acme.events import Closed

                    Closed()

                def other(self):
                    Closed()
            """

        assert _callee_fqns(tmp_path, source, "run") == ["acme.events.Closed"]
        assert _callee_fqns(tmp_path, source, "other") == [None]

    def test_a_local_import_shadows_a_module_import(self, tmp_path):
        fqns = _callee_fqns(
            tmp_path,
            """
            from acme.legacy import Closed

            class Service:
                def run(self):
                    from acme.events import Closed

                    Closed()
            """,
        )

        assert fqns == ["acme.events.Closed"]

    def test_a_name_with_no_local_import_still_resolves_at_module_level(self, tmp_path):
        fqns = _callee_fqns(
            tmp_path,
            """
            from acme.legacy import Opened

            class Service:
                def run(self):
                    from acme.events import Closed

                    Opened()
                    Closed()
            """,
        )

        assert fqns == ["acme.legacy.Opened", "acme.events.Closed"]

    @pytest.mark.parametrize(
        "nested",
        [
            """
                    def inner():
                        from acme.legacy import Closed
            """,
            """
                    class Inner:
                        from acme.legacy import Closed
            """,
        ],
        ids=["def", "class"],
    )
    def test_an_import_in_a_nested_scope_does_not_bind(self, tmp_path, nested):
        # The nested import binds ``Closed`` in its own scope only. Read as the method's
        # import, it would conflict with the method's own import and leave ``Closed``
        # unresolved.
        source = (
            """
            class Service:
                def run(self):
                    from acme.events import Closed
            """
            + nested
            + """
                    Closed()
            """
        )

        assert _callee_fqns(tmp_path, source) == ["acme.events.Closed"]

    @pytest.mark.parametrize(
        "block",
        [
            """
                    try:
                        from acme.events import Closed
                    except ImportError:
                        pass
            """,
            """
                    if self.enabled:
                        from acme.events import Closed
            """,
            """
                    with self.lock:
                        from acme.events import Closed
            """,
            """
                    for _ in self.rows:
                        from acme.events import Closed
            """,
            """
                    while self.pending:
                        from acme.events import Closed
            """,
        ],
        ids=["try", "if", "with", "for", "while"],
    )
    def test_an_import_inside_a_block_binds(self, tmp_path, block):
        source = (
            """
            class Service:
                def run(self):
            """
            + block
            + """
                    Closed()
            """
        )

        assert _callee_fqns(tmp_path, source) == ["acme.events.Closed"]

    def test_two_imports_with_different_fqns_leave_the_name_unresolved(self, tmp_path):
        fqns = _callee_fqns(
            tmp_path,
            """
            from acme.module import Closed

            class Service:
                def run(self):
                    try:
                        from acme.events import Closed
                    except ImportError:
                        from acme.legacy import Closed

                    Closed()
            """,
        )

        assert fqns == [None]

    def test_two_imports_with_the_same_fqn_bind_it(self, tmp_path):
        fqns = _callee_fqns(
            tmp_path,
            """
            class Service:
                def run(self):
                    if self.enabled:
                        from acme.events import Closed
                    else:
                        from acme import events
                        from acme.events import Closed

                    Closed()
            """,
        )

        assert fqns == ["acme.events.Closed"]

    def test_a_use_between_two_conflicting_imports_does_not_resolve(self, tmp_path):
        fqns = _callee_fqns(
            tmp_path,
            """
            class Service:
                def run(self):
                    from acme.events import Closed

                    Closed()
                    from acme.legacy import Closed

                    Closed()
            """,
        )

        assert fqns == [None, None]

    def test_a_rebound_receiver_root_has_no_role(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        from acme import repos

                        repos = self.factory
                        repos.orders.find(status="open")
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        find = next(c for c in facts.calls if c.method == "find")

        assert find.receiver_fqn is None
        assert find.receiver_role is ReceiverRole.UNKNOWN

    @pytest.mark.parametrize(
        "rebind",
        [
            "Closed = self.factory",
            "for Closed in self.kinds: pass",
            "with self.open() as Closed: pass",
            (
                "try:\n                        pass\n"
                "                    except Exception as Closed:\n"
                "                        pass"
            ),
            "(Closed := self.factory)",
            "del Closed",
        ],
        ids=["assign", "for", "with", "except", "walrus", "del"],
    )
    def test_another_binding_of_the_name_leaves_it_unresolved(self, tmp_path, rebind):
        source = f"""
            from acme.module import Closed

            class Service:
                def run(self):
                    from acme.events import Closed
                    {rebind}
                    Closed()
            """

        assert _callee_fqns(tmp_path, source)[-1] is None

    def test_a_match_capture_leaves_the_name_unresolved(self, tmp_path):
        fqns = _callee_fqns(
            tmp_path,
            """
            from acme.module import Closed, Opened, Moved

            class Service:
                def run(self, value):
                    from acme.events import Closed, Opened, Moved

                    match value:
                        case [*Opened]:
                            pass
                        case {**Moved}:
                            pass
                        case Closed:
                            pass
                    Closed()
                    Opened()
                    Moved()
            """,
        )

        assert fqns == [None, None, None]

    def test_an_escaping_relative_import_does_not_fall_back_to_the_module(
        self, tmp_path
    ):
        # ``from ... import Closed`` names a parent of the top-level package, so it binds
        # no FQN.
        # The name is still local in the method, so the module binding of ``Closed`` does
        # not apply either.
        fqns = _callee_fqns(
            tmp_path,
            """
            from acme.legacy import Closed

            class Service:
                def run(self):
                    from ... import Closed

                    Closed()
            """,
        )

        assert fqns == [None]

    def test_a_relative_import_anchors_on_the_module_package(self, tmp_path):
        fqns = _callee_fqns(
            tmp_path,
            """
            class Service:
                def run(self):
                    from .events import Closed

                    Closed()
            """,
        )

        assert fqns == ["pkg.events.Closed"]

    def test_a_local_unit_of_work_import_gives_its_role(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        from protean.core.unit_of_work import UnitOfWork

                        UnitOfWork().commit()
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        commit = next(c for c in facts.calls if c.method == "commit")

        assert commit.receiver_role is ReceiverRole.UNIT_OF_WORK

    def test_a_locally_imported_receiver_is_recognized(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        from acme import repos

                        repos.orders.find(status="open")
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        find = next(c for c in facts.calls if c.method == "find")

        assert find.receiver_fqn == "acme.repos.orders"
        assert find.receiver_role is ReceiverRole.REPOSITORY_QUERY

    def test_a_locally_imported_q_names_its_fields(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        from protean.utils.query import Q

                        self._dao.filter(Q(reference="r1"))
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        query = next(c for c in facts.calls if c.method == "filter")

        assert query.field_names == ("reference",)

    def test_a_locally_imported_element_is_a_construction(self, order_catalog):
        # ``Order.reorder`` imports ``Order`` inside its body and constructs it.
        facts = order_catalog.element_facts(behavior.Order)["reorder"]

        assert [c.fqn for c in facts.constructions] == [f"{BEHAVIOR_MODULE}.Order"]


class TestDeterminism:
    def test_two_catalogs_over_the_same_source_agree(self):
        facts = []
        for name in ("First", "Second"):
            # A class belongs to one live domain, so each domain closes in turn.
            domain = Domain(name=name, root_path=PACKAGE_ROOT)
            try:
                domain.register(behavior.Order)
                domain.register(behavior.OrderShipped)
                domain.register(behavior.OrderRepository)
                domain.init(traverse=False)
                facts.append(FactCatalog(domain).element_facts(behavior.Order)["ship"])
            finally:
                domain.close()
        first_facts, second_facts = facts

        assert len(first_facts.attributes) > 0
        assert first_facts == second_facts

    def test_facts_are_computed_once_and_cached(self, order_catalog):
        entry = order_catalog._index.element_class_entry(behavior.Order)
        node = entry.method("ship").node

        assert order_catalog.method_facts(entry.module, node) is (
            order_catalog.method_facts(entry.module, node)
        )


class TestFailOpen:
    def test_an_element_with_no_resolvable_source_yields_no_facts(self, order_domain):
        catalog = FactCatalog(order_domain)
        ghost = type("Ghost", (), {"method": lambda self: None})
        ghost.__module__ = "no_such_module_xyz"

        assert catalog.element_facts(ghost) == {}

    def test_method_facts_over_a_module_without_source_do_not_raise(
        self, order_catalog
    ):
        entry = order_catalog._index.element_class_entry(behavior.Order)
        node = entry.method("ship").node

        facts = order_catalog.method_facts("no_such_module_xyz", node)

        assert len(facts.attributes) > 0, "the facts must still be collected"
        assert all(a.location.path is None for a in facts.attributes)

    def test_a_recursion_error_during_the_walk_fails_open(self, tmp_path, monkeypatch):
        # The walk raises ``RecursionError`` on a method that nests an expression deeper
        # than the interpreter's stack. The limit depends on the caller's stack, so a fixed
        # ``.a * 1500`` chain passed alone and collected 1500 facts under the full suite.
        # The test makes the walk raise ``RecursionError`` instead.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        self.helper(x=1)
                """,
            )
        )
        node = index.class_entry("pkg.mod", "Service").method("run").node

        def boom(*args, **kwargs):
            raise RecursionError("simulated stack exhaustion mid-walk")

        monkeypatch.setattr(catalog._resolver, "resolve", boom)

        facts = catalog.method_facts("pkg.mod", node)

        assert facts.attributes == ()
        assert facts.calls == ()
        assert facts.constructions == ()


class TestOrdering:
    def test_facts_come_back_in_line_col_order(self, tmp_path):
        # The pre-order walk already emits facts in ``(line, col)`` order, so the catalog's
        # sort only guards that order. The test checks it on a method with two
        # attribute reads on one line.
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self):
                        first = self.alpha
                        chosen = self.beta or self.gamma
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        positions = [(a.location.line, a.location.col) for a in facts.attributes]

        assert len(positions) >= 3
        assert positions == sorted(positions)
        assert [a.name for a in facts.attributes] == ["alpha", "beta", "gamma"]


class TestRepr:
    SOURCE = """
    class Service:
        def run(self):
            self.helper(x=1)
            self.status = "x"
            print(self.total)
            del self.city
    """

    @pytest.fixture
    def facts(self, tmp_path):
        catalog, index = _walked_catalog(_make_pkg(tmp_path, self.SOURCE))
        return _method_facts(catalog, index, "pkg.mod", "Service", "run")

    def test_a_call_names_its_method_and_line(self, facts):
        call = next(c for c in facts.calls if c.method == "helper")

        assert repr(call) == "<CallFact helper line 4>"

    def test_an_attribute_names_its_kind_and_line(self, facts):
        by_name = {a.name: a for a in facts.attributes}

        assert repr(by_name["status"]) == "<AttributeFact status write line 5>"
        assert repr(by_name["total"]) == "<AttributeFact total read line 6>"
        assert repr(by_name["city"]) == "<AttributeFact city delete line 7>"

    def test_a_comparison_names_its_attribute_operator_and_line(self, tmp_path):
        fact = _only(_comparisons(tmp_path, 'return self.status not in ("x",)'))

        assert repr(fact) == "<ComparisonFact status not in line 10>"

    def test_a_construction_names_its_element_and_line(self, order_catalog):
        facts = order_catalog.element_facts(behavior.OrderRepository)["seed"]
        (construction,) = facts.constructions

        assert repr(construction) == (
            f"<ConstructionFact {BEHAVIOR_MODULE}.Order "
            f"line {construction.location.line}>"
        )


class TestBuilderWiring:
    def test_catalog_shares_the_builders_provider(self, order_domain):
        # The catalog reads a method the builder already parsed, with no second walk.
        builder = IRBuilder(order_domain)
        catalog = FactCatalog(order_domain, builder.source, builder.index)

        facts = catalog.element_facts(behavior.Order)["ship"]

        assert len(facts.attributes) > 0


class TestCallReceiver:
    def test_a_call_records_its_plain_name_receiver(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self, order):
                        self._release(order)
                        order.cancel()
                        self.repo.add(order)
                        helper(order)
                        make().go()
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert [(c.method, c.receiver) for c in facts.calls] == [
            ("_release", "self"),
            ("cancel", "order"),
            ("add", None),
            ("helper", None),
            ("go", None),
            ("make", None),
        ]


class TestCallNode:
    _SOURCE = """
        class Service:
            def run(self, command):
                return [OrderItem.from_value_object(item) for item in command.items]
        """

    def _call(self, root):
        catalog, index = _walked_catalog(root)
        [call] = _method_facts(catalog, index, "pkg.mod", "Service", "run").calls
        return call

    def test_a_call_fact_holds_the_call(self, tmp_path):
        call = self._call(_make_pkg(tmp_path, self._SOURCE))

        assert isinstance(call.node, ast.Call)
        assert isinstance(call.node.args[0], ast.Name)
        assert call.node.args[0].id == "item"

    def test_the_node_stays_out_of_equality_hash_and_repr(self, tmp_path):
        root = _make_pkg(tmp_path, self._SOURCE)

        first, second = self._call(root), self._call(root)

        assert first.node is not second.node
        assert first == second
        assert hash(first) == hash(second)
        assert repr(first) == "<CallFact from_value_object line 4>"
        node = next(f for f in dataclasses.fields(first) if f.name == "node")
        assert not node.repr


class TestLocalCallee:
    def test_a_call_records_whether_the_method_binds_its_callee(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                import os

                def helper(order):
                    pass

                def other(order):
                    pass

                def kept(order):
                    pass

                class Service:
                    def run(self, order, helper, *args, **kwargs):
                        global other
                        assigned = make
                        from os import path
                        helper(order)
                        other(order)
                        assigned(order)
                        args(order)
                        nested(order)
                        path.join()
                        kept(order)
                        os.getcwd()
                        [kept(x) for x in order]

                        def nested(o):
                            kept = o
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert [(c.method, c.local_callee) for c in facts.calls] == [
            ("helper", True),
            ("other", False),
            ("assigned", True),
            ("args", True),
            ("nested", True),
            ("join", False),
            ("kept", False),
            ("getcwd", False),
            ("kept", False),
        ]

    def test_a_bare_annotation_makes_the_callee_local(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                def helper(order):
                    pass

                class Service:
                    def run(self, order):
                        helper: object
                        helper(order)
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert [(c.method, c.local_callee) for c in facts.calls] == [("helper", True)]


class TestReboundReceiver:
    def test_a_call_records_whether_the_method_rebinds_its_receiver(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self, order, others):
                        self._kept(order)
                        order.cancel()
                        [self._shadowed(order) for self in others]
                        self = others
                        self._rebound(order)
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert [(c.method, c.rebound_receiver) for c in facts.calls] == [
            ("_kept", True),
            ("cancel", False),
            ("_shadowed", True),
            ("_rebound", True),
        ]

    def test_an_import_rebinds_the_receiver(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self, order):
                        from elsewhere import worker as self
                        self._release(order)
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert [(c.method, c.rebound_receiver) for c in facts.calls] == [
            ("_release", True)
        ]

    def test_a_parameter_is_not_a_rebound_receiver(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self, order):
                        self._kept(order)
                        order.cancel()
                        [o._each() for o in order]
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert [(c.method, c.rebound_receiver) for c in facts.calls] == [
            ("_kept", False),
            ("cancel", False),
            ("_each", True),
        ]

    def test_a_bare_name_call_has_no_rebound_receiver(self, tmp_path):
        catalog, index = _walked_catalog(
            _make_pkg(
                tmp_path,
                """
                class Service:
                    def run(self, order):
                        helper = order
                        helper()
                """,
            )
        )
        facts = _method_facts(catalog, index, "pkg.mod", "Service", "run")

        assert [(c.method, c.rebound_receiver) for c in facts.calls] == [
            ("helper", False)
        ]
