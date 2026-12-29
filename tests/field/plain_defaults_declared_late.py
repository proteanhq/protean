"""Subclasses that replace a default of a field whose type the module imports below the classes."""

from __future__ import annotations

import datetime as dt

from protean import Aggregate
from protean.fields import field, timestamp


class LateShop(Aggregate):
    label: Text = field(max_length=3)
    opens: Later
    tags: list[Text] = field(default_factory=list)


class ShopDefaults:
    label = "x"
    opens = dt.time(1)
    tags = ["a"]


class BeforeShop(ShopDefaults, LateShop):
    pass


class AfterShop(LateShop, ShopDefaults):
    pass


class BodyShop(LateShop):
    label = "x"
    opens = dt.time(1)


class BranchShop(BeforeShop):
    pass


class RequiredShop(BeforeShop):
    label = ...


class LongLabel(LateShop):
    label = "abcdef"


class LongMixinLabel(type("Long", (), {"label": "abcdef"}), LateShop):
    pass


class LateStamped(Aggregate):
    at: Moment = timestamp(on="create")


class LateIdentified(Aggregate):
    code: Text = field(identifier=True)


from datetime import datetime as Moment
from datetime import time as Later

Text = str
