from protean.fields import Date


class Order:
    changed_on = Date(auto_now=True, auto_now_add=True)
