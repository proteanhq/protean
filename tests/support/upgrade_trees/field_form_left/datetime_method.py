from protean.fields import Date


class Order:
    def datetime(self):
        return None

    born_on = Date(required=True)
