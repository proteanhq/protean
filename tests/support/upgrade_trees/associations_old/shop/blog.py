from protean.fields import HasMany, String
from shop.domain import shop


@shop.aggregate
class Author:
    name = String(max_length=50)
    posts = HasMany("BlogPost", via="author_uuid")
    drafts = HasMany("BlogPost", via="drafted_by")


@shop.entity(part_of=Author)
class BlogPost:
    title = String(max_length=100)
    author_uuid = String()
    drafted_by: String()
