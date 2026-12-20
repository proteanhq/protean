from protean.fields.basic import String as TextField
from protean.fields.containers import List
from protean.fields.simple import Integer


class Order:
    name = TextField(50, required=True)
    count = Integer(1, required=True)
    tags = List(TextField, required=True)
