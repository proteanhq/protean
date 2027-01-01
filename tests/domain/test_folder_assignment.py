"""A domain claims its folder at ``init()`` and registers the classes in it.

Each test copies a package tree from ``tests/support/folder_trees`` into
``tmp_path`` and builds its domains on the copy.
"""

import gc
import importlib
import importlib.util
import logging
import os
import shutil
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from protean import (
    Aggregate,
    ApplicationService,
    Command,
    DomainService,
    Entity,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Query,
    Subscriber,
    ValueObject,
)
from protean.domain import Domain
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import auto
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import folders
from protean.utils.consume_idempotency import dispatch_to_subscriber
from protean.utils.eventing import Message
from protean.utils.mixins import handle
from tests.support.folder_trees import links

pytestmark = pytest.mark.no_test_domain

TREES = Path(__file__).resolve().parents[1] / "support" / "folder_trees"


@pytest.fixture(autouse=True)
def no_other_claims() -> Iterator[None]:
    """Hide the claims of domains that other test modules hold open.

    A docs test module can initialize a domain at import, and its claim lasts
    the whole session on that worker.
    """
    before = dict(folders._claims)
    folders._claims.clear()
    yield
    folders._claims.clear()
    folders._claims.update(before)


class Trees:
    """Copies trees into ``tmp_path`` and builds domains that the test closes."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path
        self.domains: list[Domain] = []

    def copy(self, name: str) -> Path:
        shutil.copytree(TREES / name, self.root, dirs_exist_ok=True)
        return self.root

    def domain(self, folder: str | Path, name: str) -> Domain:
        domain = Domain(name=name, root_path=str(self.root / folder))
        self.domains.append(domain)
        return domain

    def module(self, name: str) -> Any:
        return importlib.import_module(name)


@pytest.fixture
def trees(tmp_path: Path) -> Iterator[Trees]:
    sys.path.insert(0, str(tmp_path))
    trees = Trees(tmp_path)
    try:
        yield trees
    finally:
        for domain in trees.domains:
            domain.close()
        sys.path.remove(str(tmp_path))
        root = str(tmp_path.resolve())
        for name, module in list(sys.modules.items()):
            file = getattr(module, "__file__", None)
            if isinstance(file, str) and os.path.realpath(file).startswith(root):
                del sys.modules[name]
        links.domains.clear()
        links.classes.clear()
        links.imports.clear()


def _records(domain: Domain) -> set[type]:
    return {
        record.cls
        for records in domain.registry._elements.values()
        for record in records.values()
    }


def _message(exc: pytest.ExceptionInfo[Exception]) -> str:
    return exc.value.args[0]


class OtherOrder(Aggregate):
    name: str | None = None


class OtherBase(Aggregate):
    name: str | None = None


class Order(Aggregate):
    name: str | None = None


class OrderPlaced(Event, part_of=Order):
    order_id: str | None = None


class Placed(Event, part_of=Order):
    name: str | None = None


class Invoice(Aggregate):
    number: str | None = None


recorded_order_ids: list[str] = []


class Audit(Aggregate):
    name: str | None = None


class Recorder(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def record(self, event: Event) -> None:
        recorded_order_ids.append(event.order_id)


inbox_payloads: list[dict[str, Any]] = []


class Inbox(Subscriber, stream="inbox"):
    def __call__(self, payload: dict[str, Any]) -> None:
        inbox_payloads.append(payload)


class UnheldOrder(Aggregate):
    name: str | None = None


class Line(Entity):
    sku: str | None = None


class UnheldPlaced(Event):
    name: str | None = None


class Place(Command):
    name: str | None = None


class Find(Query):
    name: str | None = None


class Summary(Projection):
    summary_id: str = auto(identifier=True)


class Fulfilment(ProcessManager):
    order_id: str | None = None


class Pricing(DomainService):
    pass


class Checkout(ApplicationService):
    pass


class Account(Aggregate, event_sourced=True):
    name: str | None = None


class Price(ValueObject, part_of="Order"):
    amount: str | None = None


class Money(ValueObject):
    amount: str | None = None


class Named(Aggregate, abstract=True):
    name: str | None = None


class TestAssignment:
    def test_classes_at_every_depth_register_and_save(self, trees):
        trees.copy("depths")
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        order_cls = trees.module("fa_shop.orders.order").Order
        item_cls = trees.module("fa_shop.orders.items.item").Item
        added_cls = trees.module("fa_shop.orders.items.events.item_added").ItemAdded
        assert {order_cls, item_cls, added_cls} <= _records(shop)

        with shop.domain_context():
            order = order_cls(name="First", items=[item_cls(sku="A1")])
            shop.repository_for(order_cls).add(order)
            loaded = shop.repository_for(order_cls).get(order.id)

        assert [item.sku for item in loaded.items] == ["A1"]

    def test_a_class_statement_that_raised_leaves_no_element(self, trees):
        trees.copy("raised")
        shop = trees.domain("fa_shop", "Shop")
        # With collection off, the half-built class stays alive as it does
        # between two collections.
        gc.disable()
        try:
            shop.init()
        finally:
            gc.enable()

        views = trees.module("fa_shop.views")
        assert "Field `order` of `OrderView` names the aggregate `Order`" in views.error
        assert _records(shop) == {trees.module("fa_shop.order").Order}

    def test_a_class_no_module_name_binds_is_registered(self, trees):
        trees.copy("unbound")
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        customer = trees.module("fa_shop.built").built[0]
        assert customer.__name__ == "Customer"
        assert _records(shop) == {customer}

    def test_a_second_class_statement_of_a_name_replaces_the_first(self, trees, caplog):
        caplog.set_level(logging.WARNING, logger="protean.domain.registry")
        trees.copy("replaced")
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        assert _records(shop) == {trees.module("fa_shop.order").Order}
        assert any(
            "Replacing Element `fa_shop.order.Order`" in r.getMessage()
            for r in caplog.records
        )

    @pytest.mark.parametrize(
        "config", ["domain.toml", ".domain.toml", "pyproject.toml"]
    )
    def test_a_nested_config_file_starts_another_domain_s_folder(self, trees, config):
        trees.copy("nested")
        billing_dir = trees.root / "fa_shop" / "billing"
        (billing_dir / "domain.toml").rename(billing_dir / config)
        shop = trees.domain("fa_shop", "Shop")
        billing = trees.domain("fa_shop/billing", "Billing")

        shop.init()
        billing.init()

        # The billing traversal names modules from the billing folder.
        invoice_cls = sys.modules["billing.invoice"].Invoice
        order_cls = trees.module("fa_shop.orders").Order
        assert invoice_cls in _records(billing)
        assert invoice_cls not in _records(shop)
        assert order_cls in _records(shop)
        assert order_cls not in _records(billing)

    def test_init_without_traversal_claims_nothing(self, trees):
        trees.copy("nested")
        order_cls = trees.module("fa_shop.orders").Order
        shop = trees.domain("fa_shop", "Shop")

        shop.init(traverse=False)

        assert order_cls not in _records(shop)
        assert folders.claimed_folders() == []
        with shop.domain_context(), pytest.raises(IncorrectUsageError) as exc:
            order_cls(name="First")
        assert "is not registered in a domain" in _message(exc)

    def test_check_assigns_classes_and_init_after_it_does_not_raise(self, trees):
        trees.copy("nested")
        shop = trees.domain("fa_shop", "Shop")

        shop.check()
        order_cls = trees.module("fa_shop.orders").Order
        assert order_cls in _records(shop)

        shop.init()
        shop.init()
        assert order_cls in _records(shop)

    def test_a_class_whose_module_has_no_file_registers_before_init(self, trees):
        trees.copy("nested")
        shop = trees.domain("fa_shop", "Shop")
        # A class that ``exec()`` builds names a module with no file, as here.
        free_cls = type("Free", (Aggregate,), {"__module__": "fa_no_file"})
        other = trees.domain("elsewhere", "Other")
        other.register(free_cls)

        shop.init()

        assert free_cls in _records(other)
        assert free_cls not in _records(shop)

    def test_a_module_imported_under_another_name_runs_once(self, trees):
        trees.copy("dual")
        first = trees.module("fa_src.fa_shop.orders")
        shop = trees.domain("fa_src/fa_shop", "Shop")

        shop.init()

        assert list(links.imports.values()) == [1]
        orders = [r.cls for r in shop.registry.aggregates.values()]
        assert orders == [first.Order]
        # ``handlers.py`` imports ``.orders`` relative to the traversal's name.
        assert trees.module("fa_shop.handlers").handled == [first.Order]

    def test_a_class_with_the_framework_mark_stays_out(self, trees):
        trees.copy("marked")
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        marked_cls = trees.module("fa_shop.models").Marked
        assert marked_cls not in _records(shop)
        with shop.domain_context():
            assert marked_cls(name="Built").name == "Built"

    def test_a_traversal_that_initialises_another_domain_completes(self, trees):
        trees.copy("nested_init")
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        inner = links.domains["inner"]
        trees.domains.append(inner)
        assert trees.module("fa_shop.orders").Order in _records(shop)
        assert trees.module("fa_inner.invoice").Invoice in _records(inner)

    def test_a_nested_domain_leaves_a_class_in_a_claimed_folder_alone(self, trees):
        trees.copy("nested_claimed")
        shop = trees.domain("fa_shop", "Shop")

        try:
            shop.init()
        finally:
            trees.domains.append(links.domains["billing"])

        billing = links.domains["billing"]
        assert trees.module("fa_shop.orders").Order in _records(shop)
        assert trees.module("fa_shop.zcart").Cart in _records(shop)
        assert trees.module("fa_billing.invoice").Invoice in _records(billing)

    def test_a_nested_domain_leaves_a_class_in_a_symlinked_claimed_folder_alone(
        self, trees
    ):
        trees.copy("nested_claimed")
        (trees.root / "fa_shop").rename(trees.root / "fa_real_shop")
        (trees.root / "fa_shop").symlink_to(trees.root / "fa_real_shop")
        shop = trees.domain("fa_shop", "Shop")

        try:
            shop.init()
        finally:
            trees.domains.append(links.domains["billing"])

        assert trees.module("fa_shop.zcart").Cart in _records(shop)

    def test_a_nested_domain_raises_for_a_class_outside_every_claimed_folder(
        self, trees
    ):
        trees.copy("nested_unclaimed")
        shop = trees.domain("fa_shop", "Shop")

        try:
            with pytest.raises(ConfigurationError) as exc:
                shop.init()
        finally:
            trees.domains.append(links.domains["billing"])

        assert "Domain `Billing` imported `Loose` (fa_loose)" in _message(exc)

    @pytest.mark.parametrize("kind", ["config", "venv", "symlink"])
    def test_a_nested_domain_raises_for_a_class_the_folder_rules_put_outside(
        self, trees, kind
    ):
        trees.copy("nested_stray")
        folder = trees.root / "fa_shop" / "sub"
        if kind == "symlink":
            folder.symlink_to(trees.root / "fa_ext")
        else:
            (trees.root / "fa_ext").rename(folder)
            marker = "domain.toml" if kind == "config" else "pyvenv.cfg"
            (folder / marker).touch()
        shop = trees.domain("fa_shop", "Shop")

        try:
            with pytest.raises(ConfigurationError) as exc:
                shop.init()
        finally:
            trees.domains.append(links.domains["billing"])

        assert "Domain `Billing` imported `Stray` (fa_shop.sub.smod)" in _message(exc)


class TestClaims:
    def test_a_second_domain_on_a_claimed_folder_raises(self, trees):
        trees.copy("nested")
        shop = trees.domain("fa_shop", "Shop")
        shop.init()

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Copy").init()

        assert "domain `Shop` holds folder" in _message(exc)

    def test_a_folder_that_overlaps_a_claimed_folder_raises(self, trees):
        trees.copy("depths")
        trees.domain("fa_shop/orders", "Orders").init()

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Shop").init()

        assert "domain `Orders` holds folder" in _message(exc)

    def test_close_releases_the_folder(self, trees):
        trees.copy("nested")
        alpha = trees.domain("fa_shop", "Alpha")
        alpha.init()
        alpha.close()
        beta = trees.domain("fa_shop", "Beta")

        beta.init()

        assert [d for _, d in folders.claimed_folders()] == [beta]

    def test_init_after_close_claims_the_folder_again(self, trees):
        trees.copy("nested")
        alpha = trees.domain("fa_shop", "Alpha")
        alpha.init()
        alpha.close()
        alpha.init()

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Beta").init()

        assert "domain `Alpha` holds folder" in _message(exc)

    def test_a_class_another_live_domain_holds_raises(self, trees):
        trees.copy("nested")
        order_cls = trees.module("fa_shop.orders").Order
        other = trees.domain("elsewhere", "Other")
        other.register(order_cls)
        shop = trees.domain("fa_shop", "Shop")

        with pytest.raises(IncorrectUsageError) as exc:
            shop.init()

        assert "is registered in domain `Other`" in _message(exc)

    def test_a_class_a_closed_domain_holds_moves_to_the_folder(self, trees):
        trees.copy("nested")
        order_cls = trees.module("fa_shop.orders").Order
        other = trees.domain("elsewhere", "Other")
        other.register(order_cls)
        other.close()
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        assert order_cls in _records(shop)

    def test_a_root_that_is_no_directory_claims_nothing(self, trees, caplog):
        caplog.set_level(logging.WARNING, logger="protean.domain")
        trees.copy("nested")
        named = trees.domain("no_such_module", "Named")

        named.init()

        assert folders.claimed_folders() == []
        assert any("claims no folder" in r.getMessage() for r in caplog.records)
        trees.domain("fa_shop", "Shop").init()

    def test_a_failed_init_releases_the_folder_and_a_retry_raises(self, trees):
        trees.copy("importer")
        shop = trees.domain("fa_shop", "Shop")

        with pytest.raises(ConfigurationError):
            shop.init()
        assert folders.claimed_folders() == []

        with pytest.raises(ConfigurationError) as exc:
            shop.init()
        assert "AuditHandler" in str(exc.value)

    def test_a_retry_after_a_failed_import_checks_the_classes_imported_before_it(
        self, trees
    ):
        trees.copy("failed_import")
        shop = trees.domain("fa_shop", "Shop")

        with pytest.raises(RuntimeError):
            shop.init()

        with pytest.raises(ConfigurationError) as exc:
            shop.init()
        assert "AuditHandler" in str(exc.value)

    def test_an_init_stopped_by_system_exit_releases_the_folder(self, trees):
        trees.copy("skips")
        (trees.root / "fa_shop" / "exits.py").write_text("raise SystemExit(3)\n")
        shop = trees.domain("fa_shop", "Shop")

        with pytest.raises(SystemExit):
            shop.init()

        assert folders.claimed_folders() == []

    def test_a_config_file_added_after_a_claim_starts_a_new_folder(self, trees):
        trees.copy("nested")
        billing_dir = trees.root / "fa_shop" / "billing"
        (billing_dir / "domain.toml").unlink()
        (billing_dir / "invoice.py").unlink()
        trees.domain("fa_shop", "Shop").init()
        assert folders.domain_of_file(str(billing_dir / "__init__.py")) is not None

        (billing_dir / "domain.toml").touch()
        billing = trees.domain("fa_shop/billing", "Billing")
        billing.init()

        assert folders.domain_of_file(str(billing_dir / "__init__.py")) is billing


class TestConflicts:
    @pytest.fixture
    def other(self, trees):
        other = trees.domain("elsewhere", "Other")
        links.domains["other"] = other
        return other

    def test_a_domain_keyword_naming_another_domain_raises(self, trees, other):
        trees.copy("conflict")
        (trees.root / "fa_shop" / "placed.py").unlink()
        (trees.root / "fa_shop" / "special_order.py").unlink()

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Shop").init()

        assert _message(exc) == (
            "`Order` gets domain `Other` from its class statement and lies in "
            "the folder of domain `Shop`. An element belongs to one domain."
        )

    def test_a_module_imported_after_init_raises_the_same_conflict(self, trees, other):
        trees.copy("nested")
        trees.domain("fa_shop", "Shop").init()
        shutil.copy(
            TREES / "conflict/fa_shop/orders.py", trees.root / "fa_shop/late.py"
        )

        with pytest.raises(IncorrectUsageError) as exc:
            trees.module("fa_shop.late")

        assert "domain `Other`" in _message(exc)
        assert "domain `Shop`" in _message(exc)

    @pytest.mark.parametrize("held_by", ["keyword", "register"])
    def test_a_part_of_class_in_another_domain_raises(self, trees, other, held_by):
        if held_by == "keyword":

            class OtherOrderWithDomainKeyword(Aggregate, domain=other):
                name: str | None = None

            other_order = OtherOrderWithDomainKeyword
        else:
            other.register(OtherOrder)
            other_order = OtherOrder

        links.classes["OtherOrder"] = other_order
        trees.copy("conflict")
        (trees.root / "fa_shop" / "orders.py").unlink()
        (trees.root / "fa_shop" / "special_order.py").unlink()

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Shop").init()

        assert "`Placed`" in _message(exc)
        assert "domain `Other`" in _message(exc)
        assert "folder of domain `Shop`" in _message(exc)

    @pytest.mark.parametrize("abstract", [False, True])
    def test_a_parent_class_in_another_domain_raises(self, trees, other, abstract):
        class OtherBase(Aggregate, domain=other, abstract=abstract):
            name: str | None = None

        links.classes["OtherBase"] = OtherBase
        trees.copy("conflict")
        (trees.root / "fa_shop" / "orders.py").unlink()
        (trees.root / "fa_shop" / "placed.py").unlink()

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Shop").init()

        assert "`SpecialOrder` gets domain `Other`" in _message(exc)
        assert "folder of domain `Shop`" in _message(exc)

    def test_a_parent_class_another_domain_registered_raises(self, trees, other):
        other.register(OtherBase)
        links.classes["OtherBase"] = OtherBase
        trees.copy("conflict")
        (trees.root / "fa_shop" / "orders.py").unlink()
        (trees.root / "fa_shop" / "placed.py").unlink()

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Shop").init()

        assert _message(exc) == (
            "`SpecialOrder` gets domain `Other` from its base class `OtherBase` "
            "and lies in the folder of domain `Shop`. An element belongs to one "
            "domain."
        )

    def test_a_domain_keyword_imported_before_the_claim_raises_at_init(
        self, trees, other
    ):
        trees.copy("conflict")
        (trees.root / "fa_shop" / "placed.py").unlink()
        (trees.root / "fa_shop" / "special_order.py").unlink()
        trees.module("fa_shop.orders")

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Shop").init()

        assert _message(exc) == (
            "`Order` gets domain `Other` from its class statement and lies in "
            "the folder of domain `Shop`. An element belongs to one domain."
        )

    def test_a_parent_class_imported_before_the_claim_raises_at_init(
        self, trees, other
    ):
        other.register(OtherBase)
        links.classes["OtherBase"] = OtherBase
        trees.copy("conflict")
        (trees.root / "fa_shop" / "orders.py").unlink()
        (trees.root / "fa_shop" / "placed.py").unlink()
        trees.module("fa_shop.special_order")

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Shop").init()

        assert "`SpecialOrder` gets domain `Other` from its base class" in (
            _message(exc)
        )

    def test_a_domain_keyword_for_the_claiming_domain_registers(self, trees):
        trees.copy("conflict")
        shop = trees.domain("fa_shop", "Shop")
        links.domains["other"] = shop
        order_cls = trees.module("fa_shop.orders").Order
        (trees.root / "fa_shop" / "placed.py").unlink()
        (trees.root / "fa_shop" / "special_order.py").unlink()

        shop.init()

        assert order_cls in _records(shop)

    def test_a_class_statement_after_init_raises(self, trees):
        trees.copy("factory")
        make_aggregate = trees.module("fa_shop.factory").make_aggregate
        shop = trees.domain("fa_shop", "Shop")
        shop.init()

        with pytest.raises(IncorrectUsageError) as exc:
            make_aggregate()

        assert _message(exc) == (
            "`Late` is declared in the folder of domain `Shop`, which has "
            "already initialised. Declare element classes at module level, so "
            "`init()` assigns them."
        )

    def test_a_class_statement_before_init_registers(self, trees):
        trees.copy("factory")
        late_cls = trees.module("fa_shop.factory").make_aggregate()
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        assert late_cls in _records(shop)


class TestEndOfInitCheck:
    def test_a_handler_outside_every_folder_that_traversal_imports_raises(self, trees):
        trees.copy("importer")

        with pytest.raises(ConfigurationError) as exc:
            trees.domain("fa_shop", "Shop").init()

        assert "AuditHandler" in str(exc.value)
        assert "with `abstract=True`" in str(exc.value)

    def test_the_same_handler_imported_before_init_leaves_init_alone(self, trees):
        trees.copy("importer")
        handler_cls = trees.module("fa_outside.audit_handler").AuditHandler
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        assert handler_cls not in _records(shop)

    def test_a_class_in_a_skipped_folder_that_traversal_imports_is_left_alone(
        self, trees
    ):
        trees.copy("skipped_import")
        venv_dir = trees.root / "fa_shop" / "venv"
        venv_dir.mkdir()
        shutil.copy(TREES / "skips" / "plain_aggregate.py", venv_dir / "mod.py")
        (venv_dir / "pyvenv.cfg").touch()
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        assert trees.module("fa_shop.venv.mod").Stray not in _records(shop)
        assert trees.module("fa_shop.orders").Order in _records(shop)

    def test_a_class_the_traversal_imports_through_a_symlinked_folder_is_left_alone(
        self, trees
    ):
        trees.copy("skipped_import")
        target = trees.root / "fa_target"
        target.mkdir()
        shutil.copy(TREES / "skips" / "plain_aggregate.py", target / "mod.py")
        (trees.root / "fa_shop" / "venv").symlink_to(target)
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        assert trees.module("fa_shop.venv.mod").Stray not in _records(shop)
        assert trees.module("fa_shop.orders").Order in _records(shop)


class TestSkippedFolders:
    def _plant(self, folder: Path, source: str) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy(TREES / "skips" / source, folder / "mod.py")

    def test_traversal_imports_no_module_in_a_skipped_folder(self, trees):
        trees.copy("skips")
        shop_dir = trees.root / "fa_shop"
        self._plant(shop_dir / "__pycache__", "raises.py")
        self._plant(shop_dir / ".hidden", "raises.py")
        self._plant(shop_dir / "venv", "raises.py")
        (shop_dir / "venv" / "pyvenv.cfg").touch()
        self._plant(trees.root / "fa_target", "raises.py")
        (shop_dir / "linked").symlink_to(trees.root / "fa_target")
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        assert trees.module("fa_shop.orders").Order in _records(shop)

    @pytest.mark.parametrize("marker", ["alembic.ini", "script.py.mako"])
    def test_traversal_imports_no_module_in_a_migrations_folder(self, trees, marker):
        trees.copy("skips")
        shop_dir = trees.root / "fa_shop"
        self._plant(shop_dir / "migrations" / "versions", "raises.py")
        (shop_dir / "migrations" / marker).touch()
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        assert trees.module("fa_shop.orders").Order in _records(shop)

    def test_traversal_imports_a_migrations_folder_with_no_alembic_file(self, trees):
        trees.copy("skips")
        self._plant(trees.root / "fa_shop" / "migrations" / "versions", "raises.py")
        shop = trees.domain("fa_shop", "Shop")

        with pytest.raises(
            RuntimeError, match="A module in a skipped folder was imported"
        ):
            shop.init()

    def test_a_class_in_a_skipped_folder_imported_after_init_stays_out(self, trees):
        trees.copy("skips")
        shop_dir = trees.root / "fa_shop"
        shop = trees.domain("fa_shop", "Shop")
        shop.init()
        self._plant(shop_dir / ".venv" / "lib" / "pkg", "plain_aggregate.py")
        self._plant(shop_dir / ".hidden", "plain_aggregate.py")

        strays = [
            _import_file("fa_venv_mod", shop_dir / ".venv/lib/pkg/mod.py").Stray,
            _import_file("fa_hidden_mod", shop_dir / ".hidden/mod.py").Stray,
        ]

        assert not set(strays) & _records(shop)

    def test_a_class_in_a_symlinked_folder_imported_after_init_stays_out(self, trees):
        trees.copy("skips")
        shop = trees.domain("fa_shop", "Shop")
        shop.init()
        self._plant(trees.root / "fa_shop" / "real", "plain_aggregate.py")
        linked = trees.root / "fa_shop" / "linked"
        linked.symlink_to(trees.root / "fa_shop" / "real")

        stray_cls = _import_file("fa_linked_mod", linked / "mod.py").Stray

        assert folders.domain_of_file(str(linked / "mod.py")) is None
        assert stray_cls not in _records(shop)


def _import_file(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class TestLateRegistration:
    @pytest.fixture
    def domain(self, trees):
        domain = trees.domain("elsewhere", "Late")
        domain.config["event_processing"] = "sync"

        domain.register(Order)
        domain.register(OrderPlaced)
        domain.init(traverse=False)
        return domain

    def _late_classes(self, domain: Domain) -> tuple[type, type, list[str]]:
        recorded_order_ids.clear()
        domain.register(Audit)
        domain.register(Recorder)
        return Audit, Recorder, recorded_order_ids

    def test_a_class_registered_after_init_raises_on_build(self, domain):
        audit_cls, _, _ = self._late_classes(domain)

        with domain.domain_context(), pytest.raises(IncorrectUsageError) as exc:
            audit_cls(name="Late")

        assert _message(exc) == (
            "`Audit` was registered in domain `Late` after its `init()`. Call "
            "`init()` on domain `Late` again before you use `Audit`."
        )
        assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED

    def test_a_handler_registered_after_init_raises_on_dispatch(self, domain):
        _, recorder_cls, seen = self._late_classes(domain)
        placed_cls = next(iter(domain.registry.events.values())).cls

        with domain.domain_context():
            event = placed_cls(order_id="o1")
            with pytest.raises(IncorrectUsageError) as exc:
                recorder_cls._handle(event)

        assert "`Recorder` was registered in domain `Late`" in _message(exc)
        assert seen == []

    def test_a_subscriber_registered_after_init_raises_on_dispatch(self, domain):
        inbox_payloads.clear()
        domain.register(Inbox)

        with domain.domain_context(), pytest.raises(IncorrectUsageError) as exc:
            dispatch_to_subscriber(Inbox, {"data": {}})

        assert "`Inbox` was registered in domain `Late`" in _message(exc)
        assert inbox_payloads == []

    def test_a_second_init_wires_the_late_classes(self, domain):
        audit_cls, _, seen = self._late_classes(domain)
        order_cls = next(iter(domain.registry.aggregates.values())).cls
        placed_cls = next(iter(domain.registry.events.values())).cls

        domain.init(traverse=False)

        with domain.domain_context():
            domain.repository_for(audit_cls).add(audit_cls(id="a1", name="Late"))
            assert domain.repository_for(audit_cls).get("a1").name == "Late"

            order = order_cls(id="o1", name="First")
            order.raise_(placed_cls(order_id="o1"))
            domain.repository_for(order_cls).add(order)

        assert seen == ["o1"]

    def test_a_late_class_of_a_closed_domain_builds_in_its_new_domain(
        self, domain, trees
    ):
        audit_cls, _, _ = self._late_classes(domain)
        domain.close()
        billing = trees.domain("elsewhere_too", "Billing")

        billing.register(audit_cls)
        billing.init(traverse=False)

        with billing.domain_context():
            assert audit_cls(name="Moved").name == "Moved"

    def test_late_registration_gives_the_same_domain(self, trees):
        early = trees.domain("elsewhere", "Same")
        early.register(Order)
        early.register(Invoice)
        early.init(traverse=False)
        early_ir = early.to_ir()
        early.close()

        late = trees.domain("elsewhere", "Same")
        late.register(Order)
        late.init(traverse=False)
        late.register(Invoice)
        late.init(traverse=False)
        late_ir = late.to_ir()

        for ir in (early_ir, late_ir):
            ir.pop("checksum")
            ir.pop("generated_at")
        assert late_ir == early_ir
        assert {
            kind: {name: r.cls for name, r in records.items()}
            for kind, records in late.registry._elements.items()
        } == {
            kind: {name: r.cls for name, r in records.items()}
            for kind, records in early.registry._elements.items()
        }


class TestBuildingAnUnheldClass:
    @staticmethod
    def _unheld_classes() -> list[tuple[type, dict[str, Any]]]:
        return [
            (UnheldOrder, {"name": "A"}),
            (Line, {"sku": "A1"}),
            (UnheldPlaced, {"name": "A"}),
            (Place, {"name": "A"}),
            (Find, {"name": "A"}),
            (Summary, {"summary_id": "s1"}),
            (Fulfilment, {}),
        ]

    def test_each_kind_raises_and_names_no_claimed_folder(self, trees):
        classes = self._unheld_classes()
        assert classes

        for cls, values in classes:
            context = trees.domain("elsewhere", "Context").domain_context()
            with context, pytest.raises(IncorrectUsageError) as exc:
                cls(**values)
            assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED
            assert _message(exc) == (
                f"`{cls.__name__}` is not registered in a domain. No domain "
                f"has claimed a folder. Declare `{cls.__name__}` in a domain's "
                f"folder, or register it with `domain.register({cls.__name__})`."
            )

    def test_each_service_kind_raises(self, trees):
        for cls in (Pricing, Checkout):
            context = trees.domain("elsewhere", "Context").domain_context()
            with context, pytest.raises(IncorrectUsageError) as exc:
                cls()
            assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED
            assert f"`{cls.__name__}` is not registered" in _message(exc)

    @pytest.mark.parametrize("route", ["_create_new", "from_events"])
    def test_an_event_sourced_aggregate_raises_on_replay(self, route):
        builds = {
            "_create_new": Account._create_new,
            "from_events": lambda: Account.from_events([object()]),
        }
        with pytest.raises(IncorrectUsageError) as exc:
            builds[route]()

        assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED

    def test_model_construct_raises_for_a_projection_and_a_process_manager(self):
        classes = self._unheld_classes()[5:]
        assert [cls.__name__ for cls, _ in classes] == ["Summary", "Fulfilment"]

        for cls, values in classes:
            with pytest.raises(IncorrectUsageError) as exc:
                cls.model_construct(**values)
            assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED

    def test_a_value_object_with_part_of_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:
            Price(amount="5")

        assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED

    def test_the_message_lists_each_claimed_folder(self, trees):
        trees.copy("nested")
        shop = trees.domain("fa_shop", "Shop")
        shop.init()
        order_cls, values = self._unheld_classes()[0]

        with shop.domain_context(), pytest.raises(IncorrectUsageError) as exc:
            order_cls(**values)

        root = (trees.root / "fa_shop").resolve()
        assert f"Domain folders: `{root}` (domain `Shop`)" in _message(exc)
        assert "register(" in _message(exc)

    def test_a_shared_value_object_builds_with_no_domain(self):
        assert Money(amount="5").amount == "5"

    def test_an_abstract_aggregate_keeps_its_error(self):
        with pytest.raises(NotSupportedError):
            Named(name="A")

    def test_an_event_built_before_its_domain_s_init_keeps_its_error(self, trees):
        shop = trees.domain("elsewhere", "Shop")
        shop.register(Order)
        shop.register(Placed)

        with pytest.raises(ConfigurationError) as exc:
            Placed(name="A")

        assert exc.value.args[0] == "`Placed` should be registered with a domain"


class TestExternalEvents:
    TYPE = "Other.OrderShipped.v1"

    def test_a_mapped_copy_stays_out_of_the_registry(self, trees):
        trees.copy("external")
        copy_cls = trees.module("fa_shop.copies").OrderShipped
        shop = trees.domain("fa_shop", "Shop")
        shop.register_external_event(copy_cls, self.TYPE)

        shop.init()

        assert copy_cls not in {r.cls for r in shop.registry.events.values()}
        assert shop._events_and_commands[self.TYPE] is copy_cls
        message = Message.deserialize(
            {
                "data": {"order_id": "o1"},
                "metadata": {
                    "domain": {"fqn": self.TYPE, "kind": "EVENT", "version": 1}
                },
                "id": "m1",
                "type": self.TYPE,
                "stream": "other::order-o1",
            },
            validate=False,
        )
        with shop.domain_context():
            assert isinstance(message.to_domain_object(), copy_cls)

    def test_a_copy_mapped_by_a_closed_domain_raises_on_build(self, trees):
        trees.copy("external")
        copy_cls = trees.module("fa_shop.copies").OrderShipped
        other = trees.domain("elsewhere", "Other")
        other.register_external_event(copy_cls, self.TYPE)
        other.close()

        with pytest.raises(IncorrectUsageError) as exc:
            copy_cls(order_id="o1")

        assert exc.value.code == DiagnosticCode.USAGE_ELEMENT_NOT_REGISTERED

    def test_a_copy_builds_while_one_domain_that_mapped_it_is_open(self, trees):
        trees.copy("external")
        copy_cls = trees.module("fa_shop.copies").OrderShipped
        first = trees.domain("elsewhere", "First")
        second = trees.domain("elsewhere_too", "Second")
        first.register_external_event(copy_cls, self.TYPE)
        second.register_external_event(copy_cls, self.TYPE)
        second.register_external_event(copy_cls, self.TYPE)
        second.close()

        assert copy_cls(order_id="o1").order_id == "o1"

    def test_an_unmapped_copy_raises_at_init(self, trees):
        trees.copy("external")

        with pytest.raises(IncorrectUsageError) as exc:
            trees.domain("fa_shop", "Shop").init()

        assert "`part_of`" in _message(exc)
        assert "`domain.register_external_event()`" in _message(exc)

    def test_a_mapped_class_with_part_of_registers(self, trees):
        trees.copy("external_owned")
        copy_cls = trees.module("fa_shop.copies").OrderShipped
        shop = trees.domain("fa_shop", "Shop")
        shop.register_external_event(copy_cls, "Shop.OrderShipped.v1")

        shop.init()

        assert copy_cls in {r.cls for r in shop.registry.events.values()}

    def test_a_mapped_class_with_part_of_and_another_string_raises_at_init(self, trees):
        trees.copy("external_owned")
        copy_cls = trees.module("fa_shop.copies").OrderShipped
        shop = trees.domain("fa_shop", "Shop")
        shop.register_external_event(copy_cls, self.TYPE)

        with pytest.raises(IncorrectUsageError) as exc:
            shop.init()

        assert _message(exc) == (
            "Domain `Shop` gives `OrderShipped` the type string "
            "`Other.OrderShipped.v1`, so it cannot also give it "
            "`Shop.OrderShipped.v1`. A domain gives a class one type string."
        )
        assert copy_cls.__type__ == self.TYPE


class TestSharedClasses:
    def test_a_value_object_and_an_abstract_base_serve_two_domains(self, trees):
        trees.copy("shared")
        shop = trees.domain("fa_shop", "Shop")
        billing = trees.domain("fa_billing", "Billing")

        shop.init()
        billing.init()

        money_cls = trees.module("fa_money").Money
        order_cls = trees.module("fa_shop.orders").Order
        invoice_cls = trees.module("fa_billing.invoices").Invoice
        assert money_cls in _records(shop)
        assert money_cls in _records(billing)
        assert order_cls in _records(shop) and invoice_cls in _records(billing)

        with shop.domain_context():
            shop.repository_for(order_cls).add(
                order_cls(id="o1", name="A", price=money_cls(amount=5.0))
            )
            assert shop.repository_for(order_cls).get("o1").price.amount == 5.0
        with billing.domain_context():
            billing.repository_for(invoice_cls).add(
                invoice_cls(id="i1", name="B", total=money_cls(amount=7.0))
            )
            assert billing.repository_for(invoice_cls).get("i1").total.amount == 7.0

    def test_a_string_target_never_reaches_a_value_object_outside(self, trees):
        trees.copy("shared")

        with pytest.raises(ConfigurationError) as exc:
            trees.domain("fa_strings", "Strings").init()

        assert "Order.price" in str(exc.value)
        assert "Money" in str(exc.value)

    def test_a_value_object_in_another_domain_s_folder_is_not_shared(self, trees):
        trees.copy("shared_owned")
        shop = trees.domain("fa_shop", "Shop")
        billing = trees.domain("fa_billing", "Billing")
        shop.init()

        billing.init()

        money_cls = trees.module("fa_shop.money").Money
        assert money_cls in _records(shop)
        assert money_cls not in _records(billing)

    def test_a_value_object_in_a_folder_claimed_later_moves_to_its_domain(self, trees):
        trees.copy("shared_owned")
        shop = trees.domain("fa_shop", "Shop")
        billing = trees.domain("fa_billing", "Billing")
        billing.init()

        shop.init()

        money_cls = trees.module("fa_shop.money").Money
        assert money_cls in _records(shop)

    def test_a_late_shared_value_object_builds_in_another_domain(self, trees):
        trees.copy("shared")
        shop = trees.domain("fa_shop", "Shop")
        billing = trees.domain("fa_billing", "Billing")
        shop.init()
        billing.init()
        # A class that ``exec()`` builds names a module with no file, as here.
        tag_cls = type(
            "Tag",
            (ValueObject,),
            {
                "__module__": "fa_no_file",
                "__annotations__": {"label": str | None},
                "label": None,
            },
        )

        shop.register(tag_cls)

        with billing.domain_context():
            assert tag_cls(label="Gift").label == "Gift"


class TestGenerics:
    def test_a_generic_query_at_module_level_registers_once(self, trees):
        trees.copy("generics")
        shop = trees.domain("fa_shop", "Shop")

        shop.init()

        get_order = trees.module("fa_shop.queries").GetOrder
        assert [r.cls for r in shop.registry.queries.values()] == [get_order]

    def test_a_generic_built_in_a_function_after_init_stays_out(self, trees):
        trees.copy("generics")
        shop = trees.domain("fa_shop", "Shop")
        shop.init()
        paged_summaries: Callable[[], type] = trees.module(
            "fa_shop.queries"
        ).paged_summaries

        built = paged_summaries()

        assert built.__module__ == "fa_shop.queries"
        assert built not in _records(shop)
