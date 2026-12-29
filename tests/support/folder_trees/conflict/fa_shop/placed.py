from protean import Event
from tests.support.folder_trees.links import classes


class Placed(Event, part_of=classes["OtherOrder"]):
    name: str | None = None
