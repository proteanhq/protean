import shop.sourced

from protean import Entity
from protean.fields import DateTime

from .sourced import Account, Ledger


class ByRelative(Entity, part_of=Account):
    updated_at = DateTime(auto_now=True)


class ByRelativePlain(Entity, part_of=Ledger):
    updated_at = DateTime(auto_now=True)


class ByDotted(Entity, part_of=shop.sourced.Account):
    updated_at = DateTime(auto_now=True)
