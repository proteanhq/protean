from enum import Enum

from protean import Aggregate, ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class FileType(Enum):
    PDF = "PDF"
    PPT = "PPT"


class File(ValueObject):
    url: String(max_length=1024)
    type: String(max_length=15, choices=FileType)


class Resource(Aggregate):
    title: String(required=True, max_length=50)
    associated_file = ValueObjectField(File)
