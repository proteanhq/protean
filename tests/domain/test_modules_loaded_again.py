"""``init()`` when a domain's module files are loaded a second time in one process."""

import importlib
import importlib.util
import os
import shutil
import sys
import warnings
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from protean import Aggregate, DatabaseModel
from protean.domain import Domain
from protean.exceptions import IncorrectUsageError
from protean.fields import String
from protean.utils import folders

pytestmark = pytest.mark.no_test_domain

DOMAIN = """
from protean import Domain

domain = Domain(name="Shop")
domain.config["command_processing"] = "sync"
"""

PRODUCT = """
from protean import Aggregate, Command, Entity, Event, ValueObject
from protean.fields import String


class Money(ValueObject):
    currency = String()


class Product(Aggregate):
    name = String()


class AddProduct(Command, part_of=Product):
    name = String()


class ProductAdded(Event, part_of=Product):
    name = String()


class Part(Entity, part_of=Product):
    name = String()
"""

GONE = """

class Gone(Aggregate):
    name = String()
"""

MODEL = """
from protean import DatabaseModel
from shop.product import Product


class ProductModel(DatabaseModel, part_of=Product):
    pass
"""

HANDLER = """
from protean import CommandHandler, handle
from shop import product


class {name}(CommandHandler, part_of="Product"):
    @handle(product.AddProduct)
    def add(self, command):
        return command.name
"""


class Shop:
    """A ``shop`` package in a temporary folder, and its modules."""

    def __init__(self, root: Path) -> None:
        self.folder = root / "shop"
        self.folder.mkdir()
        self.domains: list[Domain] = []
        self.write("__init__", "")
        self.write("domain", DOMAIN)
        self.write("product", PRODUCT)

    def write(self, name: str, source: str) -> None:
        (self.folder / f"{name}.py").write_text(source, encoding="utf-8")
        # A rewrite of the same size within one second would load old bytecode.
        shutil.rmtree(self.folder / "__pycache__", ignore_errors=True)

    def module(self, name: str) -> ModuleType:
        return importlib.import_module(f"shop.{name}")

    def load(self) -> Domain:
        domain: Domain = self.module("domain").domain
        self.domains.append(domain)
        return domain

    def forget(self) -> None:
        for name, module in list(sys.modules.items()):
            file = getattr(module, "__file__", None)
            if isinstance(file, str) and os.path.realpath(file).startswith(
                str(self.folder.resolve())
            ):
                del sys.modules[name]

    def reload(self, *names: str) -> None:
        for name in names:
            importlib.reload(sys.modules[f"shop.{name}"])


@pytest.fixture
def shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Shop]:
    monkeypatch.syspath_prepend(str(tmp_path))
    claims = dict(folders._claims)
    folders._claims.clear()
    shop = Shop(tmp_path)
    yield shop
    for domain in shop.domains:
        domain.close()
    shop.forget()
    folders._claims.clear()
    folders._claims.update(claims)


def _names(domain: Domain) -> set[str]:
    return {record.cls.__name__ for record in _records(domain)}


def _records(domain: Domain) -> list[Any]:
    return [
        record
        for records in domain.registry._elements.values()
        for record in records.values()
        if record.cls.__module__.startswith("shop.")
    ]


def _first_load(shop: Shop) -> Domain:
    domain = shop.load()
    domain.init()
    domain.close()
    return domain


LEFT_OUT = "left out classes from an earlier load"


class TestEveryModuleLoadedAgain:
    @pytest.mark.parametrize("how", ["forget", "reload"])
    def test_only_the_classes_of_the_second_load_register(self, shop, how):
        shop.write("model", MODEL)
        _first_load(shop)
        old = shop.module("product").Product, shop.module("model").ProductModel
        if how == "forget":
            shop.forget()
        else:
            shop.reload("domain", "product", "model")

        domain = shop.load()
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        registered = {record.cls for record in _records(domain)}
        assert shop.module("product").Product in registered
        assert shop.module("model").ProductModel in registered
        assert not registered & set(old)

    @pytest.mark.parametrize("how", ["forget", "reload"])
    def test_a_deleted_aggregate_and_a_renamed_handler_stay_out(self, shop, how):
        shop.write("product", PRODUCT + GONE)
        shop.write("handler", HANDLER.format(name="OldHandler"))
        first = _first_load(shop)
        assert {"Gone", "OldHandler"} <= _names(first)
        shop.write("product", PRODUCT)
        shop.write("handler", HANDLER.format(name="NewHandler"))
        if how == "forget":
            shop.forget()
        else:
            shop.reload("domain", "product", "handler")

        domain = shop.load()
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        names = _names(domain)
        assert "NewHandler" in names
        assert not {"Gone", "OldHandler"} & names
        with domain.domain_context():
            command = shop.module("product").AddProduct(name="Lamp")
            assert domain.process(command, asynchronous=False) == "Lamp"

    def test_one_warning_names_each_module_and_points_at_the_caller(self, shop):
        shop.write("model", MODEL)
        _first_load(shop)
        shop.forget()
        domain = shop.load()

        with pytest.warns(RuntimeWarning, match=LEFT_OUT) as caught:
            domain.init()

        ours = [w for w in caught if LEFT_OUT in str(w.message)]
        assert len(ours) == 1
        assert "`shop.model`, `shop.product`" in str(ours[0].message)
        assert ours[0].filename == __file__

    def test_a_file_loaded_again_under_another_name_counts(self, shop):
        _first_load(shop)
        old = shop.module("product").Product
        shop.forget()
        domain = Domain(name="Shop", root_path=str(shop.folder))
        shop.domains.append(domain)
        spec = importlib.util.spec_from_file_location(
            "other_name", shop.folder / "product.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules["other_name"] = module
        spec.loader.exec_module(module)

        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        registered = {
            record.cls for record in domain.registry._elements["AGGREGATE"].values()
        }
        assert module.Product in registered
        assert old not in registered


class TestModulesLoadedOnce:
    def test_a_new_domain_on_the_folder_takes_the_classes_without_a_warning(self, shop):
        first = _first_load(shop)
        second = Domain(name="Shop", root_path=str(shop.folder))
        shop.domains.append(second)

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            second.init()

        assert "Product" in _names(second)
        assert _names(second) == _names(first)
        assert not [w for w in caught if LEFT_OUT in str(w.message)]

    def test_a_module_put_back_in_sys_modules_keeps_its_classes(self, shop):
        _first_load(shop)
        saved = {n: m for n, m in sys.modules.items() if n.split(".")[0] == "shop"}
        shop.forget()
        shop.module("product")
        sys.modules.update(saved)
        domain = Domain(name="Shop", root_path=str(shop.folder))
        shop.domains.append(domain)

        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        assert saved["shop.product"].Product in {r.cls for r in _records(domain)}


REFERRERS = {
    "base class": "class Referrer(product.Product):\n    pass",
    "class keyword": "class Referrer(Entity, part_of=product.Product):\n    pass",
    "list keyword": (
        "class View(Projection):\n"
        "    id = Identifier(identifier=True)\n\n"
        "class Referrer(Projector, projector_for=View, aggregates=[product.Product]):\n"
        "    pass"
    ),
    "handled message": (
        'class Referrer(CommandHandler, part_of="Product"):\n'
        "    @handle(product.AddProduct)\n"
        "    def add(self, command):\n"
        "        pass"
    ),
    "applied event": (
        "class Referrer(Aggregate, event_sourced=True):\n"
        "    @apply\n"
        "    def added(self, event: product.ProductAdded) -> None:\n"
        "        pass"
    ),
    "child entity": "class Referrer(Aggregate):\n    parts = HasMany(product.Part)",
    "annotated value object": (
        "class Referrer(Aggregate):\n    price: product.Money | None = None"
    ),
    "list of value objects": (
        "class Referrer(Aggregate):\n"
        "    prices = List(content_type=ValueObject(product.Money))"
    ),
    "value object field": (
        "class Referrer(Aggregate):\n    price = ValueObject(product.Money)"
    ),
}

REFERRER_IMPORTS = """
from protean import Aggregate, CommandHandler, Entity, Projection, Projector, apply, handle
from protean.fields import HasMany, Identifier, List, ValueObject
from shop import product


"""


class TestSomeModulesLoadedAgain:
    @pytest.mark.parametrize("kind", REFERRERS)
    def test_a_class_that_refers_to_an_old_class_raises(self, shop, kind):
        shop.write("referrer", REFERRER_IMPORTS + REFERRERS[kind])
        shop.load()
        shop.module("referrer")
        shop.reload("domain", "product")

        with pytest.raises(IncorrectUsageError) as exc:
            shop.load().init()

        message = exc.value.args[0]
        assert message.startswith("`Referrer` refers to `")
        assert "from an earlier load of `shop.product`" in message
        assert "Reload `shop.referrer` too" in message

    def test_reloading_the_named_module_clears_the_error(self, shop):
        shop.write("referrer", REFERRER_IMPORTS + REFERRERS["class keyword"])
        shop.load()
        shop.module("referrer")
        shop.reload("domain", "product")
        domain = shop.load()
        with pytest.raises(IncorrectUsageError):
            domain.init()

        shop.reload("referrer")
        with pytest.warns(RuntimeWarning, match=LEFT_OUT):
            domain.init()

        assert "Referrer" in _names(domain)

    def test_a_domain_whose_own_module_was_not_reloaded_raises(self, shop):
        domain = _first_load(shop)
        shop.reload("product")

        with pytest.raises(IncorrectUsageError) as exc:
            domain.init()

        assert "Domain `Shop` holds `" in exc.value.args[0]
        assert "Reload the module that creates the domain too" in exc.value.args[0]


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
