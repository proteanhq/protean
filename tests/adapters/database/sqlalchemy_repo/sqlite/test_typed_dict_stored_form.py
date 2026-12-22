"""The text a typed dict field stores in its SQLite column."""

import json
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest

from protean import Aggregate
from tests.shared import provider_adapter


class Shop(Aggregate):
    times: dict[str, time] | None = None
    dates: dict[str, date] | None = None
    stamps: dict[str, datetime] | None = None
    lengths: dict[str, timedelta] | None = None
    prices: dict[str, Decimal] | None = None
    blobs: dict[str, bytes] | None = None


@pytest.fixture
def shop_repo(test_domain):
    test_domain.register(Shop)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Shop)
    provider = provider_adapter(test_domain, "default")
    provider.create_schema()
    yield repo
    provider.drop_schema()


@pytest.mark.sqlite
@pytest.mark.parametrize(
    ("name", "value", "stored"),
    [
        ("times", time(10, 30), "10:30:00"),
        ("dates", date(2024, 5, 9), "2024-05-09"),
        (
            "stamps",
            datetime(2024, 5, 9, 11, tzinfo=timezone(timedelta(hours=2))),
            "2024-05-09T11:00:00+02:00",
        ),
        (
            "lengths",
            timedelta(days=1, hours=2, minutes=3, seconds=4.5),
            "P1DT2H3M4.5S",
        ),
        ("prices", Decimal("10.50"), "10.50"),
        ("blobs", b"\x00\xffhi", "AP9oaQ=="),
    ],
)
def test_each_value_is_stored_in_its_json_form(
    shop_repo, test_domain, name, value, stored
):
    shop = Shop(**{name: {"mon": value}})
    shop_repo.add(shop)

    text = (
        test_domain.databases["default"]
        .raw(f"SELECT {name} FROM shop WHERE id = :id", {"id": shop.id})
        .scalar_one()
    )

    assert json.loads(text) == {"mon": stored}
