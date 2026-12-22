"""``init()`` when a domain's module files are loaded a second time in one process."""

import importlib
import os
import runpy
import shutil
import subprocess
import sys
import warnings
from collections.abc import Iterator
from importlib.util import spec_from_file_location
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from protean import Aggregate, DatabaseModel
from protean.domain import Domain
from protean.exceptions import IncorrectUsageError
from protean.fields import String
from protean.utils import folders
from tests.domain.test_folder_assignment import (  # noqa: F401
    TREES,
    Trees,
    _import_file,
    _message,
    _records,
    no_other_claims,
    trees,
)

pytestmark = pytest.mark.no_test_domain

VARIANTS = TREES / "reloaded" / "variants"
LEFT_OUT = "left out classes from an earlier load"


class Shop:
    """The ``fa_shop`` package in a temporary folder, and its modules."""

    def __init__(self, trees: Trees) -> None:  # noqa: F811
        self.trees = trees
        self.folder = trees.copy("reloaded") / "fa_shop"
        # ``init()`` warns only while the old classes exist.
        self._earlier_loads: list[dict[str, object]] = []

    def write(self, name: str, variant: str) -> None:
        shutil.copyfile(VARIANTS / f"{variant}.py", self.folder / f"{name}.py")
        self._forget_bytecode()

    def delete(self, name: str) -> None:
        (self.folder / f"{name}.py").unlink()
        self._forget_bytecode()

    def _forget_bytecode(self) -> None:
        # A rewrite of the same size within one second would load old bytecode.
        shutil.rmtree(self.folder / "__pycache__", ignore_errors=True)

    def cls(self, module: str, name: str) -> type:
        return getattr(importlib.import_module(f"fa_shop.{module}"), name)

    def load(self) -> Domain:
        domain = self.trees.module("fa_shop.domain").domain
        self.trees.domains.append(domain)
        return domain

    def new_domain(self) -> Domain:
        return self.trees.domain("fa_shop", "Shop")

    def first_load(self) -> Domain:
        domain = self.load()
        domain.init()
        domain.close()
        return domain

    def forget(self) -> None:
        for name in [n for n in sys.modules if n.split(".")[0] == "fa_shop"]:
            self._earlier_loads.append(dict(vars(sys.modules.pop(name))))

    def reload(self, *names: str) -> None:
        for name in names:
            module = sys.modules[f"fa_shop.{name}"]
            self._earlier_loads.append(dict(vars(module)))
            importlib.reload(module)

    def load_again(self, how: str, *names: str) -> Domain:
        if how == "forget":
            self.forget()
        else:
            self.reload(*names)
        return self.load()


@pytest.fixture
def shop(trees: Trees) -> Iterator[Shop]:  # noqa: F811
    return Shop(trees)


def _names(domain: Domain) -> set[str]:
    return {cls.__name__ for cls in _records(domain)}


class TestEveryModuleLoadedAgain:
    @pytest.mark.parametrize("how", ["forget", "reload"])
    def test_only_the_classes_of_the_second_load_register(self, shop, how):
        shop.write("model", "model")
        shop.first_load()
        old = {shop.cls("product", "Product"), shop.cls("model", "ProductModel")}

        domain = shop.load_again(how, "domain", "product", "model")
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        registered = _records(domain)
        assert shop.cls("product", "Product") in registered
        assert shop.cls("model", "ProductModel") in registered
        assert not registered & old

    @pytest.mark.parametrize("how", ["forget", "reload"])
    def test_a_deleted_aggregate_and_a_renamed_handler_stay_out(self, shop, how):
        shop.write("product", "product_and_gone")
        shop.write("handler", "old_handler")
        first = shop.first_load()
        assert {"Gone", "OldHandler"} <= _names(first)
        shop.write("product", "../fa_shop/product")
        shop.write("handler", "new_handler")

        domain = shop.load_again(how, "domain", "product", "handler")
        with pytest.warns(
            RuntimeWarning, match="The latest load has no `Gone`, `OldHandler`"
        ):
            domain.init()

        names = _names(domain)
        assert "NewHandler" in names
        assert not {"Gone", "OldHandler"} & names
        with domain.domain_context():
            command = shop.cls("product", "AddProduct")(name="Lamp")
            assert domain.process(command, asynchronous=False) == "Lamp"

    def test_one_warning_names_each_module_and_points_at_the_caller(self, shop):
        shop.write("model", "model")
        first = shop.first_load()
        domain = shop.load_again("forget")

        with pytest.warns(RuntimeWarning, match=LEFT_OUT) as caught:
            domain.init()

        assert first is not domain
        ours = [w for w in caught if LEFT_OUT in str(w.message)]
        assert len(ours) == 1
        assert "`fa_shop.model`, `fa_shop.product`" in str(ours[0].message)
        assert "The latest load has no" not in str(ours[0].message)
        assert ours[0].filename == __file__

    def test_a_file_loaded_again_through_a_link_replaces_its_classes(self, shop):
        shop.first_load()
        link = shop.trees.root / "link"
        link.symlink_to(shop.folder, target_is_directory=True)
        sys.modules["fa_shop"].__path__ = [str(link)]

        domain = shop.load_again("reload", "domain", "product")
        with pytest.warns(RuntimeWarning, match=LEFT_OUT) as caught:
            domain.init()

        assert "link" in sys.modules["fa_shop.product"].__file__
        assert "The latest load has no" not in str(caught[0].message)
        assert shop.cls("product", "Product") in _records(domain)

    def test_a_file_loaded_again_under_another_name_counts(self, shop):
        shop.first_load()
        old = shop.cls("product", "Product")
        shop.forget()
        domain = shop.new_domain()
        module = _import_file("fa_other_name", shop.folder / "product.py")

        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        assert module.Product in _records(domain)
        assert old not in _records(domain)

    def test_one_file_with_the_domain_and_its_classes(self, trees):  # noqa: F811
        (trees.root / "fa_single").mkdir()
        shutil.copyfile(VARIANTS / "single.py", trees.root / "fa_single" / "single.py")
        module = trees.module("fa_single.single")
        trees.domains.append(module.domain)
        module.domain.init()
        module.domain.close()
        old = module.Order

        importlib.reload(module)
        trees.domains.append(module.domain)
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            module.domain.init()

        assert {module.Order, module.OrderModel} <= _records(module.domain)
        assert old not in _records(module.domain)

    def test_the_classes_of_a_file_run_by_path_twice(self, shop):
        shop.write("domain", "single")
        first = runpy.run_path(str(shop.folder / "domain.py"))
        shop.trees.domains.append(first["domain"])
        first["domain"].init()
        first["domain"].close()

        second = runpy.run_path(str(shop.folder / "domain.py"))
        domain = second["domain"]
        shop.trees.domains.append(domain)
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        registered = _records(domain)
        assert {second["Order"], second["OrderModel"]} <= registered
        assert not {first["Order"], first["OrderModel"]} & registered

    def test_a_file_run_by_path_again_without_its_classes(self, shop):
        shop.write("domain", "single")
        first = runpy.run_path(str(shop.folder / "domain.py"))
        shop.trees.domains.append(first["domain"])
        first["domain"].init()
        first["domain"].close()
        shop.write("domain", "../fa_shop/domain")

        domain = runpy.run_path(str(shop.folder / "domain.py"))["domain"]
        shop.trees.domains.append(domain)
        with pytest.warns(
            RuntimeWarning, match="The latest load has no `Order`, `OrderModel`"
        ):
            domain.init()

        assert not {first["Order"], first["OrderModel"]} & _records(domain)

    def test_the_classes_of_a_deleted_file_stay_out(self, shop):
        shop.write("customer", "customer")
        first = shop.first_load()
        assert "Customer" in _names(first)
        shop.delete("customer")

        domain = shop.load_again("forget")
        with pytest.warns(RuntimeWarning, match="The latest load has no `Customer`"):
            domain.init()

        assert "Customer" not in _names(domain)
        assert "Product" in _names(domain)

    def test_the_warning_names_the_classes_that_a_failed_reload_lost(self, shop):
        first = shop.first_load()
        assert "Product" in _names(first)
        shop.write("product", "broken")
        shop.reload("domain")
        with pytest.raises(RuntimeError, match="half-written"):
            shop.reload("product")

        with pytest.warns(RuntimeWarning, match="has no .*`Product`"):
            shop.load().init()


class TestModulesLoadedOnce:
    @pytest.fixture(autouse=True)
    def no_warning(self) -> Iterator[None]:
        with warnings.catch_warnings():
            warnings.filterwarnings("error", message=f".*{LEFT_OUT}")
            yield

    def test_a_new_domain_on_the_folder_takes_the_classes(self, shop):
        first = shop.first_load()
        second = shop.new_domain()

        second.init()

        product = shop.cls("product", "Product")
        assert product in _records(first)
        assert product in _records(second)

    def test_a_module_that_replaces_itself_in_sys_modules_keeps_its_classes(self, shop):
        shop.write("product", "wrapped")
        domain = shop.load()

        domain.init()

        assert shop.cls("product", "Product") in _records(domain)

    def test_init_leaves_a_domain_file_run_by_path_alone(self, shop):
        shop.write("domain", "single")
        namespace = runpy.run_path(str(shop.folder / "domain.py"))
        domain = namespace["domain"]
        shop.trees.domains.append(domain)

        domain.init()

        orders = {cls for cls in _records(domain) if cls.__name__ == "Order"}
        assert orders == {namespace["Order"]}

    def test_the_script_of_a_spawned_process_keeps_its_classes(self, shop):
        shop.write("spawned", "spawned")

        result = subprocess.run(
            [sys.executable, str(shop.folder / "spawned.py"), "spawn"],
            capture_output=True,
            text=True,
            timeout=120,
            env={**os.environ, "PROTEAN_NO_AUTO_LOGGING": "1"},
            check=False,
        )

        assert result.returncode == 0, result.stderr
        assert "built Lamp" in result.stdout
        assert LEFT_OUT not in result.stderr


def test_a_module_put_back_in_sys_modules_keeps_its_classes(shop):
    shop.first_load()
    saved = {n: m for n, m in sys.modules.items() if n.split(".")[0] == "fa_shop"}
    shop.forget()
    temporary = shop.cls("product", "Product")
    sys.modules.update(saved)
    domain = shop.new_domain()

    with pytest.warns(RuntimeWarning, match=LEFT_OUT):
        domain.init()

    assert saved["fa_shop.product"].Product in _records(domain)
    assert temporary not in _records(domain)


class ModuleLookalike:
    """An object like the ones ``cffi`` enters in ``sys.modules``."""

    __slots__ = ()
    __class__ = ModuleType


def test_an_object_in_sys_modules_that_is_no_module(shop, monkeypatch):
    lookalike = ModuleLookalike()
    assert isinstance(lookalike, ModuleType)
    monkeypatch.setitem(sys.modules, "fa_lookalike", lookalike)

    domain = shop.load()
    domain.init()

    assert "Product" in _names(domain)


def test_a_class_with_no_module_file_is_from_no_earlier_load():
    made = type("Made", (), {"__module__": "fa_no_such_module"})

    assert folders.from_earlier_loads([int, made]) == set()


# Each file in ``variants/referrers``, and the class of ``product`` it refers to.
REFERRERS = {
    "base_class": "Product",
    "plain_base_class": "Priced",
    "class_keyword": "Product",
    "list_keyword": "Product",
    "handled_message": "AddProduct",
    "applied_event": "ProductAdded",
    "child_entity": "Part",
    "annotated_value_object": "Money",
    "list_of_value_objects": "Money",
    "value_object_field": "Money",
}


class TestSomeModulesLoadedAgain:
    @pytest.mark.parametrize("variant", REFERRERS)
    def test_a_class_that_refers_to_an_old_class_raises(self, shop, variant):
        shop.write("referrer", f"referrers/{variant}")
        shop.load()
        shop.trees.module("fa_shop.referrer")
        shop.reload("domain", "product")

        with pytest.raises(IncorrectUsageError) as exc:
            shop.load().init()

        assert _message(exc) == (
            f"`Referrer` refers to `{REFERRERS[variant]}` from an earlier load of "
            f"`fa_shop.product`. Reload `fa_shop.referrer` too, or restart the "
            f"process."
        )

    def test_reloading_the_named_module_clears_the_error(self, shop):
        shop.write("referrer", "referrers/class_keyword")
        shop.load()
        shop.trees.module("fa_shop.referrer")
        shop.reload("domain", "product")
        domain = shop.load()
        with pytest.raises(IncorrectUsageError):
            domain.init()

        shop.reload("referrer")
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        assert "Referrer" in _names(domain)

    def test_an_earlier_load_kept_under_another_name_raises_nothing(
        self, shop, monkeypatch
    ):
        shop.first_load()
        kept = sys.modules["fa_shop.product"]

        domain = shop.load_again("forget")
        product = shop.cls("product", "Product")
        monkeypatch.setitem(sys.modules, "fa_shop.product_copy", kept)
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        registered = _records(domain)
        assert product in registered
        assert kept.Product not in registered

    @pytest.mark.parametrize("variant", ["service", "functions"])
    def test_a_module_that_uses_an_old_class_in_a_function_body_raises(
        self, shop, variant
    ):
        shop.write("service", variant)
        shop.first_load()
        shop.reload("domain", "product")

        with pytest.raises(IncorrectUsageError) as exc:
            shop.load().init()

        assert _message(exc).startswith(
            "Module `fa_shop.service` refers to `Product` from an earlier load"
        )

    def test_the_name_of_a_removed_import_raises_nothing(self, shop):
        shop.write("service", "service")
        shop.first_load()
        old = shop.cls("product", "Product")
        shop.write("service", "service_without_import")

        domain = shop.load_again("reload", "domain", "product", "service")
        assert shop.cls("service", "Product") is old
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        assert "AddService" in _names(domain)

    def test_a_module_that_refers_to_no_old_class_registers(self, shop):
        shop.write("customer", "customer")
        shop.first_load()
        customer = shop.cls("customer", "Customer")

        domain = shop.load_again("reload", "domain", "product")
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        assert customer in _records(domain)

    @pytest.mark.parametrize(
        ("variant", "deleted_from"),
        [
            ("product_and_gone", "../fa_shop/product"),
            ("bound_product_and_gone", "bound_product"),
            ("decorated_product_and_gone", "decorated_product"),
        ],
    )
    def test_a_domain_whose_own_module_was_not_reloaded_raises(
        self, shop, variant, deleted_from
    ):
        shop.write("product", variant)
        domain = shop.first_load()
        shop.write("product", deleted_from)
        shop.reload("product")

        with pytest.raises(IncorrectUsageError) as exc:
            domain.init()

        assert "Domain `Shop` holds `" in _message(exc)
        assert "Reload the module that creates the domain too" in _message(exc)

    @pytest.mark.parametrize("variant", ["bound_handler", "decorated_handler"])
    def test_a_module_that_holds_the_old_domain_raises(self, shop, variant):
        shop.write("handler", variant)
        shop.first_load()
        shop.reload("domain", "product")

        with pytest.raises(IncorrectUsageError) as exc:
            shop.load().init()

        assert _message(exc) == (
            "Module `fa_shop.handler` refers to domain `Shop` from an earlier load "
            "of its module. Reload `fa_shop.handler` too, or restart the process."
        )

    def test_a_module_that_holds_an_old_domain_of_a_subclass_raises(self, shop):
        shop.write("domain", "subclassed_domain")
        shop.write("handler", "bound_handler")
        shop.first_load()
        shop.reload("domain", "product")

        with pytest.raises(IncorrectUsageError) as exc:
            shop.load().init()

        assert "Module `fa_shop.handler` refers to domain `Shop`" in _message(exc)

    def test_a_module_of_functions_imported_through_a_link_raises(self, shop):
        shop.first_load()
        link = shop.trees.root / "link"
        link.symlink_to(shop.folder, target_is_directory=True)
        sys.modules["fa_shop"].__path__ = [str(link)]
        shop.write("helpers", "functions")
        importlib.import_module("fa_shop.helpers")
        sys.modules["fa_shop"].__path__ = [str(shop.folder)]
        shop.reload("domain", "product")

        with pytest.raises(IncorrectUsageError) as exc:
            shop.load().init()

        assert "link" in sys.modules["fa_shop.helpers"].__file__
        assert "Module `fa_shop.helpers` refers to `Product`" in _message(exc)

    def test_the_removed_import_of_a_module_of_functions_raises_nothing(self, shop):
        shop.write("helpers", "functions")
        shop.first_load()
        shop.write("helpers", "functions_without_import")

        domain = shop.load_again("reload", "domain", "product", "helpers")
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        assert hasattr(sys.modules["fa_shop.helpers"], "Product")
        assert shop.cls("product", "Product") in _records(domain)

    def test_the_name_of_a_removed_import_raises_nothing_at_a_second_init(self, shop):
        shop.write("helpers", "functions")
        shop.first_load()
        shop.write("helpers", "functions_without_import")
        domain = shop.load_again("reload", "domain", "product", "helpers")
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()
        domain.close()

        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        assert shop.cls("product", "Product") in _records(domain)

    @pytest.mark.parametrize("variant", ["service", "functions"])
    def test_a_module_left_out_of_a_later_reload_raises(self, shop, variant):
        shop.write("service", variant)
        shop.first_load()
        domain = shop.load_again("reload", "domain", "product", "service")
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()
        domain.close()

        domain = shop.load_again("reload", "domain", "product")
        with pytest.raises(IncorrectUsageError) as exc:
            domain.init()

        assert "Module `fa_shop.service` refers to `Product`" in _message(exc)

    def test_a_closed_domain_from_the_same_factory_raises_nothing(
        self, shop, monkeypatch
    ):
        shop.write("helpers", "functions_without_import")
        shop.first_load()
        other = shop.trees.domain("elsewhere", "Other")
        other.close()
        monkeypatch.setattr(
            sys.modules["fa_shop.helpers"], "other", other, raising=False
        )
        shop.reload("product")

        domain = shop.new_domain()
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        assert shop.cls("product", "Product") in _records(domain)

    def test_a_module_reloaded_before_the_one_it_imports_raises(self, shop):
        shop.write("model", "model")
        shop.first_load()
        shop.reload("domain", "model", "product")

        with pytest.raises(IncorrectUsageError) as exc:
            shop.load().init()

        assert "`ProductModel` refers to `Product` from an earlier load" in _message(
            exc
        )

    def test_a_full_reload_of_classes_that_name_the_domain_registers_them(self, shop):
        shop.write("product", "bound_product_and_gone")
        shop.first_load()
        shop.write("product", "bound_product")

        domain = shop.load_again("reload", "domain", "product")
        domain.init()

        assert shop.cls("product", "Product") in _records(domain)
        assert "Gone" not in _names(domain)


class Item(Aggregate):
    name = String()


class ItemModel(DatabaseModel, part_of=Item):
    pass


class OtherItemModel(DatabaseModel, part_of=Item):
    pass


def test_two_live_models_for_one_aggregate_still_raise():
    domain = Domain(name="Shop")
    try:
        domain.register(Item)
        domain.register(ItemModel)
        with pytest.raises(IncorrectUsageError, match="is already registered"):
            domain.register(OtherItemModel)
    finally:
        domain.close()


def _run_as_ipython(module: ModuleType, path: Path, monkeypatch) -> dict[str, Any]:
    """Run *path* as ``%run`` does, which clears and reuses one module for a file."""
    vars(module).clear()
    vars(module).update(__name__="__main__", __file__=str(path))
    with monkeypatch.context() as patch:
        patch.setitem(sys.modules, "__main__", module)
        exec(compile(path.read_text(encoding="utf-8"), path, "exec"), vars(module))
    return dict(vars(module))


def test_a_file_run_twice_in_one_cleared_module(shop, monkeypatch):
    shop.write("domain", "single")
    module = ModuleType("__main__")
    first = _run_as_ipython(module, shop.folder / "domain.py", monkeypatch)
    shop.trees.domains.append(first["domain"])
    first["domain"].init()
    first["domain"].close()

    second = _run_as_ipython(module, shop.folder / "domain.py", monkeypatch)
    domain = second["domain"]
    shop.trees.domains.append(domain)
    with pytest.warns(RuntimeWarning, match=LEFT_OUT):
        domain.init()

    registered = _records(domain)
    assert {second["Order"], second["OrderModel"]} <= registered
    assert not {first["Order"], first["OrderModel"]} & registered


def test_a_module_that_holds_the_module_of_an_old_class_raises(shop):
    shop.write("helpers", "functions_by_module")
    shop.first_load()
    product = sys.modules.pop("fa_shop.product")
    importlib.import_module("fa_shop.product")
    assert sys.modules["fa_shop.helpers"].product is product
    shop.reload("domain")

    with pytest.raises(IncorrectUsageError) as exc:
        shop.load().init()

    assert _message(exc) == (
        "Module `fa_shop.helpers` refers to module `fa_shop.product` from an earlier "
        "load. Reload `fa_shop.helpers` too, or restart the process."
    )

    shop.reload("helpers")
    with pytest.warns(RuntimeWarning, match=LEFT_OUT):
        shop.load().init()


def test_a_module_that_holds_the_old_module_of_the_domain_file_raises(shop):
    shop.write("helpers", "functions_by_domain_module")
    shop.first_load()
    old_domain_file = sys.modules.pop("fa_shop.domain")
    importlib.import_module("fa_shop.domain")
    assert sys.modules["fa_shop.helpers"].domain is old_domain_file

    with pytest.raises(IncorrectUsageError) as exc:
        shop.load().init()

    assert _message(exc) == (
        "Module `fa_shop.helpers` refers to module `fa_shop.domain` from an earlier "
        "load. Reload `fa_shop.helpers` too, or restart the process."
    )

    shop.reload("helpers")
    domain = shop.load()
    domain.init()
    assert sys.modules["fa_shop.helpers"].current() is domain


def test_a_module_that_holds_the_current_module_of_the_domain_file_raises_nothing(
    shop,
):
    shop.first_load()
    shop.reload("domain")
    shop.write("helpers", "functions_by_domain_module")
    importlib.import_module("fa_shop.helpers")

    domain = shop.load()
    domain.init()

    assert sys.modules["fa_shop.helpers"].current() is domain
    assert shop.cls("product", "Product") in _records(domain)


def test_a_module_that_holds_the_old_module_of_a_file_that_reexports_the_domain(
    shop,
):
    shop.write("core", "domain_reexport")
    shop.write("helpers", "functions_by_reexport_module")
    first = shop.first_load()
    sys.modules.pop("fa_shop.domain")
    old_core = sys.modules.pop("fa_shop.core")
    importlib.import_module("fa_shop.core")
    assert sys.modules["fa_shop.helpers"].core is old_core

    with pytest.raises(IncorrectUsageError) as exc:
        shop.load().init()

    assert sys.modules["fa_shop.helpers"].current() is first
    assert _message(exc) == (
        "Module `fa_shop.helpers` refers to module `fa_shop.core` from an earlier "
        "load. Reload `fa_shop.helpers` too, or restart the process."
    )


def test_a_module_that_holds_the_old_package_of_the_domain_file_raises(shop):
    shop.write("helpers", "functions_by_package")
    first = shop.first_load()
    old_package = sys.modules.pop("fa_shop")
    sys.modules.pop("fa_shop.domain")
    importlib.import_module("fa_shop.domain")
    assert sys.modules["fa_shop.helpers"].fa_shop is old_package

    with pytest.raises(IncorrectUsageError) as exc:
        shop.load().init()

    assert sys.modules["fa_shop.helpers"].current() is first
    assert _message(exc) == (
        "Module `fa_shop.helpers` refers to module `fa_shop` from an earlier "
        "load. Reload `fa_shop.helpers` too, or restart the process."
    )


def test_old_modules_that_hold_each_other_and_nothing_old_raise_nothing(shop):
    shop.write("linked_first", "linked_first")
    shop.write("linked_second", "linked_second")
    shop.write("helpers", "functions_by_linked_module")
    shop.first_load()
    package = sys.modules["fa_shop"]
    old_first = sys.modules.pop("fa_shop.linked_first")
    old_second = sys.modules.pop("fa_shop.linked_second")
    del package.linked_first, package.linked_second
    importlib.import_module("fa_shop.linked_first")
    sys.modules.pop("fa_shop.domain")
    importlib.import_module("fa_shop.domain")
    assert old_first.other() is old_second
    assert old_second.other() is old_first
    assert sys.modules["fa_shop.helpers"].first() is old_first

    domain = shop.load()
    domain.init()

    assert shop.cls("product", "Product") in _records(domain)


def test_an_old_module_that_holds_the_current_domain_raises_nothing(shop, monkeypatch):
    shop.write("helpers", "functions_by_domain_module")
    shop.first_load()
    old_domain_file = sys.modules.pop("fa_shop.domain")
    importlib.import_module("fa_shop.domain")
    domain = shop.load()
    monkeypatch.setattr(old_domain_file, "domain", domain)

    domain.init()

    assert sys.modules["fa_shop.helpers"].current() is domain


def test_an_old_module_that_holds_an_earlier_domain_that_is_open_raises_nothing(
    shop,
):
    shop.write("helpers", "functions_by_domain_module")
    importlib.import_module("fa_shop.helpers")
    first = sys.modules["fa_shop.domain"].domain
    shop.trees.domains.append(first)
    sys.modules.pop("fa_shop.domain")
    importlib.import_module("fa_shop.domain")

    domain = shop.load()
    domain.init()

    assert not first._closed
    assert sys.modules["fa_shop.helpers"].current() is first


def test_an_old_module_under_another_name_that_holds_an_old_module_raises_nothing(
    shop, monkeypatch
):
    shop.write("helpers", "functions_by_domain_module")
    shop.first_load()
    old_domain_file = sys.modules.pop("fa_shop.domain")
    importlib.import_module("fa_shop.domain")
    old_helpers = sys.modules.pop("fa_shop.helpers")
    monkeypatch.setitem(sys.modules, "fa_alias", old_helpers)
    importlib.import_module("fa_shop.helpers")
    assert old_helpers.domain is old_domain_file

    domain = shop.load()
    domain.init()

    assert sys.modules["fa_shop.helpers"].current() is domain


def test_a_module_that_holds_an_object_like_a_module_raises_nothing(shop, monkeypatch):
    shop.write("helpers", "functions_by_domain_module")
    shop.first_load()
    sys.modules.pop("fa_shop.domain")
    importlib.import_module("fa_shop.domain")
    shop.reload("helpers")
    monkeypatch.setattr(
        sys.modules["fa_shop.helpers"], "lib", ModuleLookalike(), raising=False
    )

    domain = shop.load()
    domain.init()

    assert sys.modules["fa_shop.helpers"].current() is domain


def test_a_module_reloaded_before_the_domain_file_keeps_the_old_domain(shop):
    # The guide states this limit: ``init()`` cannot tell the module of the
    # domain file that the reload bound from a name the file no longer binds.
    shop.write("helpers", "functions_by_domain_module")
    first = shop.first_load()
    shop.reload("helpers")
    sys.modules.pop("fa_shop.domain")
    importlib.import_module("fa_shop.domain")

    shop.load().init()

    assert sys.modules["fa_shop.helpers"].current() is first


def test_the_file_of_a_module_resolves_links_in_its_name_and_folder(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "mod.py").touch()
    (real / "link.py").symlink_to(real / "mod.py")
    (tmp_path / "linked").symlink_to(real, target_is_directory=True)
    module = ModuleType("fa_linked")

    for file in ("real/link.py", "linked/mod.py", "linked/link.py"):
        module.__file__ = str(tmp_path / file)
        assert folders.real_module_file(module) == (real / "mod.py").resolve()


def test_a_reload_after_a_link_gets_a_new_target_resolves_the_file_again(tmp_path):
    for name in ("old", "new"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "mod.py").touch()
    link = tmp_path / "current"
    link.symlink_to(tmp_path / "old", target_is_directory=True)
    file = str(link / "mod.py")
    module = ModuleType("fa_current")
    module.__file__ = file
    module.__spec__ = spec_from_file_location("fa_current", file)
    assert folders.real_module_file(module) == (tmp_path / "old/mod.py").resolve()
    assert folders.real_file(file) == (tmp_path / "old/mod.py").resolve()

    link.unlink()
    link.symlink_to(tmp_path / "new", target_is_directory=True)
    # ``importlib.reload()`` gives the module a new spec.
    module.__spec__ = spec_from_file_location("fa_current", file)

    assert folders.real_module_file(module) == (tmp_path / "new/mod.py").resolve()


def test_init_resolves_the_path_of_a_loaded_module_once(shop, tmp_path, monkeypatch):
    library = tmp_path / "library"
    library.mkdir()
    for number in range(3):
        module = ModuleType(f"fa_library_{number}")
        module.__file__ = str(library / f"mod_{number}.py")
        monkeypatch.setitem(sys.modules, module.__name__, module)
    resolve = Path.resolve
    resolved: list[Path] = []

    def recorded(self: Path, strict: bool = False) -> Path:
        if library in (self, *self.parents):
            resolved.append(self)
        return resolve(self, strict)

    monkeypatch.setattr(Path, "resolve", recorded)
    shop.first_load()
    assert resolved
    domain = shop.load_again("forget")
    resolved.clear()

    with pytest.warns(RuntimeWarning, match=LEFT_OUT):
        domain.init()

    assert resolved == []
