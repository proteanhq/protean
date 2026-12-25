import sourced
from sourced import Account, Ledger

from protean import Entity
from protean.fields import DateTime


class ByClass(Entity, part_of=Account):
    updated_at = DateTime(auto_now=True)


class ByAttribute(Entity, part_of=sourced.Order):
    updated_at = DateTime(auto_now=True)


class ByPath(Entity, part_of="sourced.Order"):
    updated_at = DateTime(auto_now=True)


class ByPlain(Entity, part_of=Ledger):
    updated_at = DateTime(auto_now=True)


SOURCED = sourced


class ByOtherName(Entity, part_of=SOURCED.Order):
    updated_at = DateTime(auto_now=True)


class ByMissing(Entity, part_of="nowhere.Order"):
    updated_at = DateTime(auto_now=True)
