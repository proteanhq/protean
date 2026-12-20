from protean.fields import *


class Order:
    name = String(max_length=5, required=True)
