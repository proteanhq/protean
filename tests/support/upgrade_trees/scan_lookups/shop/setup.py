from shop.domain import domain
from shop.order import Order

domain.register(Order, stream_category="orders")


class Sales:
    def stream(self) -> str:
        name = "sales"
        return name


class Billing:
    def stream(self) -> str:
        name = "billing"
        return name
