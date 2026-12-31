from protean import Event
from protean.utils import DomainObjects


class OrderPlaced(Event):
    element_type = DomainObjects.COMMAND
