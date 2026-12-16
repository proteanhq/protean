"""Run the sales and fulfilment domains in one process and relay the sales event.

Each domain file lies in its own folder, which its domain claims at ``init()``.
This file lies outside both folders.
"""

import importlib.util
import sys
from pathlib import Path


def _load_domain(folder: str):
    """Run ``<folder>/domain.py`` beside this file, entered in ``sys.modules`` first."""
    name = f"extract_bounded_context_after_{folder}"
    path = Path(__file__).parent / folder / "domain.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


sales_module = _load_domain("sales")
fulfilment_module = _load_domain("fulfilment")
sales = sales_module.sales
fulfilment = fulfilment_module.fulfilment


def relay_last_order_event() -> None:
    """Copy the last Order event to fulfilment's broker, as the outbox relay would."""
    with sales.domain_context():
        message = sales.event_store.read_last_message(
            sales_module.Order.meta_.stream_category
        )

    with fulfilment.domain_context():
        fulfilment.brokers["events"].publish(
            message.metadata.domain.stream_category,
            message.to_external_dict(),
        )


if __name__ == "__main__":
    with sales.domain_context():
        sales.process(
            sales_module.PlaceOrder(customer_id="CUST-1", address="1 Market St")
        )

    relay_last_order_event()

    with fulfilment.domain_context():
        shipments = fulfilment.repository_for(fulfilment_module.Shipment).query.all()
        print(f"fulfilment opened {shipments.total} shipment(s) from the sales event")
