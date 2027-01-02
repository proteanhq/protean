# --8<-- [start:base]
from datetime import datetime

from protean import Aggregate, Domain
from protean.fields import auto, field, timestamp

domain = Domain()


class Audited(Aggregate, abstract=True, auto_add_id_field=False):
    created_at: datetime = timestamp(on="create")  # set once, when built
    updated_at: datetime = timestamp(on="save")  # when built and when a change is saved
    created_by: str | None = field(max_length=50, default=None)
    updated_by: str | None = field(max_length=50, default=None)


type ArticleId = str


class Article(Audited, Aggregate):
    article_id: ArticleId = auto(identifier=True)
    title: str | None = field(max_length=200, default=None)
    body: str | None = field(max_length=5000, default=None)

    def retitle(self, title: str) -> None:
        self.title = title


# --8<-- [end:base]


# --8<-- [start:enricher]
from protean.utils.globals import g


@domain.aggregate_enricher
def stamp_audit_user(aggregate):
    if not hasattr(aggregate, "updated_by"):  # an aggregate without audit fields
        return
    user = g.get("current_user")
    aggregate.updated_by = user
    if aggregate.state_.is_new:  # set once, on create; preserved after
        aggregate.created_by = user


# --8<-- [end:enricher]


# --8<-- [start:supply]
def publish_hello():
    with domain.domain_context(current_user="alice"):
        repo = domain.repository_for(Article)
        repo.add(Article(title="Hello", body="..."))


# --8<-- [end:supply]


# --8<-- [start:round_trip]
def create_then_update():
    # Create, as "alice"
    with domain.domain_context(current_user="alice"):
        repo = domain.repository_for(Article)
        article = Article(title="Draft", body="...")
        repo.add(article)
        article_id = article.article_id

    stored = domain.repository_for(Article).get(article_id)
    # stored.created_at and stored.updated_at are set
    # stored.created_by == stored.updated_by == "alice"

    # Update, as "bob"
    with domain.domain_context(current_user="bob"):
        repo = domain.repository_for(Article)
        article = repo.get(article_id)
        article.retitle("Published")
        repo.add(article)

    final = domain.repository_for(Article).get(article_id)
    # final.created_at unchanged; final.updated_at advanced
    # final.created_by == "alice"; final.updated_by == "bob"
    return stored, final


# --8<-- [end:round_trip]

domain.init()
