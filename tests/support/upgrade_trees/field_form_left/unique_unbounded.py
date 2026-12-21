from protean import Index
from protean.fields import String, Text


class Order(indexes=(Index("code"),)):
    email = String(unique=True)
    handle = Text(unique=True)
    code = String()
