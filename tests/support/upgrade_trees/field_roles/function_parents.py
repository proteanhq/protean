from sourced import Account

from protean import Entity
from protean.fields import DateTime


def build_shadowed(Account):
    class ShadowedParent(Entity, part_of=Account):
        seen_at = DateTime(auto_now_add=True)

    return ShadowedParent


def build_named(Account):
    class NamedParent(Entity, part_of="Account"):
        seen_at = DateTime(auto_now_add=True)

    return NamedParent


class Direct(Entity, part_of=Account):
    seen_at = DateTime(auto_now_add=True)
