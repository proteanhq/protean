from protean import Aggregate, Entity, Projection
from protean.fields import DateTime


class Account(Aggregate):
    opened_at = DateTime(auto_now_add=True)


class Ledger(Aggregate):
    opened_at = DateTime(auto_now_add=True)


class Entry(Entity, part_of=Account):
    updated_at = DateTime(auto_now=True)


class Balance(Projection):
    seen_at = DateTime(auto_now_add=True)


def local_account():
    class Account(Aggregate):
        opened_at = DateTime(auto_now_add=True)

    return Account
