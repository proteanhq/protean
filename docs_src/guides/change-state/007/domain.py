# --8<-- [start:full]
from datetime import UTC, datetime
from enum import Enum

from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

publishing = Domain(name="Publishing")


def utc_now():
    return datetime.now(UTC)


class ArticleStatus(Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"


class PublishArticle(Command, part_of="Article"):
    article_id: str
    published_at: datetime = field(default_factory=utc_now)


class ArticlePublished(Event, part_of="Article"):
    article_id: str
    published_at: datetime | None = None


class Article(Aggregate):
    article_id: str = auto(identifier=True)
    status: ArticleStatus = ArticleStatus.DRAFT
    published_at: datetime = field(default_factory=utc_now)

    def publish(self, published_at: datetime) -> None:
        self.status = ArticleStatus.PUBLISHED
        self.published_at = published_at

        self.raise_(
            ArticlePublished(article_id=self.article_id, published_at=published_at)
        )


class ArticleCommandHandler(CommandHandler, part_of=Article):
    @handle(PublishArticle)
    def publish_article(self, command: PublishArticle) -> None:
        article = current_domain.repository_for(Article).get(command.article_id)
        article.publish(published_at=command.published_at)
        current_domain.repository_for(Article).add(article)


# --8<-- [end:full]

import pytest


@pytest.fixture
def test_domain():
    publishing.init()
    with publishing.domain_context():
        yield publishing


# --8<-- [start:tests]
def test_publish_article(test_domain):
    # Arrange
    article = Article(article_id="1", status=ArticleStatus.DRAFT)
    test_domain.repository_for(Article).add(article)

    # Act
    test_domain.process(
        PublishArticle(article_id="1"),
        asynchronous=False,
    )

    # Assert
    refreshed = test_domain.repository_for(Article).get("1")
    assert refreshed.status is ArticleStatus.PUBLISHED


# --8<-- [end:tests]

publishing.init()
