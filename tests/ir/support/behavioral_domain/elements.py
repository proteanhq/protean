"""One element of every type whose methods the element index tags with a role.

The classes are plain base-class subclasses, so the test can register them on a
new domain. Their ``__module__`` and ``__qualname__`` still point at this file,
and both lookups of the element index use them.

A test asserts each of these shapes:

- a private method beside a public one, on the aggregate and on the repository
- an ``async def`` handler and a private handler method
- a projector that uses ``@on`` and ``@handle`` together
- a nested class
- an invariant, a property and a classmethod, none of them aggregate behavior
- a decorator that does not reduce to a plain name
"""

from protean import handle, invariant
from protean.core.aggregate import BaseAggregate, apply
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.event_sourced_repository import BaseEventSourcedRepository
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector, on
from protean.core.repository import BaseRepository
from protean.fields import Identifier, String

#: The trailing-segment rule cannot reduce a subscript decorator to a name, so
#: methods with it stay untagged.
_DECORATORS = {"noop": lambda fn: fn}


def audited(fn):
    """Return *fn* unchanged.

    The element index ignores this named decorator. ``Wallet.deposited`` has it
    beside ``@apply``, and the index still tags that method as an apply.
    """
    return fn


class WalletOpened(BaseEvent):
    wallet_id = Identifier(identifier=True)


class FundsDeposited(BaseEvent):
    wallet_id = Identifier(identifier=True)
    amount = String(max_length=10)


class OpenWallet(BaseCommand):
    wallet_id = Identifier(identifier=True)


class CloseWallet(BaseCommand):
    wallet_id = Identifier(identifier=True)


class Wallet(BaseAggregate):
    wallet_id = Identifier(identifier=True)
    balance = String(max_length=10)

    def rename(self, label: str) -> None:
        """Count as aggregate behavior: a public method with no ``@apply``."""
        self.balance = label

    def _normalize(self) -> None:
        """Carry no role, because the method is private."""

    @apply
    def opened(self, event: WalletOpened) -> None:
        """Count as event application because of ``@apply``, though the method is public."""

    @apply
    @audited
    def deposited(self, event: FundsDeposited) -> None:
        """Count as an apply when another named decorator is beside ``@apply``."""

    @invariant.post
    def balance_non_negative(self) -> None:
        """Carry no behavior role, because an invariant is no behavior.

        The trailing-segment rule reads this decorator as ``post``. For that
        reason the index never gives a decorated method a role based on its name.
        """

    @property
    def label(self) -> str:
        """Carry no behavior role, because a property is no behavior."""
        return str(self.wallet_id)

    @classmethod
    def describe(cls) -> str:
        """Carry no behavior role, because a classmethod is no behavior."""
        return cls.__name__

    def __str__(self) -> str:
        """Carry no behavior role, because a dunder method is no behavior."""
        return "wallet"

    class Policy:
        """Nested class with no roles, which the index names ``Wallet.Policy``."""

        LIMIT = 10

        def evaluate(self) -> int:
            return self.LIMIT


class WalletRepository(BaseRepository):
    def find_by_label(self, label: str) -> None:
        """Count as a repository method, because the method is public."""

    def _cache_key(self, label: str) -> str:
        return label


class WalletEventSourcedRepository(BaseEventSourcedRepository):
    def find_snapshot(self, wallet_id: str) -> None:
        """Count as a repository method on the event-sourced repository type.

        That type is a separate ``DomainObjects`` member.
        """


class WalletCommandHandler(BaseCommandHandler):
    @handle(OpenWallet)
    def open_wallet(self, command: OpenWallet) -> None:
        """Count as a command-handler method."""

    @on(CloseWallet)
    def close_wallet(self, command: CloseWallet) -> None:
        """Count as a command-handler method, because ``on`` is an alias of ``handle``."""

    @_DECORATORS["noop"]
    def audit(self, command: OpenWallet) -> None:
        """Stay untagged, because the decorator reduces to no name and there is no ``@handle``."""


class WalletEventHandler(BaseEventHandler):
    @handle(FundsDeposited)
    async def on_deposit(self, event: FundsDeposited) -> None:
        """Count as an event-handler method, the same as a sync handler."""

    @handle(WalletOpened)
    def _audit(self, event: WalletOpened) -> None:
        """Count as an event-handler method despite the private name.

        Protean registers this method as a handler, so the index tags it as one.
        """

    def summarise(self) -> None:
        """Carry no role, because a public method with no decorator is no handler method."""


class WalletProcessManager(BaseProcessManager):
    wallet_id = Identifier(identifier=True)

    @handle(WalletOpened, start=True, correlate="wallet_id")
    def on_opened(self, event: WalletOpened) -> None:
        """Count as an event-handler method, because the roles have no tag for a process manager."""


class WalletView(BaseProjection):
    wallet_id = Identifier(identifier=True)

    def label(self) -> str:
        """Carry no role though public, because the roles have no tag for a projection."""
        return str(self.wallet_id)


class WalletProjector(BaseProjector):
    @on(WalletOpened)
    def opened(self, event: WalletOpened) -> None:
        """Count as a projector-on-event method, because ``on`` is an alias of ``handle``."""

    @handle(FundsDeposited)
    def deposited(self, event: FundsDeposited) -> None:
        """Count as a projector-on-event method through ``@handle``."""

    def describe(self) -> None:
        """Carry no role, because a public method with no decorator is no on-event method."""


class Purse(BaseAggregate):
    """State-based aggregate for ``WalletRepository``.

    ``Wallet`` is event sourced, and a standard repository cannot be registered
    for it.
    """

    label: String()
