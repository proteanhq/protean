from protean.utils.query import Q
from protean.utils.query import Q as Where


def find(dao, repo, order_by, o, ids):
    dao.filter(shipping_address_city="Pune")  # STORED_NAME_QUERY_KEY
    dao.filter(shipping_address__city="Pune")
    dao.exclude(shipping_address_city__contains="P")  # STORED_NAME_QUERY_KEY
    dao.exclude(shipping_address__city__contains="P")
    dao.order_by("-shipping_address_city")  # STORED_NAME_QUERY_KEY
    dao.order_by("-shipping_address__city")
    dao.order_by(["name", "shipping_address_city"])  # STORED_NAME_QUERY_KEY
    dao.order_by(["name"])
    dao.order_by(order_by="-town")  # STORED_NAME_QUERY_KEY
    dao.filter(town__in=["Pune"])  # STORED_NAME_QUERY_KEY
    repo.find_by(full_name="x")  # STORED_NAME_QUERY_KEY
    repo.find_by(name="x")
    dao.filter(Q(full_name="x"))  # STORED_NAME_QUERY_KEY
    dao.filter(Q(name="x"))
    dao.filter(Where(full_name="x"))  # STORED_NAME_QUERY_KEY
    dao.only("full_name")  # STORED_NAME_QUERY_KEY
    dao.only("name")
    dao.filter(name="x")
    dao.filter(sku="x")
    dao.filter(contact_id="c1")
    dao.filter(location_city="Pune")
    dao.filter(order=o)  # ASSOCIATION_NAME_QUERY_KEY
    dao.filter(order_id=o.id)
    dao.filter(order__in=ids)  # ASSOCIATION_NAME_QUERY_KEY
    dao.order_by("-seller")  # ASSOCIATION_NAME_QUERY_KEY
    dao.order_by("-seller_ref")
    dao.search(full_name="x")
    filter(None, ["full_name"])
    order_by("full_name")  # STORED_NAME_QUERY_KEY
