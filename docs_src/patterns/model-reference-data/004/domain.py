# --8<-- [start:imports]
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import field

# --8<-- [end:imports]

domain = Domain(name="ReferenceDataCatalog")
domain.config["event_processing"] = "sync"
domain.config["caches"]["catalog"] = {"provider": "memory"}


# --8<-- [start:write_side]
type CurrencyId = str


class CurrencyAdded(Event, part_of="Currency"):
    code: CurrencyId
    name: str
    symbol: str | None = field(max_length=4, default=None)


class CurrencyDeactivated(Event, part_of="Currency"):
    code: CurrencyId


class Currency(Aggregate):
    code: CurrencyId = field(identifier=True, max_length=3)
    name: str
    symbol: str | None = field(max_length=4, default=None)
    is_active: bool = True

    @classmethod
    def add(cls, code: str, name: str, symbol: str) -> "Currency":
        currency = cls(code=code, name=name, symbol=symbol)
        currency.raise_(CurrencyAdded(code=code, name=name, symbol=symbol))
        return currency

    def deactivate(self) -> None:
        self.is_active = False
        self.raise_(CurrencyDeactivated(code=self.code))


# --8<-- [end:write_side]


# --8<-- [start:projector]
class CurrencyOption(Projection, cache="catalog"):
    code: CurrencyId = field(identifier=True, max_length=3)
    name: str
    symbol: str | None = field(max_length=4, default=None)


class CurrencyCatalogProjector(
    Projector,
    projector_for=CurrencyOption,
    aggregates=[Currency],
):
    @on(CurrencyAdded)
    def add_option(self, event: CurrencyAdded) -> None:
        cache = current_domain.cache_for(CurrencyOption)
        cache.add(CurrencyOption(code=event.code, name=event.name, symbol=event.symbol))

    @on(CurrencyDeactivated)
    def remove_option(self, event: CurrencyDeactivated) -> None:
        cache = current_domain.cache_for(CurrencyOption)
        cache.remove_by_key(cache.key_for(CurrencyOption, event.code))


# --8<-- [end:projector]

domain.init()
