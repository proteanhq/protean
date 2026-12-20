class String:
    def __init__(self, **options):
        self.options = options


class Order:
    name = String(max_length=50)
