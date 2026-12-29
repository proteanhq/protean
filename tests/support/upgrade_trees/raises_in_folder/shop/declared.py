import pytest

from shop.domain import shop


@shop.aggregate
class Invoice:
    pass


with pytest.raises(Exception):
    shop.register(Invoice)
