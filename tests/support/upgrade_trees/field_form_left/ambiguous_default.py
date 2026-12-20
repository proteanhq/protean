from shop.settings import PREFIX

from protean.fields import String


class Order:
    code = String(max_length=8, default=PREFIX)
