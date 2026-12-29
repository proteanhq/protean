"""A shipping command of ``Account`` whose class name repeats in ``billing``."""

from protean import Command
from tests.domain.duplicate_names.aggregates import Account


class Close(Command, part_of=Account):
    shipment_id: str
