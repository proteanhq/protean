from __future__ import annotations

import re
from pathlib import Path

import pytest

from protean import Aggregate, Domain, DomainService, dx, invariant
from protean.exceptions import ValidationError
from protean.fields import Integer

pytestmark = pytest.mark.no_test_domain

REPO_ROOT = Path(__file__).resolve().parents[2]
PACK_ROOT = Path(str(dx.pack_files()))

if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the page scan reads it by path",
        allow_module_level=True,
    )


def _domain_with_service():
    domain = Domain(name="DomainServiceClaims")
    calls: list[str] = []

    class Order(Aggregate):
        total = Integer(default=0)

    domain.register(Order)

    class Inventory(Aggregate):
        quantity = Integer(default=0)

    domain.register(Inventory)

    class Fulfillment(DomainService, part_of=[Order, Inventory]):
        # Protean attaches the invariants at registration. __init__ needs no
        # super().__init__() call.
        def __init__(self, order, inventory):
            self.order = order
            self.inventory = inventory

        @invariant.pre
        def in_stock(self):
            calls.append("in_stock")
            if self.inventory.quantity < 1:
                raise ValidationError({"_service": ["Out of stock"]})

        def confirm(self):
            return self.helper()

        def reserve_all(self):
            self.inventory.quantity = 0
            return self.helper()

        def helper(self):
            return "confirmed"

        def _private_helper(self):
            return "private"

    domain.register(Fulfillment)

    domain.init(traverse=False)
    return domain, Order, Inventory, Fulfillment, calls


def test_pre_invariant_runs_without_super_init():
    domain, Order, Inventory, Fulfillment, _ = _domain_with_service()

    with domain.domain_context():
        with pytest.raises(ValidationError) as exc_info:
            Fulfillment(Order(), Inventory(quantity=0)).confirm()

    assert exc_info.value.messages == {"_service": ["Out of stock"]}


def test_public_helper_runs_the_invariants_again_without_failing():
    domain, Order, Inventory, Fulfillment, calls = _domain_with_service()

    with domain.domain_context():
        result = Fulfillment(Order(), Inventory(quantity=5)).confirm()

    assert result == "confirmed"
    # The invariant runs once around confirm() and once around the helper.
    assert calls == ["in_stock", "in_stock"]


def test_public_helper_checks_the_state_the_outer_method_reached():
    domain, Order, Inventory, Fulfillment, calls = _domain_with_service()

    with domain.domain_context():
        with pytest.raises(ValidationError) as exc_info:
            Fulfillment(Order(), Inventory(quantity=5)).reserve_all()

    assert exc_info.value.messages == {"_service": ["Out of stock"]}
    # The invariant passes around reserve_all() and fails around the helper,
    # which runs after the change.
    assert calls == ["in_stock", "in_stock"]


def _domain_with_post_invariant(helper_name: str):
    domain = Domain(name="DomainServicePostInvariant")
    calls: list[int] = []

    class Order(Aggregate):
        total = Integer(default=0)

    domain.register(Order)

    class Inventory(Aggregate):
        quantity = Integer(default=0)

    domain.register(Inventory)

    class Pricing:
        def __init__(self, order, inventory):
            self.order = order
            self.inventory = inventory

        @invariant.post
        def total_within_stock(self):
            calls.append(self.order.total)
            if self.order.total > self.inventory.quantity:
                raise ValidationError({"_service": ["Total exceeds stock"]})

        def reprice(self):
            # The total passes through a state that breaks the invariant and
            # then ends valid.
            self.order.total = 20
            getattr(self, helper_name)()
            self.order.total = 5

    def helper(self):
        return None

    setattr(Pricing, helper_name, helper)
    Pricing = domain.domain_service(part_of=[Order, Inventory])(Pricing)
    domain.init(traverse=False)
    return domain, Order, Inventory, Pricing, calls


def test_post_invariant_runs_around_a_public_helper_on_the_state_reached():
    domain, Order, Inventory, Pricing, calls = _domain_with_post_invariant("helper")

    with domain.domain_context():
        order = Order(total=0)
        with pytest.raises(ValidationError) as exc_info:
            Pricing(order, Inventory(quantity=10)).reprice()

    assert exc_info.value.messages == {"_service": ["Total exceeds stock"]}
    # The post invariant ran once, around the helper, while the total was 20.
    assert calls == [20]
    assert order.total == 20


def test_post_invariant_skips_an_underscore_helper():
    domain, Order, Inventory, Pricing, calls = _domain_with_post_invariant("_helper")

    with domain.domain_context():
        order = Order(total=0)
        Pricing(order, Inventory(quantity=10)).reprice()

    # The post invariant runs only around reprice() itself, on the final total.
    assert calls == [5]
    assert order.total == 5


def test_class_method_does_not_run_the_service_invariants():
    domain = Domain(name="DomainServiceClassMethod")
    calls: list[str] = []

    class Order(Aggregate):
        total = Integer(default=0)

    domain.register(Order)

    class Inventory(Aggregate):
        quantity = Integer(default=0)

    domain.register(Inventory)

    class Pricing(DomainService, part_of=[Order, Inventory]):
        @invariant.pre
        def always_fails(self):
            calls.append("always_fails")
            raise ValidationError({"_service": ["Blocked"]})

        @classmethod
        def reprice(cls, order, inventory):
            order.total = inventory.quantity
            return order

    domain.register(Pricing)

    domain.init(traverse=False)

    with domain.domain_context():
        order = Pricing.reprice(Order(total=0), Inventory(quantity=7))

    assert order.total == 7
    assert calls == []


def _class_method_service():
    domain = Domain(name="DomainServiceClassMethodWrapped")
    calls: list[str] = []

    class Order(Aggregate):
        total = Integer(default=0)

        @invariant.pre
        def order_pre(self):
            calls.append("order_pre")

    domain.register(Order)

    class Inventory(Aggregate):
        quantity = Integer(default=0)

    domain.register(Inventory)

    class Pricing(DomainService, part_of=[Order, Inventory]):
        # The method only reads, because setting a field on the order would
        # also run the order's pre invariants.
        @classmethod
        def quote(cls, order, inventory):
            return order.total + inventory.quantity

    domain.register(Pricing)

    domain.init(traverse=False)
    return domain, Order, Inventory, Pricing, calls


def test_class_method_runs_the_first_arguments_invariants():
    domain, Order, Inventory, Pricing, calls = _class_method_service()

    with domain.domain_context():
        order = Order(total=2)
        calls.clear()
        quote = Pricing.quote(order, Inventory(quantity=7))

    assert quote == 9
    assert calls == ["order_pre"]


def test_class_method_with_a_list_first_raises_attribute_error():
    domain, Order, Inventory, Pricing, _ = _class_method_service()

    with domain.domain_context():
        with pytest.raises(AttributeError, match="_invariants"):
            Pricing.quote([Order()], Inventory(quantity=7))


def test_class_method_called_on_an_instance_raises_type_error():
    domain, Order, Inventory, Pricing, _ = _class_method_service()

    with domain.domain_context():
        with pytest.raises(TypeError):
            Pricing().quote(Order(), Inventory(quantity=7))


def test_underscore_helper_is_not_wrapped():
    domain, Order, Inventory, Fulfillment, calls = _domain_with_service()

    with domain.domain_context():
        result = Fulfillment(Order(), Inventory(quantity=0))._private_helper()

    assert result == "private"
    assert calls == []


def test_invariant_calling_a_public_helper_stops_at_the_recursion_limit():
    domain = Domain(name="DomainServiceRecursion")

    class Order(Aggregate):
        total = Integer(default=0)

    domain.register(Order)

    class Inventory(Aggregate):
        quantity = Integer(default=0)

    domain.register(Inventory)

    class Fulfillment(DomainService, part_of=[Order, Inventory]):
        def __init__(self, order, inventory):
            self.order = order
            self.inventory = inventory

        @invariant.pre
        def in_stock(self):
            if self.stock() < 1:
                raise ValidationError({"_service": ["Out of stock"]})

        def stock(self):
            return self.inventory.quantity

    domain.register(Fulfillment)

    domain.init(traverse=False)

    with domain.domain_context():
        with pytest.raises(RecursionError):
            Fulfillment(Order(), Inventory(quantity=5)).stock()


def test_no_page_claims_a_recursion_error():
    # Only an invariant that calls a public helper recurses.
    # The scan includes example sources, because a reader reads a docstring as
    # part of the page.
    pages = [
        page
        for root in (PACK_ROOT, REPO_ROOT / "docs", REPO_ROOT / "docs_src")
        for pattern in ("*.md", "*.py")
        for page in sorted(root.rglob(pattern))
    ]
    assert pages, "found no pages to scan"

    # Other pages name RecursionError for unrelated reasons (a source file too
    # deep to parse), so only a paragraph that also talks about domain
    # services, helpers or invariants counts.
    topic = re.compile(r"domain[ -]service|helper|invariant", re.IGNORECASE)
    offenders = [
        str(page.relative_to(REPO_ROOT))
        for page in pages
        for paragraph in re.split(r"\n\s*\n", page.read_text(encoding="utf-8"))
        if "RecursionError" in paragraph and topic.search(paragraph)
    ]

    assert offenders == []


# These pages state the helper rule ruled for this skill. A public helper runs
# the invariants again on the state reached so far. A helper takes a ``_``
# prefix.
HELPER_RULE_PAGES = [
    "domain-service/SKILL.md",
    "domain-service/references/instance-methods.md",
    "domain-service/references/invariants.md",
]


@pytest.mark.parametrize("site", HELPER_RULE_PAGES)
def test_the_page_states_the_helper_rule_as_it_works(site):
    page = PACK_ROOT / dx.SKILLS_DIR / site
    # Join wrapped lines and drop bold markers so a phrase matches as read.
    text = " ".join(page.read_text(encoding="utf-8").replace("**", "").split())

    assert (
        "runs every invariant again" in text
        or "runs the pre and post invariants again" in text
    )
    assert "has reached so far" in text
    assert "raises `ValidationError`" in text
    assert "not wrapped" in text
    for false_claim in ("does not run the invariants again", "is safe to call"):
        assert false_claim not in text
