from protean.fields import String
from tests.support.folder_trees.links import classes


class SpecialOrder(classes["OtherBase"]):
    note = String()
