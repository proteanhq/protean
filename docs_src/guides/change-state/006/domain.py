# --8<-- [start:full]
from datetime import UTC, datetime

from protean import Aggregate, Command, Domain
from protean.fields import field

publishing = Domain(name="Publishing")


def utc_now():
    return datetime.now(UTC)


class PublishArticle(Command, part_of="Article"):
    article_id: str
    published_at: datetime = field(default_factory=utc_now)


class Article(Aggregate):
    article_id: str
    published_at: datetime = field(default_factory=utc_now)


# --8<-- [end:full]

publishing.init()
