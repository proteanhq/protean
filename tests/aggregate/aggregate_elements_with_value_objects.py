from enum import Enum

from protean import Aggregate, ValueObject
from protean.fields import field


class FileType(Enum):
    PDF = "PDF"
    PPT = "PPT"


class File(ValueObject):
    url: str | None = field(max_length=1024, default=None)
    type: FileType | None = None


class Resource(Aggregate):
    title: str = field(max_length=50)
    associated_file: File | None = None
