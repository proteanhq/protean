from protean import Domain
from protean.fields import HasMany, String

d = Domain()


@d.aggregate
class Author:
    posts = HasMany("BlogPost", via="author_uuid")


@d.entity(part_of=Author)
class BlogPost:
    author_uuid = String()
    title = String(max_length=5)
