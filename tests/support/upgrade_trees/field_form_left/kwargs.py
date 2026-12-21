from protean.fields import String

opts = {"max_length": 10}


class Order:
    name = String(**opts)
