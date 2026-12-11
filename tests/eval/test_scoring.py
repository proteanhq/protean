"""Score hand-written IRs in the shape ``protean ir show`` emits, with no model.

The produced IRs use a package other than the gold's on purpose, so the tests
also pin matching by class name across projects.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import pytest

from tests.eval.scoring import (
    AmbiguousGoldError,
    _context_map,
    element_signatures,
    score,
    score_boundary,
)

pytestmark = pytest.mark.no_test_domain


def ir_of(
    *,
    package: str = "app",
    aggregates: tuple[str, ...] = (),
    commands: tuple[str, ...] = (),
    events: tuple[str, ...] = (),
    command_handlers: tuple[str, ...] = (),
    event_handlers: tuple[str, ...] = (),
    fields: tuple[tuple[str, str], ...] = (),
) -> dict[str, Any]:
    """Build an IR dict from class names in the shape the scorer reads.

    ``fields`` holds ``(aggregate class name, field name)`` pairs.
    """

    def fqns(module: str, names: tuple[str, ...]) -> list[str]:
        return [f"{package}.{module}.{name}" for name in names]

    elements = {
        "AGGREGATE": fqns("aggregate", aggregates),
        "COMMAND": fqns("commands", commands),
        "EVENT": fqns("events", events),
        "COMMAND_HANDLER": fqns("command_handlers", command_handlers),
        "EVENT_HANDLER": fqns("event_handlers", event_handlers),
    }
    by_aggregate: dict[str, dict[str, Any]] = defaultdict(dict)
    for aggregate, field_name in fields:
        by_aggregate[aggregate][field_name] = {"type": "String"}
    clusters = {
        f"{package}.aggregate.{aggregate}": {
            "aggregate": {
                "name": aggregate,
                "fqn": f"{package}.aggregate.{aggregate}",
                "fields": by_aggregate.get(aggregate, {}),
            }
        }
        for aggregate in aggregates
    }
    return {"elements": elements, "clusters": clusters}


# One element of every scored category plus a second field, so six scored
# elements.
GOLD = ir_of(
    package="gold",
    aggregates=("Order",),
    commands=("PlaceOrder",),
    events=("OrderPlaced",),
    command_handlers=("OrderCommandHandler",),
    fields=(("Order", "id"), ("Order", "customer_name")),
)


class TestKnownGood:
    def test_same_structure_scores_one(self) -> None:
        produced = ir_of(
            package="produced",
            aggregates=("Order",),
            commands=("PlaceOrder",),
            events=("OrderPlaced",),
            command_handlers=("OrderCommandHandler",),
            fields=(("Order", "id"), ("Order", "customer_name")),
        )
        result = score(produced, GOLD)
        assert result.score == 1.0
        assert result.expected == 6
        assert result.missing == ()

    def test_gold_scores_one_against_itself(self) -> None:
        assert score(GOLD, GOLD).score == 1.0


class TestKnownBad:
    @pytest.mark.parametrize(
        ("dropped", "missing_signature"),
        [
            ("aggregate", ("aggregate", "Order")),
            ("command", ("command", "PlaceOrder")),
            ("event", ("event", "OrderPlaced")),
            ("handler", ("handler", "OrderCommandHandler")),
            ("field", ("field", "Order", "customer_name")),
        ],
    )
    def test_dropping_one_element_lowers_the_score_by_a_sixth(
        self, dropped: str, missing_signature: tuple[str, ...]
    ) -> None:
        kwargs: dict[str, Any] = {
            "package": "produced",
            "aggregates": ("Order",),
            "commands": ("PlaceOrder",),
            "events": ("OrderPlaced",),
            "command_handlers": ("OrderCommandHandler",),
            "fields": (("Order", "id"), ("Order", "customer_name")),
        }
        if dropped == "aggregate":
            # A dropped aggregate also takes its fields, so this gold has no fields
            # and the loss is one element.
            gold = ir_of(
                package="gold",
                aggregates=("Order",),
                commands=("PlaceOrder",),
                events=("OrderPlaced",),
                command_handlers=("OrderCommandHandler",),
            )
            produced = ir_of(
                package="produced",
                commands=("PlaceOrder",),
                events=("OrderPlaced",),
                command_handlers=("OrderCommandHandler",),
            )
            result = score(produced, gold)
            assert result.expected == 4
            assert result.score == pytest.approx(3 / 4)
            assert missing_signature in result.missing
            return
        if dropped == "command":
            kwargs["commands"] = ()
        elif dropped == "event":
            kwargs["events"] = ()
        elif dropped == "handler":
            kwargs["command_handlers"] = ()
        elif dropped == "field":
            kwargs["fields"] = (("Order", "id"),)
        produced = ir_of(**kwargs)
        result = score(produced, GOLD)
        assert result.score == pytest.approx(5 / 6)
        assert missing_signature in result.missing
        assert missing_signature not in result.recovered


class TestEqualWeighting:
    def test_dropping_a_field_and_dropping_an_aggregate_cost_the_same(self) -> None:
        gold = ir_of(
            package="gold",
            aggregates=("Order", "Customer"),
            fields=(("Order", "id"), ("Order", "total")),
        )
        # Two aggregates and two fields make four scored elements.
        drop_field = ir_of(
            package="p",
            aggregates=("Order", "Customer"),
            fields=(("Order", "id"),),
        )
        drop_aggregate = ir_of(
            package="p",
            aggregates=("Order",),
            fields=(("Order", "id"), ("Order", "total")),
        )
        field_score = score(drop_field, gold)
        aggregate_score = score(drop_aggregate, gold)
        assert field_score.expected == aggregate_score.expected == 4
        assert field_score.score == aggregate_score.score == pytest.approx(3 / 4)


class TestMatchingCrux:
    def test_a_name_shared_across_categories_does_not_cross_match(self) -> None:
        gold = ir_of(package="gold", aggregates=("Ping",), commands=("Ping",))
        produced = ir_of(package="p", aggregates=("Ping",))
        result = score(produced, gold)
        assert ("aggregate", "Ping") in result.recovered
        assert ("command", "Ping") in result.missing
        assert result.score == pytest.approx(1 / 2)

    def test_a_field_name_is_scoped_to_its_aggregate(self) -> None:
        gold = ir_of(
            package="gold",
            aggregates=("Order", "Invoice"),
            fields=(("Order", "total"), ("Invoice", "total")),
        )
        produced = ir_of(
            package="p",
            aggregates=("Order", "Invoice"),
            fields=(("Order", "total"),),
        )
        result = score(produced, gold)
        assert ("field", "Order", "total") in result.recovered
        assert ("field", "Invoice", "total") in result.missing

    def test_renaming_the_aggregate_drops_every_field_under_it(self) -> None:
        gold = ir_of(
            package="gold",
            aggregates=("Order",),
            fields=(("Order", "id"), ("Order", "total")),
        )
        produced = ir_of(
            package="p",
            aggregates=("Purchase",),
            fields=(("Purchase", "id"), ("Purchase", "total")),
        )
        result = score(produced, gold)
        assert result.recovered == ()
        assert ("field", "Order", "id") in result.missing
        assert ("field", "Order", "total") in result.missing
        assert result.score == 0.0

    def test_a_command_handler_and_event_handler_share_the_handler_category(
        self,
    ) -> None:
        gold = ir_of(package="gold", command_handlers=("H",))
        produced = ir_of(package="p", event_handlers=("H",))
        assert score(produced, gold).score == 1.0


class TestDegenerateInputs:
    def test_empty_produced_ir_scores_zero_without_raising(self) -> None:
        result = score({}, GOLD)
        assert result.score == 0.0
        assert result.recovered == ()
        assert len(result.missing) == 6

    def test_empty_gold_does_not_divide_by_zero(self) -> None:
        result = score(GOLD, {})
        assert result.score == 0.0
        assert result.expected == 0

    def test_signatures_of_empty_ir_are_empty(self) -> None:
        assert element_signatures({}) == set()
        assert element_signatures({"elements": {}, "clusters": {}}) == set()

    def test_a_cluster_aggregate_with_no_name_or_fqn_contributes_no_fields(
        self,
    ) -> None:
        ir = {
            "elements": {},
            "clusters": {
                "a": {"aggregate": {"fields": {"total": {"type": "Integer"}}}},
                "b": {"aggregate": {"fields": {"total": {"type": "Integer"}}}},
            },
        }
        assert element_signatures(ir) == set()


class TestAmbiguousGold:
    @staticmethod
    def _two_contexts_ir() -> dict[str, Any]:
        return {
            "elements": {
                "AGGREGATE": ["sales.order.Order", "billing.order.Order"],
                "COMMAND": [
                    "sales.commands.CreateOrder",
                    "billing.commands.CreateOrder",
                ],
            },
            "clusters": {},
        }

    def test_two_gold_elements_sharing_a_class_name_are_rejected(self) -> None:
        produced = ir_of(package="p", aggregates=("Order",), commands=("CreateOrder",))
        with pytest.raises(AmbiguousGoldError) as excinfo:
            score(produced, self._two_contexts_ir())
        message = str(excinfo.value)
        assert "command/CreateOrder" in message
        assert "sales.commands.CreateOrder" in message
        assert "billing.commands.CreateOrder" in message
        # The message names every collision, beyond the first one found.
        assert "aggregate/Order" in message

    def test_two_gold_aggregates_sharing_a_name_collide_on_their_fields_too(
        self,
    ) -> None:
        gold = {
            "elements": {},
            "clusters": {
                "sales.order.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "sales.order.Order",
                        "fields": {"total": {"type": "Integer"}},
                    }
                },
                "billing.order.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "billing.order.Order",
                        "fields": {"total": {"type": "Integer"}},
                    }
                },
            },
        }
        with pytest.raises(AmbiguousGoldError, match="field/Order/total"):
            score(ir_of(package="p"), gold)

    def test_the_same_collision_in_the_produced_ir_is_not_rejected(self) -> None:
        gold = ir_of(package="gold", aggregates=("Order",), commands=("CreateOrder",))
        result = score(self._two_contexts_ir(), gold)
        assert result.expected == 2
        assert result.score == 1.0

    def test_a_repeated_fqn_is_one_element_not_a_collision(self) -> None:
        gold = {
            "elements": {"COMMAND": ["app.commands.X", "app.commands.X"]},
            "clusters": {},
        }
        assert score(gold, gold).expected == 1


def boundary_ir(
    *,
    package: str = "app",
    clusters: dict[str, dict[str, Any]],
    domain_name: str | None = None,
) -> dict:
    """Build an IR with cluster placement sections and a domain package.

    Each ``clusters`` entry maps an aggregate class name to a spec. The spec's
    optional ``context`` sets the module segment. It defaults to the lowercased
    aggregate name. The spec's other keys name cluster sections and hold tuples of
    element class names. The helper adds each element to its aggregate's cluster
    and to the flat ``elements`` map. ``score`` and ``score_boundary`` can then
    both read a fixture. ``domain_name`` defaults to the package, and a test sets
    it to model a project whose domain name and import package differ.
    """
    domain = domain_name if domain_name is not None else package
    sections = {
        "commands": "COMMAND",
        "events": "EVENT",
        "command_handlers": "COMMAND_HANDLER",
        "event_handlers": "EVENT_HANDLER",
        "entities": "ENTITY",
    }
    elements: dict[str, list[str]] = defaultdict(list)
    ir_clusters: dict[str, Any] = {}
    for aggregate, spec in clusters.items():
        context = spec.get("context", aggregate.lower())
        agg_fqn = f"{package}.{context}.aggregate.{aggregate}"
        elements["AGGREGATE"].append(agg_fqn)
        cluster: dict[str, Any] = {
            "aggregate": {
                "name": aggregate,
                "fqn": agg_fqn,
                "module": f"{package}.{context}.aggregate",
                "fields": {},
            }
        }
        for section, element_key in sections.items():
            members: dict[str, Any] = {}
            for name in spec.get(section, ()):
                fqn = f"{package}.{context}.{section}.{name}"
                members[fqn] = {
                    "name": name,
                    "module": f"{package}.{context}.{section}",
                }
                elements[element_key].append(fqn)
            cluster[section] = members
        ir_clusters[agg_fqn] = cluster
    return {
        "domain": {"normalized_name": domain, "name": domain},
        "elements": dict(elements),
        "clusters": ir_clusters,
    }


def add_duplicate_entity(ir: dict, *, aggregate: str, name: str, module: str) -> None:
    """Add a second entity named *name* under *aggregate*, in *module*.

    The IR keys cluster members and flat elements by FQN, so two entity classes of
    one name in two modules are two entries. :func:`boundary_ir` derives one FQN per
    class name and cannot build this case.
    """
    package = next(iter(ir["clusters"])).split(".", 1)[0]
    agg_fqn = next(
        key
        for key, cluster in ir["clusters"].items()
        if cluster["aggregate"]["name"] == aggregate
    )
    fqn = f"{package}.{module}.entities.{name}"
    ir["clusters"][agg_fqn]["entities"][fqn] = {
        "name": name,
        "module": f"{package}.{module}.entities",
    }
    ir["elements"].setdefault("ENTITY", []).append(fqn)


# Order and Payment each own a create command, a created event and a command
# handler, so six placement elements.
BOUNDARY_GOLD = boundary_ir(
    package="gold",
    clusters={
        "Order": {
            "commands": ("CreateOrder",),
            "events": ("OrderCreated",),
            "command_handlers": ("OrderCommandHandler",),
        },
        "Payment": {
            "commands": ("CreatePayment",),
            "events": ("PaymentCreated",),
            "command_handlers": ("PaymentCommandHandler",),
        },
    },
)


class TestPlacement:
    def test_gold_places_every_element_against_itself(self) -> None:
        result = score_boundary(BOUNDARY_GOLD, BOUNDARY_GOLD)
        assert result.placement == 1.0
        assert result.placement_expected == 6
        assert result.misplaced == ()

    def test_the_same_names_under_the_right_aggregate_place_correctly(self) -> None:
        produced = boundary_ir(
            package="produced",
            clusters={
                "Order": {
                    "commands": ("CreateOrder",),
                    "events": ("OrderCreated",),
                    "command_handlers": ("OrderCommandHandler",),
                },
                "Payment": {
                    "commands": ("CreatePayment",),
                    "events": ("PaymentCreated",),
                    "command_handlers": ("PaymentCommandHandler",),
                },
            },
        )
        assert score_boundary(produced, BOUNDARY_GOLD).placement == 1.0

    def test_the_same_names_under_the_wrong_aggregate_place_zero(self) -> None:
        planted_wrong = boundary_ir(
            package="produced",
            clusters={
                "Order": {
                    "commands": ("CreatePayment",),
                    "events": ("PaymentCreated",),
                    "command_handlers": ("PaymentCommandHandler",),
                },
                "Payment": {
                    "commands": ("CreateOrder",),
                    "events": ("OrderCreated",),
                    "command_handlers": ("OrderCommandHandler",),
                },
            },
        )
        # All eight names are present, so the base score of ``planted_wrong`` stays
        # at 1.0.
        assert score(planted_wrong, BOUNDARY_GOLD).score == 1.0
        wrong = score_boundary(planted_wrong, BOUNDARY_GOLD)
        right = score_boundary(BOUNDARY_GOLD, BOUNDARY_GOLD)
        assert wrong.placement == 0.0
        assert wrong.placement_expected == 6
        assert right.placement > wrong.placement
        assert ("command", "CreateOrder") in wrong.misplaced

    def test_placement_denominator_is_what_was_recovered(self) -> None:
        produced = boundary_ir(
            package="produced", clusters={"Order": {"commands": ("CreateOrder",)}}
        )
        result = score_boundary(produced, BOUNDARY_GOLD)
        assert result.placement == 1.0
        assert result.placement_expected == 1
        assert result.placed == (("command", "CreateOrder"),)

    def test_a_recovered_element_with_no_owning_aggregate_is_misplaced(self) -> None:
        gold = boundary_ir(
            package="gold",
            clusters={
                "Order": {
                    "commands": ("CreateOrder",),
                    "event_handlers": ("OrderNotifier",),
                }
            },
        )
        produced = boundary_ir(
            package="produced", clusters={"Order": {"commands": ("CreateOrder",)}}
        )
        # ``IRBuilder`` puts a handler with no resolvable aggregate in the flat
        # element list and in no cluster.
        produced["elements"]["EVENT_HANDLER"] = ["produced.notify.OrderNotifier"]
        # ``score`` counts the handler as recovered, so the placement score must
        # count it too. ``_flat_placement_signatures`` finds the handler in the flat
        # ``elements`` list.
        assert score(produced, gold).missing == ()
        result = score_boundary(produced, gold)
        assert result.placement == pytest.approx(1 / 2)
        assert result.placement_expected == 2
        assert result.misplaced == (("handler", "OrderNotifier"),)

    def test_entities_count_toward_placement(self) -> None:
        gold = boundary_ir(
            package="gold",
            clusters={"Order": {"entities": ("LineItem",)}, "Payment": {}},
        )
        misplaced = boundary_ir(
            package="produced",
            clusters={"Order": {}, "Payment": {"entities": ("LineItem",)}},
        )
        result = score_boundary(misplaced, gold)
        assert result.placement == 0.0
        assert ("entity", "LineItem") in result.misplaced


# A two-context task's ``spec.json`` grouping, in the shape of
# ``TaskSpec.contexts``. ``score_boundary`` scores context only against a declared
# grouping. A test that expects a layout score passes this grouping.
DECLARED_CONTEXTS = (("order", ("Order",)), ("payment", ("Payment",)))


class TestContext:
    def test_matching_contexts_across_packages_score_one(self) -> None:
        gold = boundary_ir(
            package="sales",
            clusters={
                "Order": {"context": "order"},
                "Payment": {"context": "payment"},
            },
        )
        produced = boundary_ir(
            package="app",
            clusters={
                "Order": {"context": "order"},
                "Payment": {"context": "payment"},
            },
        )
        result = score_boundary(
            produced, gold, contexts=DECLARED_CONTEXTS, package="app"
        )
        assert result.context == 1.0
        assert result.context_expected == 2
        assert set(result.contexts_matched) == {"Order", "Payment"}

    def test_an_aggregate_in_the_wrong_context_scores_low(self) -> None:
        gold = boundary_ir(
            package="sales",
            clusters={
                "Order": {"context": "order"},
                "Payment": {"context": "payment"},
            },
        )
        produced = boundary_ir(
            package="app",
            clusters={
                "Order": {"context": "payment"},
                "Payment": {"context": "payment"},
            },
        )
        result = score_boundary(
            produced, gold, contexts=DECLARED_CONTEXTS, package="app"
        )
        assert result.context == pytest.approx(1 / 2)
        assert result.contexts_mismatched == ("Order",)
        assert result.contexts_matched == ("Payment",)

    def test_a_domain_named_other_than_its_package_still_splits_contexts(
        self,
    ) -> None:
        gold = boundary_ir(
            package="sales",
            clusters={
                "Order": {"context": "order"},
                "Payment": {"context": "payment"},
            },
        )
        produced = boundary_ir(
            package="ecommerce",
            domain_name="ordering",
            clusters={
                "Order": {"context": "order"},
                "Payment": {"context": "payment"},
            },
        )
        assert _context_map(produced, "ecommerce") == {
            "Order": {"order"},
            "Payment": {"payment"},
        }
        result = score_boundary(
            produced, gold, contexts=DECLARED_CONTEXTS, package="ecommerce"
        )
        assert result.context == 1.0
        assert set(result.contexts_matched) == {"Order", "Payment"}

    def test_a_wrong_decomposition_still_scores_low_under_a_renamed_domain(
        self,
    ) -> None:
        gold = boundary_ir(
            package="sales",
            clusters={
                "Order": {"context": "order"},
                "Payment": {"context": "payment"},
            },
        )
        produced = boundary_ir(
            package="ecommerce",
            domain_name="ordering",
            clusters={
                "Order": {"context": "shop"},
                "Payment": {"context": "shop"},
            },
        )
        result = score_boundary(
            produced, gold, contexts=DECLARED_CONTEXTS, package="ecommerce"
        )
        assert result.context == 0.0
        assert set(result.contexts_mismatched) == {"Order", "Payment"}

    def test_aggregates_under_different_top_level_packages_keep_their_segments(
        self,
    ) -> None:
        """A root ``domain.py`` project has no import package."""
        ir = {
            "domain": {"normalized_name": "shop", "name": "shop"},
            "elements": {},
            "clusters": {
                "order.aggregate.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "order.aggregate.Order",
                        "module": "order.aggregate",
                    }
                },
                "payment.aggregate.Payment": {
                    "aggregate": {
                        "name": "Payment",
                        "fqn": "payment.aggregate.Payment",
                        "module": "payment.aggregate",
                    }
                },
            },
        }
        assert _context_map(ir, "") == {"Order": {"order"}, "Payment": {"payment"}}

    def test_a_single_segment_module_is_its_own_context(self) -> None:
        ir = {
            "domain": {"normalized_name": "shop", "name": "shop"},
            "elements": {},
            "clusters": {
                "domain.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "domain.Order",
                        "module": "domain",
                    }
                },
            },
        }
        assert _context_map(ir, "") == {"Order": {"domain"}}

    def test_a_lone_top_level_context_is_not_read_as_the_package(self) -> None:
        """The package comes from the project's layout, and this project has none.

        The domain is also named ``order``, a case that a tiebreaker on the domain
        name would get wrong.
        """
        ir = {
            "domain": {"normalized_name": "order", "name": "Order"},
            "elements": {},
            "clusters": {
                "order.aggregate.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "order.aggregate.Order",
                        "module": "order.aggregate",
                    }
                },
            },
        }
        assert _context_map(ir, "") == {"Order": {"order"}}

    def test_two_aggregates_in_one_top_level_context_keep_that_context(self) -> None:
        """Context scores zero if ``_context_map`` reads both as ``aggregate``."""
        gold = boundary_ir(
            package="sales",
            clusters={
                "Order": {"context": "order"},
                "Payment": {"context": "payment"},
            },
        )
        produced = {
            "domain": {"normalized_name": "order_and_payment"},
            "elements": {},
            "clusters": {
                "order.aggregate.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "order.aggregate.Order",
                        "module": "order.aggregate",
                    }
                },
                "order.aggregate.Payment": {
                    "aggregate": {
                        "name": "Payment",
                        "fqn": "order.aggregate.Payment",
                        "module": "order.aggregate",
                    }
                },
            },
        }
        assert _context_map(produced, "") == {"Order": {"order"}, "Payment": {"order"}}
        result = score_boundary(produced, gold, contexts=DECLARED_CONTEXTS)
        assert result.context == pytest.approx(1 / 2)
        assert result.contexts_matched == ("Order",)
        assert result.contexts_mismatched == ("Payment",)

    def test_a_two_segment_module_under_the_package_keeps_its_context(self) -> None:
        """Two-segment modules look like a package-less ``<context>/<kind>.py`` layout.

        ``_context_map`` strips the discovered package ``ecommerce``. The remaining
        first segment is the context.
        """
        ir = {
            "domain": {"normalized_name": "ordering", "name": "Ordering"},
            "elements": {},
            "clusters": {
                "ecommerce.order.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "ecommerce.order.Order",
                        "module": "ecommerce.order",
                    }
                },
                "ecommerce.payment.Payment": {
                    "aggregate": {
                        "name": "Payment",
                        "fqn": "ecommerce.payment.Payment",
                        "module": "ecommerce.payment",
                    }
                },
            },
        }
        assert _context_map(ir, "ecommerce") == {
            "Order": {"order"},
            "Payment": {"payment"},
        }
        gold = boundary_ir(
            package="sales",
            clusters={
                "Order": {"context": "order"},
                "Payment": {"context": "payment"},
            },
        )
        result = score_boundary(
            ir, gold, contexts=DECLARED_CONTEXTS, package="ecommerce"
        )
        assert result.context == 1.0
        assert set(result.contexts_matched) == {"Order", "Payment"}

    def test_a_single_context_task_is_not_penalized(self) -> None:
        gold = boundary_ir(package="gold", clusters={"Order": {"context": "order"}})
        produced = boundary_ir(package="app", clusters={"Order": {"context": "order"}})
        result = score_boundary(produced, gold, package="app")
        assert result.context == 1.0
        assert result.context_expected == 1

    def test_a_single_context_task_does_not_score_the_module_layout(self) -> None:
        """The committed ``place_order`` replay has this shape."""
        gold = {
            "domain": {"normalized_name": "place_order"},
            "elements": {"AGGREGATE": ["place_order.order.aggregate.Order"]},
            "clusters": {
                "place_order.order.aggregate.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "place_order.order.aggregate.Order",
                        "module": "place_order.order.aggregate",
                    }
                },
            },
        }
        produced = {
            "domain": {"normalized_name": "Store"},
            "elements": {"AGGREGATE": ["domain.Order"]},
            "clusters": {
                "domain.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "domain.Order",
                        "module": "domain",
                    }
                },
            },
        }
        result = score_boundary(produced, gold)
        assert result.context == 1.0
        assert result.contexts_matched == ("Order",)
        assert result.context_expected == 1

    def test_a_flat_spec_task_does_not_score_the_module_layout(self) -> None:
        """The ``order_and_customer`` shape, where the spec declares no contexts.

        ``protean add aggregate`` always writes each aggregate to its own slice module.
        """
        gold = boundary_ir(
            package="order_and_customer",
            clusters={
                "Order": {"context": "order"},
                "Customer": {"context": "customer"},
            },
        )
        produced = boundary_ir(
            package="app",
            clusters={
                "Order": {"context": "shop"},
                "Customer": {"context": "shop"},
            },
        )
        result = score_boundary(produced, gold, package="app")
        assert result.context == 1.0
        assert set(result.contexts_matched) == {"Order", "Customer"}
        assert result.context_expected == 2

    def test_the_same_layout_scores_zero_when_the_spec_declares_contexts(
        self,
    ) -> None:
        gold = boundary_ir(
            package="order_and_customer",
            clusters={
                "Order": {"context": "order"},
                "Customer": {"context": "customer"},
            },
        )
        produced = boundary_ir(
            package="app",
            clusters={
                "Order": {"context": "shop"},
                "Customer": {"context": "shop"},
            },
        )
        result = score_boundary(
            produced,
            gold,
            contexts=(("order", ("Order",)), ("customer", ("Customer",))),
            package="app",
        )
        assert result.context == 0.0
        assert set(result.contexts_mismatched) == {"Order", "Customer"}

    def test_a_produced_aggregate_name_in_two_contexts_matches_on_either(
        self,
    ) -> None:
        gold = boundary_ir(
            package="gold",
            clusters={
                "Order": {"context": "order"},
                "Payment": {"context": "payment"},
            },
        )
        produced = {
            "domain": {"normalized_name": "app"},
            "elements": {
                "AGGREGATE": [
                    "app.billing.aggregate.Order",
                    "app.order.aggregate.Order",
                    "app.payment.aggregate.Payment",
                ]
            },
            "clusters": {
                "app.billing.aggregate.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "app.billing.aggregate.Order",
                        "module": "app.billing.aggregate",
                    }
                },
                "app.order.aggregate.Order": {
                    "aggregate": {
                        "name": "Order",
                        "fqn": "app.order.aggregate.Order",
                        "module": "app.order.aggregate",
                    }
                },
                "app.payment.aggregate.Payment": {
                    "aggregate": {
                        "name": "Payment",
                        "fqn": "app.payment.aggregate.Payment",
                        "module": "app.payment.aggregate",
                    }
                },
            },
        }
        assert _context_map(produced, "app")["Order"] == {"billing", "order"}
        result = score_boundary(
            produced, gold, contexts=DECLARED_CONTEXTS, package="app"
        )
        assert result.context == 1.0
        assert set(result.contexts_matched) == {"Order", "Payment"}


class TestBoundaryDegenerateInputs:
    def test_empty_produced_scores_zero_without_raising(self) -> None:
        result = score_boundary({}, BOUNDARY_GOLD)
        assert result.placement == 0.0
        assert result.context == 0.0
        assert result.placement_expected == 0
        assert result.context_expected == 0

    def test_empty_gold_does_not_divide_by_zero(self) -> None:
        result = score_boundary(BOUNDARY_GOLD, {})
        assert result.placement == 0.0
        assert result.context == 0.0

    def test_a_cluster_aggregate_with_no_name_contributes_no_placement(self) -> None:
        gold = {
            "domain": {"normalized_name": "gold"},
            "elements": {},
            "clusters": {
                "a": {
                    "aggregate": {"fields": {}},
                    "commands": {"a.commands.X": {"name": "X"}},
                },
            },
        }
        produced = boundary_ir(package="p", clusters={"Order": {"commands": ("X",)}})
        result = score_boundary(produced, gold)
        assert result.placement == 0.0
        assert result.placement_expected == 0


class TestBoundaryAmbiguousGold:
    def test_a_command_name_repeated_across_aggregates_is_rejected(self) -> None:
        gold = boundary_ir(
            package="gold",
            clusters={
                "Order": {"commands": ("Create",)},
                "Payment": {"commands": ("Create",)},
            },
        )
        with pytest.raises(AmbiguousGoldError, match="Create"):
            score_boundary(boundary_ir(package="p", clusters={"Order": {}}), gold)

    def test_an_entity_name_repeated_across_aggregates_is_rejected(self) -> None:
        gold = boundary_ir(
            package="gold",
            clusters={
                "Order": {"entities": ("LineItem",)},
                "Payment": {"entities": ("LineItem",)},
            },
        )
        with pytest.raises(AmbiguousGoldError, match="entity/LineItem"):
            score_boundary(boundary_ir(package="p", clusters={"Order": {}}), gold)

    def test_two_entity_fqns_of_one_name_under_one_aggregate_are_rejected(
        self,
    ) -> None:
        gold = boundary_ir(package="gold", clusters={"Order": {"entities": ("Line",)}})
        add_duplicate_entity(gold, aggregate="Order", name="Line", module="legacy")
        with pytest.raises(AmbiguousGoldError, match="entity/Line"):
            score_boundary(boundary_ir(package="p", clusters={"Order": {}}), gold)

    def test_a_produced_duplicate_entity_name_is_scored_not_rejected(self) -> None:
        gold = boundary_ir(package="gold", clusters={"Order": {"entities": ("Line",)}})
        produced = boundary_ir(package="p", clusters={"Order": {"entities": ("Line",)}})
        add_duplicate_entity(produced, aggregate="Order", name="Line", module="legacy")
        result = score_boundary(produced, gold)
        assert result.placement == 1.0
        assert result.placed == (("entity", "Line"),)
