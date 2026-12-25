from registered import Account as MainAccount
from registered import Balance, Ledger

from protean import Domain

domain = Domain(name="Registered")
domain.register(MainAccount, event_sourced=True)
domain.register(Ledger)
domain.register(Balance, cache="default")
