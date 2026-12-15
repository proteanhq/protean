from protean import Event
from protean.fields import String
from tests.support.folder_trees.links import classes


class Placed(Event, part_of=classes["OtherOrder"]):
    name = String()
