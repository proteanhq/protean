from protean.fields import Date


class Order:
    changed_on = Date(auto_now=True)
