# --8<-- [start:aggregate]
from protean import Aggregate, Domain, Event, Repository, current_domain, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain(name="ReferenceDataCurrencies")


type CurrencyId = str


class CurrencyDeactivated(Event, part_of="Currency"):
    code: CurrencyId


class Currency(Aggregate):
    code: CurrencyId = field(identifier=True, max_length=3)  # "USD" is the identity
    name: str
    symbol: str | None = field(max_length=4, default=None)
    minor_units: int = 2  # 2 for USD, 0 for JPY
    is_active: bool = True

    @invariant.post
    def code_must_be_iso_4217(self):
        code = self.code
        if not (
            len(code) == 3 and code.isascii() and code.isalpha() and code.isupper()
        ):
            raise ValidationError(
                {"code": ["Currency code must be a 3-letter ISO 4217 code"]}
            )

    def deactivate(self) -> None:
        self.is_active = False
        self.raise_(CurrencyDeactivated(code=self.code))


# --8<-- [end:aggregate]


# --8<-- [start:load_one]
def seed_currencies() -> None:
    repo = current_domain.repository_for(Currency)
    repo.add(Currency(code="USD", name="US Dollar", symbol="$"))
    repo.add(Currency(code="EUR", name="Euro", symbol="€"))
    repo.add(Currency(code="JPY", name="Japanese Yen", symbol="¥", minor_units=0))


def find_usd() -> Currency:
    repo = current_domain.repository_for(Currency)
    usd = repo.get("USD")  # the code IS the identity
    return usd


# --8<-- [end:load_one]


# --8<-- [start:repository]
class CurrencyRepository(Repository, part_of=Currency):
    def all_active(self) -> list[Currency]:
        return self.query.filter(is_active=True).all().items

    def as_map(self) -> dict[str, Currency]:
        """code → Currency, ready for validation or a dropdown."""
        return {c.code: c for c in self.all_active()}


# --8<-- [end:repository]


# --8<-- [start:consumer]
from typing import cast


def currency_dropdown() -> list[Currency]:
    repo = cast(CurrencyRepository, current_domain.repository_for(Currency))
    return repo.all_active()  # list[Currency]


def validate_currency(code: str) -> Currency:
    repo = cast(CurrencyRepository, current_domain.repository_for(Currency))
    by_code = repo.as_map()  # {"USD": Currency(...), "EUR": ...}

    if code not in by_code:
        raise ValidationError({"currency": ["Unknown currency"]})
    return by_code[code]


# --8<-- [end:consumer]

domain.init()
