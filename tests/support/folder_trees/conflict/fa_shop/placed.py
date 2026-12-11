from protean.core.event import BaseEvent
from protean.fields import String
from tests.support.folder_trees.links import classes


class Placed(BaseEvent, part_of=classes["OtherOrder"]):
    name = String()
