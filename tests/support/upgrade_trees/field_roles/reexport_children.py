import reexports
from reexports import Account, MainAccount

from protean import Entity
from protean.fields import DateTime


class ByAlias(Entity, part_of=MainAccount):
    updated_at = DateTime(auto_now=True)


class ByReusedName(Entity, part_of=Account):
    updated_at = DateTime(auto_now=True)


class ByAliasAttribute(Entity, part_of=reexports.MainAccount):
    updated_at = DateTime(auto_now=True)


class ByAliasPath(Entity, part_of="reexports.MainAccount"):
    updated_at = DateTime(auto_now=True)
